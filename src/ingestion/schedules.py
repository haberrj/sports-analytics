"""Regular season schedules from MLB Stats API and NHL club schedules."""

from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from django.db import transaction

from games.models import Game, Season
from teams.models import Conference, Division, League, Team, TeamSeason

EASTERN = ZoneInfo("America/New_York")
LEAGUES = {"MLB": "Major League Baseball", "NHL": "National Hockey League"}


def fetch_schedule(sport, year):
    def get(url):
        response = requests.get(url, timeout=45)
        response.raise_for_status()
        return response.json()

    if sport == "MLB":
        api = "https://statsapi.mlb.com/api/v1"
        return {
            "teams": get(f"{api}/teams?sportId=1&season={year}")["teams"],
            "dates": get(f"{api}/schedule?sportId=1&season={year}&gameType=R")["dates"],
        }

    api = "https://api-web.nhle.com/v1"
    standings = get(f"{api}/standings/{year}-12-01" if year < datetime.now(EASTERN).year else f"{api}/standings/now")
    clubs = {team["teamAbbrev"]["default"] for team in standings["standings"]}
    return {
        "groups": {
            t["teamAbbrev"]["default"]: [t.get("conferenceName"), t.get("divisionName")] for t in standings["standings"]
        },
        "games": [
            game
            for club in sorted(clubs)
            for game in get(f"{api}/club-schedule-season/{club}/{year}{year + 1}")["games"]
        ],
    }


def _time(value):
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("An offset is required on game times")
    return dt


def mlb_games(payload, year):
    teams = {team["id"]: team for team in payload["teams"]}
    for day in payload["dates"]:
        for game in day["games"]:
            if game["gameType"] != "R" or int(game["season"]) != year:
                continue
            state = game["status"]
            status = {
                "Final": Game.Status.FINAL,
                "Live": Game.Status.IN_PROGRESS,
                "Preview": Game.Status.SCHEDULED,
            }.get(state["abstractGameState"], Game.Status.SUSPENDED)
            detail = state["detailedState"].lower()
            for keyword, override in [
                ("postpon", Game.Status.POSTPONED),
                ("cancel", Game.Status.CANCELLED),
                ("suspend", Game.Status.SUSPENDED),
                ("delay", Game.Status.SUSPENDED),
            ]:
                if keyword in detail:
                    status = override
                    break
            resume = game.get("resumeDate") or game.get("resumedFromDate")
            fields = {
                "status": status,
                "start_time": None if state.get("startTimeTBD") else _time(game["gameDate"]),
                "venue_code": str(game.get("venue", {}).get("id", "")),
                "neutral_site": game.get("neutralSite", False),
                "result_after": _time(resume) if resume and "T" in resume else None,
            }
            for side in ("home", "away"):
                entry = game["teams"][side]
                t = teams[entry["team"]["id"]]
                fields[side + "_team"] = (t["id"], t["abbreviation"], t["locationName"], t["teamName"])
                fields[side + "_score"] = entry.get("score") if status == Game.Status.FINAL else None
            yield game["gamePk"], fields


def nhl_games(payload, year):
    for game in payload["games"]:
        if game["gameType"] != 2 or str(game["season"]) != f"{year}{year + 1}":
            continue
        status = {
            "FINAL": Game.Status.FINAL,
            "OFF": Game.Status.FINAL,
            "FUT": Game.Status.SCHEDULED,
            "PRE": Game.Status.SCHEDULED,
            "LIVE": Game.Status.IN_PROGRESS,
            "CRIT": Game.Status.IN_PROGRESS,
        }.get(game["gameState"], Game.Status.SUSPENDED)
        schedule = game.get("gameScheduleState")
        if schedule in ("PPD", "CNCL"):
            status = Game.Status.POSTPONED if schedule == "PPD" else Game.Status.CANCELLED
        fields = {
            "status": status,
            "start_time": _time(game["startTimeUTC"]) if schedule != "TBD" else None,
            "neutral_site": game.get("neutralSite", False),
            "venue_code": game.get("venue", {}).get("default", ""),
            "finish_type": {"OT": "overtime", "SO": "shootout", "REG": "regulation"}.get(
                game.get("gameOutcome", {}).get("lastPeriodType")
            ),
        }
        for side in ("home", "away"):
            t = game[side + "Team"]
            fields[side + "_team"] = (t["id"], t["abbrev"], t["placeName"]["default"], t["commonName"]["default"])
            fields[side + "_score"] = t.get("score") if status == Game.Status.FINAL else None
        yield game["id"], fields


@transaction.atomic
def import_schedule(sport, year, payload):
    """Deduplicate shared club feeds, including separate IDs for doubleheaders."""
    parser = mlb_games if sport == "MLB" else nhl_games
    fixtures = {}
    for key, fields in parser(payload, year):
        if fields["home_team"][0] == fields["away_team"][0]:
            raise ValueError(f"Invalid teams in {key}")
        if fields["status"] == Game.Status.FINAL and None in (fields["home_score"], fields["away_score"]):
            raise ValueError(f"Missing final score for {key}")
        if key in fixtures and fixtures[key]["status"] == Game.Status.FINAL:
            continue
        fixtures[key] = fields
    dates = [g["start_time"].date() for g in fixtures.values() if g["start_time"]]
    if not dates:
        raise ValueError("No matching dated regular season fixtures")
    league, _ = League.objects.get_or_create(abbreviation=sport, defaults={"name": LEAGUES[sport]})
    season, _ = Season.objects.get_or_create(
        league=league, name=str(year), defaults={"start_date": min(dates), "end_date": max(dates)}
    )
    season.start_date = min(season.start_date, min(dates))
    season.end_date = max(season.end_date, max(dates))
    season.save()
    groups = payload.get("groups", {})
    if sport == "MLB":
        groups = {
            t["abbreviation"]: [t.get("league", {}).get("name"), t.get("division", {}).get("name")]
            for t in payload["teams"]
        }
    teams = {}
    for key, fields in fixtures.items():
        for side in ("home_team", "away_team"):
            team_id, abbreviation, city, name = fields[side]
            if team_id not in teams:
                identity = {"city": city, "abbreviation": abbreviation, "name": name}
                team, _ = Team.objects.get_or_create(
                    external_id=f"{sport}:{team_id}", defaults={"slug": f"{sport.lower()}-{team_id}", **identity}
                )
                # Import order must not roll a renamed franchise back to its old identity.
                if (
                    any(getattr(team, k) != v for k, v in identity.items())
                    and not team.season_memberships.filter(season__start_date__gt=season.start_date).exists()
                ):
                    for field, value in identity.items():
                        setattr(team, field, value)
                    team.save(update_fields=list(identity))
                conf, division = groups.get(abbreviation, (None, None))
                if conf and division:
                    confcode = {"American League": "AL", "National League": "NL"}.get(conf, conf[:10].upper())
                    c, _ = Conference.objects.get_or_create(
                        league=league, name=conf, defaults={"abbreviation": confcode}
                    )
                    d, _ = Division.objects.get_or_create(
                        conference=c, name=division, defaults={"abbreviation": division.split()[-1].upper()[:10]}
                    )
                    identity.update(conference=c, division=d)
                TeamSeason.objects.update_or_create(team=team, season=season, defaults=identity)
                teams[team_id] = team
            fields[side] = teams[team_id]
        external_id = f"{sport}:{key}"
        if (
            fields["status"] != Game.Status.FINAL
            and Game.objects.filter(external_id=external_id, status=Game.Status.FINAL).exists()
        ):
            continue
        Game.objects.update_or_create(
            external_id=external_id, defaults={"season": season, "phase": "regular_season", **fields}
        )
    return len(fixtures)
