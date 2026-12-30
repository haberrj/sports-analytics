"""Persistent job leases, quota reservations and event-driven forecast refreshes."""

import hashlib
import json
import logging
import os
import time
from datetime import timedelta
from zoneinfo import ZoneInfo

import requests
from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.models import F, Q
from django.utils import timezone

from betting.models import FeedStatus
from betting.services.market_catalog import MarketCatalog
from betting.services.odds_ingestion import OddsIngestionService
from betting.services.oddspapi_client import OddsPapiClient
from games.models import Game
from ingestion.results import IngestionResult
from ingestion.schedules import fetch_schedule, import_schedule
from portal.models import Budget, Incident, Job, Quarantine

logger = logging.getLogger("portal.jobs")


class Paused(Exception):
    """Only raise with a safe, fixed error label."""


def reserve(name, limit, units=1, spacing=0):
    if limit <= 0 or units <= 0:
        raise Paused("quota not configured")
    now = timezone.now()
    with transaction.atomic():
        row, _ = Budget.objects.select_for_update().get_or_create(key=f"{name}:{now.date()}")
        if row.used + units > limit:
            raise Paused("quota exhausted")
        delay = max(0, (row.after - now).total_seconds()) if row.after else 0
        row.after = now + timedelta(seconds=delay + spacing)
        row.used += units
        row.save()
    if delay:
        time.sleep(delay)


class LicensedOdds(OddsPapiClient):
    def _get(self, path, params=None):
        reserve("odds", settings.ODDS_DAILY_LIMIT, spacing=max(1, float(os.getenv("ODDS_REQUEST_SECONDS", "2"))))
        return super()._get(path, params)


def tournament(client, league):
    if override := settings.TOURNAMENTS.get(league):
        return int(override)
    key = "tournament:" + league
    now = timezone.now()
    cached = Job.objects.filter(key=key, due__gt=now).first()
    if cached:
        return cached.state["id"]
    names = {
        "NHL": {"nhl", "national hockey league"},
        "MLB": {"mlb", "major league baseball"},
        "NFL": {"nfl", "national football league"},
    }
    entries = client._get("tournaments", {"sportId": MarketCatalog.SPORT_IDS[league], "language": "en"})
    ids = {
        int(i["tournamentId"])
        for i in entries
        if any(str(i.get(f, "")).strip().lower() in names[league] for f in ("tournamentName", "tournamentSlug"))
    }
    if len(ids) != 1:
        raise Paused("ambiguous or missing tournament, set an override")
    number = ids.pop()
    Job.objects.update_or_create(
        key=key, defaults={"success": now, "due": now + timedelta(days=7), "state": {"id": number}}
    )
    return number


def games(league):
    return Game.objects.filter(season__league__abbreviation=league)


def slate(league):
    now = timezone.now()
    return games(league).filter(status="scheduled", start_time__gt=now, start_time__lte=now + timedelta(days=7))


def season_year(league, now):
    date = now.astimezone(ZoneInfo("America/New_York"))
    return date.year - int(date.month < {"NFL": 4, "NHL": 7, "MLB": 1}[league])


def validate(league):
    all_games = games(league)
    now = timezone.now()
    bad = all_games.filter(
        Q(status="final") & (Q(home_score=None) | Q(away_score=None) | Q(start_time__gt=now))
        | Q(home_team=F("away_team"))
        | Q(home_score__gt={"MLB": 50, "NHL": 30, "NFL": 120}[league])
        | Q(away_score__gt={"MLB": 50, "NHL": 30, "NFL": 120}[league])
    )
    if bad.exists():
        raise Paused("invalid final score or time")
    from django.db.models import Count

    if (
        all_games.exclude(start_time=None)
        .exclude(status__in=["cancelled", "postponed"])
        .values("start_time", "home_team", "away_team")
        .annotate(n=Count("pk"))
        .filter(n__gt=1)
        .exists()
    ):
        raise Paused("duplicate games")
    return {
        "unknown_times": all_games.filter(start_time=None).count(),
        "overdue": all_games.filter(status="scheduled", start_time__lt=now - timedelta(hours=12)).count(),
        "postponed": all_games.filter(status__in=["postponed", "suspended"]).count(),
    }


def load_season(league, year):
    payload = None if league == "NFL" else fetch_schedule(league, year)
    try:
        with transaction.atomic():
            if league == "NFL":
                from ingestion.nfl.service import NFLIngestionService

                results = NFLIngestionService().ingest_season(year, force=True)
                if results.get("games") == IngestionResult.UNAVAILABLE:
                    raise Paused("schedule unavailable")
            else:
                import_schedule(league, year, payload)
            if not games(league).filter(season__name=str(year)).exists():
                raise Paused("empty schedule")
            # Undated historical games are preserved and excluded by the dataset.
            report = validate(league)
    except (ValueError, TypeError, KeyError, Paused, IntegrityError) as exc:
        reason = str(exc) if isinstance(exc, Paused) else "malformed schedule"
        Quarantine.objects.create(league=league, reference=str(year), reason=reason)
        raise Paused(reason) from None
    Quarantine.objects.filter(league=league, reference=str(year), resolved=None).update(resolved=timezone.now())
    return report


def schedule(job, league):
    current = season_year(league, timezone.now())
    loaded = set(job.state.get("years", []))
    for year in range(current - max(1, settings.BACKFILL_YEARS), current + 1):
        if year != current and year in loaded:
            continue
        quality = load_season(league, year)
        if year != current:
            loaded.add(year)
            job.state["years"] = sorted(loaded)
            job.save(update_fields=["state"])
    Job.objects.filter(key=f"forecast:{league}").update(due=timezone.now())
    count = slate(league).count()
    return {
        "season": current,
        "eligible": count,
        "status": "active" if count else "no eligible upcoming games",
        **quality,
    }


def forecast(job, league):
    from predictions.pipeline.engine import MODELS, VERSION, generate

    model = settings.PRODUCTION_MODELS[league]
    if model not in MODELS:
        raise Paused("invalid production model")
    if Quarantine.objects.filter(league=league, resolved=None).exists():
        raise Paused("quarantined schedule")
    now = timezone.now()
    upcoming = slate(league)
    keys = list(upcoming.values_list("pk", flat=True))
    info = {"model": model, "eligible": len(keys)}
    if not keys:
        job.state = {}
        return {**info, "status": "no eligible upcoming games"}
    # Ignore last_synced_at. Imports touch it even when the data has not changed.
    from predictions.pipeline.dataset import available_at, day_start

    digest = hashlib.sha256(f"{VERSION}:{model}:{day_start(now)}".encode())
    for game in games(league).filter(Q(pk__in=keys) | Q(status="final")).order_by("pk"):
        released = bool(game.start_time and available_at(game) <= now)
        digest.update(
            str(
                (
                    game.pk,
                    game.status,
                    game.start_time,
                    game.result_after,
                    game.home_team_id,
                    game.away_team_id,
                    game.home_score,
                    game.away_score,
                    game.neutral_site,
                    game.week_id,
                    released,
                )
            ).encode()
        )
    if league == "NFL":
        from stats.models import NFLTeamProfile

        for profile in NFLTeamProfile.objects.order_by("pk").values():
            digest.update(str({k: v for k, v in profile.items() if not k.endswith("_at")}).encode())
    if job.state.get("input") == digest.hexdigest():
        return {**job.details, **info, "created": 0, "status": "unchanged"}
    with transaction.atomic():
        saved, skipped = generate(league)
        job.state = {"input": digest.hexdigest()}
        result = {
            **info,
            "created": len(saved),
            "skipped": {str(k): v for k, v in skipped.items()},
            "status": "insufficient history" if not saved else "updated",
        }
        job.details = result
        job.save(update_fields=["state", "details"])
    return result


def odds(job, league, book):
    if not slate(league).exists():
        return {"status": "offseason or empty slate"}
    if not os.getenv("ODDSPAPI_TOKEN"):
        raise Paused("missing odds credentials")
    client = LicensedOdds()
    region = book["country"].upper()
    result = OddsIngestionService(client).ingest(
        tournament_id=tournament(client, league),
        sport=league,
        bookmaker=book["key"],
        sportsbook_slug=book["slug"],
        country_code=region,
    )
    FeedStatus.objects.update_or_create(sport=league, bookmaker=book["key"], defaults={"failed": False})
    return vars(result)


def run(key, minutes, task, *args, force=False):
    now = timezone.now()
    with transaction.atomic():
        job, _ = Job.objects.select_for_update().get_or_create(key=key, defaults={"due": now})
        if (job.lease and job.lease > now) or (not force and job.due > now):
            return False
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_try_advisory_lock(12086,%s)", [job.pk])
                if not cursor.fetchone()[0]:
                    return False
        job.lease = now + timedelta(minutes=10)
        job.save(update_fields=["lease"])
    try:
        try:
            job.details = task(job, *args) or {}
            job.error = ""
            job.success = timezone.now()
            job.failures = 0
            job.due = job.success + timedelta(minutes=max(1, minutes))
        except Exception as exc:
            job.failures += 1
            job.error = str(exc) if isinstance(exc, Paused) else type(exc).__name__
            retry = min(3600, 60 * 2 ** min(6, job.failures - 1))
            if isinstance(exc, requests.HTTPError) and exc.response is not None:
                raw = exc.response.headers.get("Retry-After", "")
                if raw.isdigit():
                    retry = max(retry, min(int(raw), 86400))
            job.due = timezone.now() + timedelta(seconds=retry)
            logger.warning(json.dumps({"job": key, "error": job.error, "retry_seconds": retry}))
            if task == odds:
                FeedStatus.objects.update_or_create(sport=args[0], bookmaker=args[1]["key"], defaults={"failed": True})
        job.lease = None
        job.save()
        return True
    finally:
        if connection.vendor == "postgresql":
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(12086,%s)", [job.pk])


def monitor(job):
    from portal.context import post_alert
    from vault.models import Mail

    now = timezone.now()
    issues = {
        "job " + j.key
        for j in Job.objects.exclude(key__startswith="tournament:").exclude(key="monitor")
        if j.error
        or j.due < now - timedelta(minutes=15)
        or j.details.get("overdue")
        or j.details.get("fixtures_unmatched")
        or j.details.get("stale")
    }
    if (
        Mail.objects.filter(send=True, sent=None)
        .filter(Q(attempts__gte=6) | Q(created__lt=now - timedelta(minutes=30)))
        .exists()
    ):
        issues.add("delivery failures")
    if Quarantine.objects.filter(resolved=None).exists():
        issues.add("quarantined inputs")
    for row in Budget.objects.filter(key__endswith=str(now.date())):
        limit = job_limit(row.key.split(":")[0])
        if limit and row.used >= 0.8 * limit:
            issues.add("budget " + row.key.split(":")[0])
    Incident.objects.filter(resolved=None).exclude(key__in=issues).update(resolved=now)
    for key in sorted(issues):
        incident, _ = Incident.objects.get_or_create(key=key)
        if incident.resolved:
            incident.opened = now
            incident.alerted = None
            incident.resolved = None
            incident.save()
        if not incident.alerted and post_alert(key):
            incident.alerted = now
            incident.save()
    return {"open": len(issues)}


def job_limit(provider):
    if provider == "odds":
        return settings.ODDS_DAILY_LIMIT
    if provider == "ai":
        return settings.LLM_CONFIG.get("daily_units", 0)
    return next((source.get("daily_limit") for source in settings.FEEDS if source.get("id") == provider), 0)


def tick(force=False, lane=None):
    from portal.context import analyze, ingest, notify
    from vault.management.commands.private_data import expire
    from vault.services import deliver

    for league in settings.LEAGUES:
        if lane not in (league, None):
            continue
        run("schedule:" + league, settings.SCHEDULE_MINUTES, schedule, league, force=force)
        run("forecast:" + league, settings.SCHEDULE_MINUTES, forecast, league, force=force)
        for book in settings.BOOKS:
            if league in book.get("leagues", settings.LEAGUES):
                run(
                    f"odds:{league}:{book['key']}:{book['country']}",
                    settings.ODDS_MINUTES,
                    odds,
                    league,
                    book,
                    force=force,
                )
    if lane in ("reports", None):
        for source in settings.FEEDS:
            run(
                "feed:" + source["id"],
                source.get("minutes", 10 if source.get("topic") == "news" else 20),
                ingest,
                source,
                force=force,
            )
        if settings.LLM_CONFIG:
            run("context", 10, analyze, force=force)
        run("notifications", 5, notify, force=force)
    if lane in ("mail", None):
        run("mail", 1, lambda j: {"sent": deliver()}, force=force)
        run("retention", 1440, lambda job: expire(), force=force)
    if lane in ("health", None):
        run("monitor", 5, monitor, force=force)
        Job.objects.update_or_create(
            key="heartbeat", defaults={"success": timezone.now(), "due": timezone.now() + timedelta(minutes=2)}
        )
