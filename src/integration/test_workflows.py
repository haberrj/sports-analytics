from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError
from django.urls import reverse
from django.utils import timezone

from betting.models import (
    FeedStatus,
    OddsSnapshot,
    Preferences,
    Sportsbook,
    SportsbookFixture,
    SportsbookRegion,
    TrackedBet,
)
from betting.services.odds_ingestion import OddsIngestionService
from games.models import Game, Season, Week
from ingestion.schedules import import_schedule
from portal.markets import moneylines
from predictions.models import Prediction
from predictions.pipeline.dataset import dataset, day_start
from predictions.pipeline.engine import MODELS, compare, folds, generate
from predictions.pipeline.metrics import select_model, summarize
from stats.models import NFLTeamProfile
from teams.models import League, Team, TeamSeason

pytestmark = pytest.mark.django_db

START = datetime(2023, 1, 1, 18, tzinfo=UTC)


def slate(sport):
    league = League.objects.create(name=sport, abbreviation=sport)
    season = Season.objects.create(league=league, name="2023", start_date=START.date(), end_date="2023-12-31")
    teams = []
    for code in ["West", "East"]:
        t = Team.objects.create(external_id=code, city="North", name=code, abbreviation=code, slug=code)
        TeamSeason.objects.create(team=t, season=season, name=code, abbreviation=code, city=t.city)
        teams.append(t)
    games = []
    for i in range(7):
        week = Week.objects.create(season=season, number=i + 1) if sport == "NFL" else None
        final = i < 6
        game = Game.objects.create(
            external_id=f"{sport}:{i}",
            season=season,
            week=week,
            start_time=START + timedelta(days=i * 7) if final else timezone.now() + timedelta(days=2),
            home_team=teams[0],
            away_team=teams[1],
            status="final" if final else "scheduled",
            home_score=(i % 2) * 4 if final else None,
            away_score=1 if final else None,
        )
        if week and final:
            for team in teams:
                NFLTeamProfile.objects.create(team=team, season=season, through_week=week, points_for_per_game=i + 1)
        games.append(game)
    return games


@pytest.mark.parametrize("sport", ["NFL", "MLB", "NHL"])
def test_periods_predictions_and_history(sport, settings, client):
    games = slate(sport)
    end = START + timedelta(days=60)
    start = day_start(games[3].start_time)
    rows = dataset(sport, end)
    periods = list(folds(rows, start, end))
    assert [len(train) for _, train, _ in periods] == [2, 3, 4]
    for _, train, test in periods:
        assert max(r.available for r in train) <= min(r.cutoff for r in test)
        assert not {r.game.pk for r in train}.intersection(r.game.pk for r in test)
        assert not {"week", "game_id", "home_score", "home_win", "away_score"} & set(test[0].features)
    if sport == "NFL":
        assert rows[0].features["home_points_for_per_game"] == 1
    run = compare(sport, start, end)
    assert run.predictions.count() == 9
    for name in MODELS:
        assert set(run.predictions.filter(model=name).values_list("game_id", flat=True)) == {g.pk for g in games[3:6]}
        assert run.report["overall"][name]["games"] == 3
    assert all(0 <= p.home_probability <= 1 and p.training_cutoff <= p.game.start_time for p in run.predictions.all())
    assert client.get(reverse("performance", args=[sport])).context["metrics"] == {}
    settings.PRODUCTION_MODELS = {sport: "logistic"}
    for _ in range(2):
        made, skipped = generate(sport)
        assert not skipped
        assert len(made) == 1 and made[0].game == games[-1]
        assert made[0].model == "logistic"
        assert made[0].home_probability + made[0].away_probability == pytest.approx(1)
    assert games[-1].predictions.count() == 2
    with pytest.raises(ValueError):
        made[0].save()
    assert "created" in call_forecast(sport)


def call_forecast(sport):
    out = StringIO()
    call_command("forecast", "live", sport, stdout=out)
    return out.getvalue()


def test_selection_favours_probability_quality():
    good = summarize([(0.48, 1), (0.1, 0), (0.9, 1), (0.51, 0)])
    poor = summarize([(0.51, 1), (0.49, 0), (0.51, 1), (0.999, 0)])
    assert poor["accuracy"] > good["accuracy"]
    assert select_model({"logistic": good, "forest": poor}) == "logistic"
    assert summarize([(1, 1), (0, 0)])["ece"] == 0
    with pytest.raises(ValueError):
        summarize([(float("nan"), 1)])


def test_same_day_and_delayed_results_are_embargoed():
    games = slate("MLB")
    games[1].result_after = games[4].start_time
    games[1].save()
    games[3].start_time = games[2].start_time + timedelta(hours=4)
    games[3].save()
    rows = dataset("MLB", games[4].start_time)
    assert [r.game.pk for r in rows] == [games[2].pk, games[3].pk]
    assert rows[0].features == rows[1].features
    assert rows[0].features["home_scored"] == 0
    assert len(dataset("MLB", games[5].start_time)) == 4


def test_future_week_cannot_change_training_row():
    games = slate("NFL")
    before = dataset("NFL", games[4].start_time)
    NFLTeamProfile.objects.filter(through_week__number__gte=5).update(points_for_per_game=1000)
    assert before == dataset("NFL", games[4].start_time)
    games[0].result_after = games[3].start_time
    games[0].save()
    assert not dataset("NFL", games[3].start_time)
    with pytest.raises(CommandError):
        call_command("forecast", "backtest", "NFL")
    with pytest.raises(ValueError):
        generate("NFL", 0)


def test_undated_final_cannot_enter_later_league_profiles():
    games = slate("NFL")
    games[2].start_time = None
    games[2].save()
    rows = dataset("NFL", games[5].start_time)
    assert [row.game.pk for row in rows] == [games[i].pk for i in (1, 3, 4)]
    assert [row.features["home_points_for_per_game"] for row in rows] == [1, 2, 2]


@pytest.mark.parametrize("sport", ["MLB", "NHL"])
def test_schedule_replays_and_transitions(sport):
    if sport == "MLB":
        teams = [{"id": i, "teamName": str(i), "locationName": "City", "abbreviation": str(i)} for i in (1, 2)]
        entry = {
            "gamePk": 123,
            "gameDate": "2024-01-02T18:00:00Z",
            "season": "2024",
            "gameType": "R",
            "status": {"abstractGameState": "Preview", "detailedState": "Scheduled"},
            "teams": {"home": {"team": {"id": 1}}, "away": {"team": {"id": 2}}},
        }
        payload = {"teams": teams, "dates": [{"games": [entry, entry]}]}
    else:

        def team(i):
            return {"id": i, "placeName": {"default": "City"}, "abbrev": str(i), "commonName": {"default": str(i)}}

        entry = {
            "id": 123,
            "startTimeUTC": "2024-01-02T18:00:00Z",
            "season": 20242025,
            "gameType": 2,
            "gameState": "FUT",
            "homeTeam": team(1),
            "awayTeam": team(2),
        }
        payload = {"games": [entry, entry]}
    assert import_schedule(sport, 2024, payload) == 1
    game = Game.objects.get()
    assert game.status == "scheduled" and game.home_score is None
    if sport == "MLB":
        entry["status"] = {"abstractGameState": "Final", "detailedState": "Final"}
        entry["teams"]["home"]["score"] = 4
        entry["teams"]["away"]["score"] = 1
    else:
        entry.update(gameState="OFF", gameOutcome={"lastPeriodType": "OT"})
        entry["homeTeam"]["score"] = 4
        entry["awayTeam"]["score"] = 1
    for _ in range(2):
        import_schedule(sport, 2024, payload)
    game.refresh_from_db()
    assert Game.objects.count() == 1 and TeamSeason.objects.count() == 2 and Team.objects.count() == 2
    assert game.home_score == 4 and game.status == "final"
    if sport == "NHL":
        assert game.finish_type == "overtime"
    else:
        # Backfilling an old schedule must preserve the latest team identity.
        teams[0]["teamName"] = "New"
        entry.update(gamePk=456, season="2025", gameDate="2025-01-02T18:00:00Z")
        import_schedule(sport, 2025, payload)
        teams[0]["teamName"] = "Old"
        entry.update(gamePk=123, season="2024", gameDate="2024-01-02T18:00:00Z")
        import_schedule(sport, 2024, payload)
        assert Team.objects.get(pk=game.home_team_id).name == "New"
        assert TeamSeason.objects.get(team_id=game.home_team_id, season=game.season).name == "Old"


@pytest.mark.parametrize("sport", ["NFL", "NHL", "MLB"])
def test_match_event_and_preserve_line_movement(sport, client):
    game = slate(sport)[-1]
    with patch("betting.services.odds_ingestion.OddsPapiClient") as provider:
        api = provider.return_value
        api.get_participants.return_value = {"101": "North West", "102": "North East"}
        market_name = {
            "NFL": "Winner (incl. overtime)",
            "NHL": "Winner (incl. overtime and shootout)",
            "MLB": "Winner (incl. extra innings)",
        }[sport]
        api.get_markets.return_value = [
            {
                "sportId": {"NFL": 14, "MLB": 13, "NHL": 15}[sport],
                "marketType": "moneyline",
                "marketId": 1,
                "marketName": market_name,
                "outcomes": [{"outcomeId": 1, "outcomeName": "1"}, {"outcomeId": 2, "outcomeName": "2"}],
            }
        ]
        outcome = {"price": 1.8, "changedAt": (timezone.now() - timedelta(hours=3)).isoformat()}
        book = {"markets": {"1": {"outcomes": {"1": {"players": {"0": outcome}}}}}}
        api.get_odds_by_tournament.return_value = [
            {
                "fixtureId": "event",
                "startTime": game.start_time.isoformat(),
                "participant1Id": 101,
                "participant2Id": 102,
                "bookmakerOdds": {"sample": book},
            }
        ]
        service = OddsIngestionService()

        def refresh():
            return service.ingest(
                tournament_id=2,
                sport=sport,
                bookmaker="sample",
                sportsbook_slug="sample",
                country_code="CA",
            )

        assert refresh().snapshots_created == 1
        assert refresh().snapshots_existing == 1
        for mins, price in [(10, 2.1), (5, 2.2)]:
            outcome.update(price=price, changedAt=(timezone.now() - timedelta(minutes=mins)).isoformat())
            assert refresh().snapshots_created == 1
        offer = moneylines(game)[0]
        assert [x.decimal_odds for x in offer["history"]] == [Decimal("1.8"), Decimal("2.1"), Decimal("2.2")]
        assert offer["current"] and offer["implied"] == pytest.approx(1 / 2.2)
        game.start_time += timedelta(days=1)
        game.save()
        assert not moneylines(game)[0]["current"]
        refresh()
        assert not moneylines(game)[0]["current"]
        event = api.get_odds_by_tournament.return_value[0]
        event["startTime"] = game.start_time.isoformat()
        refresh()
        assert moneylines(game)[0]["current"]
        api.get_odds_by_tournament.return_value = []
        service.ingest(tournament_id=3, sport=sport, bookmaker="sample", sportsbook_slug="sample", country_code="CA")
        assert moneylines(game)[0]["current"]
        refresh()
        assert not moneylines(game)[0]["current"]
        api.get_odds_by_tournament.return_value = [{**event, "fixtureId": "conflict"}, event]
        assert refresh().fixtures_unmatched == 1
        assert moneylines(game)[0]["current"]
        book["suspended"] = True
        refresh()
        assert not moneylines(game)[0]["current"]
        assert OddsSnapshot.objects.count() == 3
        api.get_markets.side_effect = RuntimeError("secret")
        with pytest.raises(CommandError, match="Odds refresh failed"):
            call_command("ingest_odds", tournament_id=2, bookmaker="sample", sport=sport)
        assert FeedStatus.objects.get().failed
        assert b"failed to refresh" in client.get(reverse("game", args=[sport, game.pk])).content


def snapshot(game, slug="book", price="2.00", minutes=2, link="https://example.org/event"):
    book, _ = Sportsbook.objects.get_or_create(slug=slug, defaults={"name": slug})
    region, _ = SportsbookRegion.objects.get_or_create(sportsbook=book, country_code="CA")
    fixture, _ = SportsbookFixture.objects.get_or_create(
        game=game, sportsbook_region=region, defaults={"event_url": link}
    )
    return OddsSnapshot.objects.create(
        sportsbook_fixture=fixture,
        market_type="moneyline",
        side="home",
        decimal_odds=Decimal(price),
        source_changed_at=timezone.now() - timedelta(minutes=minutes),
        external_market_id="market",
        external_outcome_id="win",
    )


def test_dashboard_detail_and_auth_flow(client):
    assert b"No upcoming" in client.get("/").content
    game = slate("NFL")[-1]
    detail = reverse("game", args=["NFL", game.pk])

    def acknowledge():
        client.post("/safety/", {"adult": "on", "understand": "on", "region": "CA"})

    acknowledge()
    empty = client.get(detail)
    assert b"Prediction unavailable" in empty.content and b"No moneyline" in empty.content
    assert client.get("/games/MLB/999999/").status_code == 404
    assert client.get("/games/other/").status_code == 404
    Prediction.objects.create(
        game=game, home_probability=0.61, model="forest", version="v1", training_cutoff=timezone.now()
    )
    offer = snapshot(game)
    second = snapshot(game, "other", "1.75", link="javascript:alert(1)")
    assert b"61.0%" in client.get("/").content
    content = client.get(detail).content
    for token in [b"61.0%", b"39.0%", b"2.00", b"1.75", b"50.0%", b"+11.00", b"+22.00%"]:
        assert token in content
    assert content.count(b"Best price") == 1 and b"javascript:alert" not in content
    target = reverse("track", args=[offer.pk])
    assert client.post(target, {"stake": 15, "mode": "real"}).status_code == 302
    assert not TrackedBet.objects.exists()
    user = get_user_model().objects.create_user("test", password="unique-in-test")
    assert client.post("/accounts/login/", {"username": "test", "password": "unique-in-test"}).status_code == 302
    assert client.get(target).status_code == 302
    acknowledge()
    assert client.get(target).status_code == 200
    for stake, mode in [(0, "real"), ("10.123", "mock"), (1, "invalid"), (-1, "real")]:
        assert client.post(target, {"stake": stake, "mode": mode}).context["form"].errors
    assert client.post(target, {"stake": "12.50", "mode": "mock", "price": 555, "owner": 999}).status_code == 302
    bet = TrackedBet.objects.get()
    assert bet.owner == user and bet.price == Decimal("2") and bet.result == "pending"
    other = second.sportsbook_fixture.sportsbook_region.sportsbook
    client.post("/accounts/preferences/", {"odds_format": "american", "sportsbook": other.pk})
    assert Preferences.objects.get(owner=user).sportsbook == other
    assert b"+100" in client.get(detail).content
    assert client.get(detail).context["offers"][0]["preferred"]
    snapshot(game, price="1.50", minutes=1)
    client.post(target, {"stake": 11, "mode": "mock"})
    assert TrackedBet.objects.count() == 1
    game.status = "final"
    game.home_score, game.away_score = 4, 1
    game.save()
    history = client.get("/bets/")
    record = history.context["records"][0]
    assert record.price == 2 and record.result == "won" and record.payout == 25
    assert history.context["summaries"][0]["roi"] == 1
    assert history.context["summaries"][1]["roi"] is None
    client.post("/accounts/logout/")
    assert client.get("/bets/").status_code == 302
    client.force_login(get_user_model().objects.create_user("someone"))
    assert client.get("/bets/").context["hidden"]
    acknowledge()
    assert not client.get("/bets/").context["records"]
    assert b"2.00" in client.get(detail).content


def test_scores_and_stale_price(client):
    game = slate("MLB")[-1]
    quote = snapshot(game, minutes=80)
    assert not moneylines(game)[0]["best"]
    bet = TrackedBet(price=Decimal("1.85"), stake=Decimal("10"), snapshot=quote)
    game.status = "final"
    game.home_score, game.away_score = 2, 3
    assert bet.profit == -10 and bet.payout == 0
    game.home_score = 3
    assert bet.result == "void" and bet.profit == 0 and bet.payout == 10
    game.status = "cancelled"
    assert bet.result == "void"
    assert client.get("/health/").json() == {"status": "ok"}
    with patch("portal.views.connection.cursor", side_effect=OperationalError("sensitive")):
        result = client.get("/health/")
        assert result.status_code == 503 and b"sensitive" not in result.content


def test_performance_uses_last_pregame_forecast_only(client):
    game = slate("NHL")[1]
    for p, hours in ((0.1, -3), (0.8, -1), (0.9, 1)):
        Prediction.objects.create(
            game=game,
            home_probability=p,
            model="logistic",
            version="v1",
            training_cutoff=START,
            generated_at=game.start_time + timedelta(hours=hours),
        )
    metrics = client.get("/performance/NHL/").context["metrics"]
    assert metrics["games"] == 1 and metrics["brier"] == pytest.approx(0.04)


@pytest.mark.parametrize("model", MODELS)
def test_live_explanations_and_missing_profiles(model, settings, client):
    game = slate("NFL")[-1]
    settings.PRODUCTION_MODELS = {"NFL": model}
    forecasts, skipped = generate("NFL")
    assert not skipped
    context = forecasts[0].context
    assert context["training_games"] == 5
    assert context["form"][1]["scored"] == 6
    assert forecasts[0].model == model
    assert b"Per game" in client.get(reverse("game", args=["NFL", game.pk])).content
    NFLTeamProfile.objects.filter(team=game.home_team).delete()
    missing, skipped = generate("NFL")
    assert not missing and game.pk in skipped


def test_forecast_validation_and_deferred_result():
    game = slate("NHL")[-1]
    assert generate("NHL", 1) == ([], {})
    with pytest.raises(CommandError):
        call_command("forecast", "live", "NHL", start="2023-01-01")
    with pytest.raises(ValueError):
        compare("NHL", START, game.start_time)
    with pytest.raises(ValueError):
        compare("NHL", START, START + timedelta(days=1))
    with pytest.raises(CommandError):
        call_command("ingest_schedule", "NHL", 2024, file=Path("/missing/archive.json"))


def test_schedule_network_failure_and_replay(tmp_path):
    import json

    from requests import Timeout

    with patch("ingestion.schedules.requests.get", side_effect=Timeout):
        with pytest.raises(CommandError):
            call_command("ingest_schedule", "MLB", 2024)
    file = tmp_path / "feeds.json"
    file.write_text(json.dumps({"games": []}))
    with pytest.raises(CommandError, match="No matching"):
        call_command("ingest_schedule", "NHL", 2024, file=file)
    assert not Game.objects.exists()
