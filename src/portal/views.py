import logging
from decimal import Decimal

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import DatabaseError, connection, transaction
from django.db.models import F, Prefetch, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from betting.models import FeedStatus, OddsSnapshot, Preferences, Sportsbook, SportsbookFixture, TrackedBet
from games.models import Game
from portal.guard import POLICY, ad, choices, eligible, enabled, external_allowed, signed
from portal.markets import moneylines
from portal.models import Analysis, Job
from predictions.models import Prediction
from vault.services import RISK


class BetForm(forms.Form):
    stake = forms.DecimalField(min_value=Decimal("0.01"), decimal_places=2, max_digits=10)
    mode = forms.ChoiceField(choices=TrackedBet.Mode.choices)


class PreferencesForm(forms.ModelForm):
    sportsbook = forms.ModelChoiceField(queryset=Sportsbook.objects.all(), required=False, label="Preferred sportsbook")

    def save(self, commit=True):
        self.instance.sportsbook_id = getattr(self.cleaned_data.get("sportsbook"), "pk", None)
        return super().save(commit=commit)

    class Meta:
        model = Preferences
        fields = ["odds_format"]
        labels = {"sportsbook": "Preferred sportsbook"}


def navigation(request):
    profile = getattr(request, "profile", None)
    return {
        "sports": settings.LEAGUES,
        "profile": profile,
        "theme": profile.theme if profile else signed(request, "sa_theme").get("mode", "system"),
        "version": POLICY,
        "risk": RISK,
        "company": settings.COMPANY,
        "ready": settings.LEGAL_READY,
        "choice": choices(request) if hasattr(request, "user") else None,
    }


def preference(user):
    if user.is_authenticated:
        return Preferences.objects.filter(owner=user).first() or Preferences(owner=user)
    return Preferences()


def sport_code(sport):
    if sport.upper() not in settings.LEAGUES:
        raise Http404
    return sport.upper()


def games_with_forecasts(sport):
    latest = Prediction.objects.filter(backtest=None, generated_at__lt=F("game__start_time")).order_by(
        "-generated_at", "-pk"
    )[:1]
    return (
        Game.objects.filter(season__league__abbreviation=sport)
        .select_related("season__league", "home_team", "away_team")
        .prefetch_related(Prefetch("predictions", queryset=latest, to_attr="live"))
    )


def dashboard(request, sport=None):
    sport = sport_code(sport or settings.LEAGUES[0])
    games = games_with_forecasts(sport)
    now = timezone.now()
    upcoming = games.filter(Q(status="scheduled", start_time__gt=now) | Q(status="in_progress")).order_by(
        "start_time", "pk"
    )
    recent = games.filter(status="final", start_time__lte=now).order_by("-start_time", "pk")
    return render(
        request,
        "dashboard.html",
        {
            "sport": sport,
            "refresh": Job.objects.filter(key="forecast:" + sport).first(),
            "advert": ad(request),
            "upcoming": Paginator(upcoming, 24).get_page(request.GET.get("page")),
            "recent": recent[:12],
        },
    )


def detail(request, sport, pk):
    sport = sport_code(sport)
    game = get_object_or_404(games_with_forecasts(sport), pk=pk)
    prefs = preference(request.user)
    forecast = game.live[0] if game.live else None
    from portal.sports import closing

    allowed = eligible(request)
    country = request.profile.region if request.profile else signed(request, "sa_safety").get("region")
    offers = moneylines(game, forecast, prefs.sportsbook_id, country) if allowed else []
    links = external_allowed(request)
    import os
    from urllib.parse import urlsplit

    for offer in offers:
        if (
            not links
            or not offer["url"]
            or urlsplit(offer["url"]).hostname not in os.getenv("APPROVED_LINK_HOSTS", "").split(",")
        ):
            offer["url"] = None
    analysis = (
        Analysis.objects.filter(prediction=forecast).order_by("-created").first()
        if forecast and enabled("context")
        else None
    )
    return render(
        request,
        "detail.html",
        {
            "sport": sport,
            "game": game,
            "forecast": forecast,
            "prefs": prefs,
            "offers": offers,
            "allowed": allowed,
            "analysis": analysis,
            "closing": closing(game, forecast, country) if allowed else [],
            "failed": FeedStatus.objects.filter(sport=sport, failed=True).exists(),
        },
    )


@login_required
@transaction.atomic
def track(request, pk):
    if not eligible(request):
        return redirect("safety")
    quote = get_object_or_404(OddsSnapshot, pk=pk, market_type="moneyline", side__in=["home", "away"])
    fixture = SportsbookFixture.objects.select_for_update().get(pk=quote.sportsbook_fixture_id)
    game = (
        Game.objects.select_for_update()
        .select_related("season__league", "home_team", "away_team")
        .get(pk=fixture.game_id)
    )
    sport = game.season.league.abbreviation
    offer = next(
        (o for o in moneylines(game, country=request.profile.region) if o["quote"].pk == pk and o["current"]), None
    )
    if not offer:
        messages.warning(request, "That price is no longer available. Review the latest market before recording.")
        return redirect("game", sport, game.pk)
    form = BetForm(request.POST if request.method == "POST" else None)
    if not (settings.LEGAL_READY and enabled("real_records", request.profile)):
        form.fields["mode"].choices = [("mock", "Mock")]
    if request.method == "POST" and form.is_valid():
        TrackedBet.objects.create(
            owner=request.user, snapshot_id=quote.pk, price=quote.decimal_odds, **form.cleaned_data
        )
        messages.success(request, "Saved to your private history.")
        return redirect("history")
    return render(
        request,
        "track.html",
        {"sport": sport, "game": game, "offer": offer, "form": form, "prefs": preference(request.user)},
    )


@login_required
def history(request):
    if not eligible(request):
        return render(request, "history.html", {"hidden": True})
    records = list(TrackedBet.objects.filter(owner=request.user))
    snapshots = OddsSnapshot.objects.select_related(
        "sportsbook_fixture__game__season__league",
        "sportsbook_fixture__game__home_team",
        "sportsbook_fixture__game__away_team",
        "sportsbook_fixture__sportsbook_region__sportsbook",
    ).in_bulk([b.snapshot_id for b in records])
    for bet in records:
        bet.__dict__["snapshot"] = snapshots.get(bet.snapshot_id)
    summaries = []
    for mode, label in TrackedBet.Mode.choices:
        bets = [r for r in records if r.mode == mode]
        settled = [b for b in bets if b.result in {"won", "lost"}]
        risked = sum(b.stake for b in settled)
        profit = sum(b.profit for b in settled)
        summaries.append(
            {
                "label": label,
                "total": sum(b.stake for b in bets),
                "profit": profit,
                "roi": profit / risked if risked else None,
                "settled": len(settled),
            }
        )
    return render(
        request, "history.html", {"records": records, "summaries": summaries, "prefs": preference(request.user)}
    )


@login_required
def preferences(request):
    prefs = preference(request.user)
    form = PreferencesForm(
        request.POST if request.method == "POST" else None, instance=prefs, initial={"sportsbook": prefs.sportsbook_id}
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Preferences saved.")
        return redirect("preferences")
    return render(request, "preferences.html", {"form": form})


@never_cache
def health(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        if settings.ACCOUNT_DB != "default":
            from django.db import connections

            with connections[settings.ACCOUNT_DB].cursor() as private:
                private.execute("SELECT 1")
    except DatabaseError:
        logging.getLogger(__name__).error("Database health check failed")
        return JsonResponse({"status": "unavailable"}, status=503)
    return JsonResponse({"status": "ok"})
