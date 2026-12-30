from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.utils import timezone

from betting.models import OddsSnapshot
from games.models import Game


def outbound(url):
    if url:
        try:
            URLValidator(schemes=["https"])(url)
            if urlsplit(url).username is not None:
                return None
        except (ValidationError, ValueError):
            return None
        return url
    return None


def moneylines(game, forecast=None, favourite=None, country=None):
    """Collapse each side to its newest quote, retaining the ordered observations."""
    now = timezone.now()
    rows = (
        OddsSnapshot.objects.filter(
            sportsbook_fixture__game=game,
            market_type="moneyline",
            side__in=["home", "away"],
            decimal_odds__gt=1,
            source_changed_at__lte=now,
        )
        .select_related("sportsbook_fixture__sportsbook_region__sportsbook")
        .order_by("source_changed_at", "pk")
    )
    groups = defaultdict(list)
    for quote in rows:
        groups[quote.sportsbook_fixture_id, quote.side].append(quote)
    offers = []
    best = defaultdict(Decimal)
    for (_, side), history in groups.items():
        quote = history[-1]
        fixture = quote.sportsbook_fixture
        region = fixture.sportsbook_region
        if country and region.country_code != country:
            continue
        last_seen = fixture.checked_at or quote.source_changed_at
        current = (
            game.status == Game.Status.SCHEDULED
            and game.start_time
            and game.start_time > now
            and (fixture.scheduled_start is None or fixture.scheduled_start == game.start_time)
            and (fixture.active_snapshots is None or quote.pk in fixture.active_snapshots)
            and now - timedelta(minutes=settings.ODDS_FRESH_MINUTES) <= last_seen <= now
        )
        if current:
            best[side] = max(best[side], quote.decimal_odds)
        implied = 1 / float(quote.decimal_odds)
        model = getattr(forecast, side + "_probability") if forecast and current else None
        offers.append(
            {
                "quote": quote,
                "history": history,
                "region": region,
                "current": current,
                "team": getattr(game, side + "_team"),
                "side": side,
                "implied": implied if current else None,
                "expected": None if model is None else 100 * (model * float(quote.decimal_odds) - 1),
                "model": model,
                "gap": None if model is None else 100 * (model - implied),
                "preferred": region.sportsbook_id == favourite,
                "url": outbound(fixture.event_url) if current else None,
            }
        )
    for offer in offers:
        offer["best"] = offer["current"] and best[offer["side"]] == offer["quote"].decimal_odds
    return sorted(offers, key=lambda x: (x["side"], not x["preferred"], not x["current"], -x["quote"].decimal_odds))
