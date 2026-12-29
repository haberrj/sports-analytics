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

from betting.models import FeedStatus, OddsSnapshot, Preferences, SportsbookFixture, TrackedBet
from games.models import Game
from portal.markets import moneylines
from predictions.models import Backtest, Prediction
from predictions.pipeline.metrics import summarize


class BetForm(forms.Form):
    stake = forms.DecimalField(min_value=Decimal("0.01"), decimal_places=2, max_digits=10)
    mode = forms.ChoiceField(choices=TrackedBet.Mode.choices)


class PreferencesForm(forms.ModelForm):
    class Meta:
        model = Preferences
        fields = ["odds_format", "sportsbook"]
        labels = {"sportsbook": "Preferred sportsbook"}


def navigation(request):
    return {"sports": list(settings.PRODUCTION_MODELS)}


def preference(user):
    if user.is_authenticated:
        return Preferences.objects.filter(owner=user).first() or Preferences(owner=user)
    return Preferences()


def sport_code(sport):
    if sport.upper() not in settings.PRODUCTION_MODELS:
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


def dashboard(request, sport="NFL"):
    sport = sport_code(sport)
    games = games_with_forecasts(sport)
    now = timezone.now()
    upcoming = games.filter(Q(status="scheduled", start_time__gt=now) | Q(status="in_progress")).order_by(
        "start_time", "pk"
    )
    recent = games.filter(status="final", start_time__lte=now).order_by("-start_time", "pk")
    return render(
        request,
        "dashboard.html",
        {"sport": sport, "upcoming": Paginator(upcoming, 24).get_page(request.GET.get("page")), "recent": recent[:12]},
    )


def detail(request, sport, pk):
    sport = sport_code(sport)
    game = get_object_or_404(games_with_forecasts(sport), pk=pk)
    prefs = preference(request.user)
    forecast = game.live[0] if game.live else None
    offers = moneylines(game, forecast, prefs.sportsbook_id)
    return render(
        request,
        "detail.html",
        {
            "sport": sport,
            "game": game,
            "forecast": forecast,
            "prefs": prefs,
            "offers": offers,
            "failed": FeedStatus.objects.filter(sport=sport, failed=True).exists(),
        },
    )


@login_required
@transaction.atomic
def track(request, pk):
    quote = get_object_or_404(OddsSnapshot, pk=pk, market_type="moneyline", side__in=["home", "away"])
    fixture = SportsbookFixture.objects.select_for_update().get(pk=quote.sportsbook_fixture_id)
    game = (
        Game.objects.select_for_update()
        .select_related("season__league", "home_team", "away_team")
        .get(pk=fixture.game_id)
    )
    sport = game.season.league.abbreviation
    offer = next((o for o in moneylines(game) if o["quote"].pk == pk and o["current"]), None)
    if not offer:
        messages.warning(request, "That price is no longer available. Review the latest market before recording.")
        return redirect("game", sport, game.pk)
    form = BetForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        TrackedBet.objects.create(owner=request.user, snapshot=quote, price=quote.decimal_odds, **form.cleaned_data)
        messages.success(request, "Saved to your private history.")
        return redirect("history")
    return render(
        request,
        "track.html",
        {"sport": sport, "game": game, "offer": offer, "form": form, "prefs": preference(request.user)},
    )


@login_required
def history(request):
    records = list(
        TrackedBet.objects.filter(owner=request.user).select_related(
            "snapshot__sportsbook_fixture__game__season__league",
            "snapshot__sportsbook_fixture__game__home_team",
            "snapshot__sportsbook_fixture__game__away_team",
            "snapshot__sportsbook_fixture__sportsbook_region__sportsbook",
        )
    )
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
    form = PreferencesForm(request.POST if request.method == "POST" else None, instance=preference(request.user))
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Preferences saved.")
        return redirect("preferences")
    return render(request, "preferences.html", {"form": form})


def performance(request, sport):
    sport = sport_code(sport)
    games = (
        games_with_forecasts(sport)
        .filter(status="final", start_time__lt=timezone.now(), home_score__isnull=False, away_score__isnull=False)
        .exclude(home_score=F("away_score"))
    )
    metrics = summarize(
        (g.live[0].home_probability, g.home_score > g.away_score) for g in games.iterator(chunk_size=500) if g.live
    )
    run = Backtest.objects.filter(sport=sport).order_by("-created_at").first()
    return render(request, "performance.html", {"sport": sport, "metrics": metrics, "run": run})


@never_cache
def health(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except DatabaseError:
        logging.getLogger(__name__).exception("Database health check failed")
        return JsonResponse({"status": "unavailable"}, status=503)
    return JsonResponse({"status": "ok"})
