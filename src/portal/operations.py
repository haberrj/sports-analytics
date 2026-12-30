from datetime import timedelta

from django.conf import settings
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied
from django.db.models import Sum
from django.http import JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from portal.models import Budget, DailyCount, Incident, Job, Quarantine
from vault.models import Account, Case, Mail, Receipt
from vault.services import audit


def health_summary():
    now = timezone.now()
    beat = Job.objects.filter(key="heartbeat").first()
    return {
        "scheduler": bool(beat and beat.due >= now),
        "open_incidents": Incident.objects.filter(resolved=None).count(),
        "failures": Job.objects.exclude(error="").count(),
    }


def public(request):
    return render(request, "status.html", health_summary())


def aggregate():
    now = timezone.now()
    active = Account.objects.filter(owner__is_active=True)
    windows = (
        Receipt.objects.filter(created__gte=now - timedelta(days=30))
        .exclude(currency="")
        .values("currency")
        .annotate(total_minor=Sum("amount"))
    )
    counts = {b.key.split(":")[0]: b.used for b in Budget.objects.filter(key__endswith=str(now.date()))}
    costs = {s["id"]: s.get("cost_micros", 0) for s in settings.FEEDS}
    costs["ai"] = settings.LLM_CONFIG.get("unit_cost_micros", 0)
    return {
        "version": 1,
        "environment": settings.ENVIRONMENT,
        **health_summary(),
        "accounts": active.count(),
        "returning_30d": active.filter(
            owner__date_joined__lt=now - timedelta(days=30), owner__last_login__gte=now - timedelta(days=30)
        ).count(),
        "active_subscriptions": active.filter(state__in=["active", "trialing"], paid_until__gt=now).count(),
        "payments_30d": list(windows),
        "quota_used": counts,
        "estimated_cost_micros": sum(v * costs.get(k, 0) for k, v in counts.items()),
        "queued": Mail.objects.filter(send=True, sent=None).count(),
        "failed_mail": Mail.objects.filter(send=True, sent=None, attempts__gte=6).count(),
        "tickets": Case.objects.filter(resolved=False).count(),
        "quarantined": Quarantine.objects.filter(resolved=None).count(),
    }


@staff_member_required(login_url="login")
@require_GET
def operations(request, api=False):
    if not request.user.has_perm("portal.view_job"):
        raise PermissionDenied
    audit(request.profile, "aggregate-api" if api else "operations")
    data = aggregate()
    if api:
        return JsonResponse(data)
    return render(
        request,
        "ops.html",
        {
            "stats": data,
            "jobs": Job.objects.order_by("key"),
            "incidents": Incident.objects.filter(resolved=None),
            "today": DailyCount.objects.filter(day=timezone.localdate()).first(),
        },
    )


@require_GET
def api_status(request):
    return JsonResponse({"version": 1, **health_summary()})


@require_GET
def api_games(request, sport):
    from portal.views import games_with_forecasts, sport_code
    from vault.services import RISK

    sport = sport_code(sport)
    games = (
        games_with_forecasts(sport)
        .filter(status="scheduled", start_time__gt=timezone.now())
        .order_by("start_time", "pk")[:50]
    )
    return JsonResponse(
        {
            "version": 1,
            "league": sport,
            "warning": RISK,
            "games": [
                {
                    "id": g.pk,
                    "start": g.start_time,
                    "home": str(g.home_team),
                    "away": str(g.away_team),
                    "home_probability": g.live[0].home_probability if g.live else None,
                    "generated": g.live[0].generated_at if g.live else None,
                }
                for g in games
            ],
        }
    )
