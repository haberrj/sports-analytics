"""Rebuild the V1 comparison in a dedicated, empty research database."""

import json
from pathlib import Path
from unittest.mock import patch

import django
import polars as pl
from django.db import transaction


@transaction.atomic
def load_nfl(path, year):
    from games.models import Season
    from ingestion.nfl.games import NFLGameIngestor
    from ingestion.nfl.service import NFLIngestionService
    from ingestion.nfl.team_stats import NFLTeamStatsIngestor
    from teams.models import League, Team, TeamSeason

    schedule = pl.read_csv(path / "nfl.csv", infer_schema_length=None).filter(pl.col("season") == year)
    stats = pl.read_csv(path / f"stats{year}.csv", infer_schema_length=None)
    league, _ = League.objects.get_or_create(abbreviation="NFL", defaults={"name": "National Football League"})
    season = Season.objects.create(league=league, name=year, start_date=f"{year}-09-01", end_date=f"{year + 1}-03-01")
    codes = sorted(set(schedule["home_team"]))
    mapping = []
    for code in codes:
        canonical = "LV" if code == "OAK" else code
        identity = {"city": "", "name": canonical, "abbreviation": canonical}
        team, _ = Team.objects.get_or_create(
            external_id=f"NFL:{canonical}", defaults={"slug": f"nfl-{canonical}", **identity}
        )
        TeamSeason.objects.create(team=team, season=season, name=code, city="", abbreviation=code)
        mapping.append({"team_abbr": canonical, "team_id": team.external_id})
    # Replay the provider's raw files through the same import and feature code.
    with (
        patch("nflreadpy.load_schedules", return_value=schedule),
        patch("nflreadpy.load_team_stats", return_value=stats),
        patch("nflreadpy.load_teams", return_value=pl.DataFrame(mapping)),
    ):
        NFLGameIngestor(year).ingest()
        NFLTeamStatsIngestor(year).ingest()
        NFLIngestionService._generate_team_profiles(year)


def main(path):
    from games.models import Game
    from ingestion.schedules import import_schedule
    from teams.models import League

    if Game.objects.exists() or League.objects.exists():
        raise SystemExit("Use an empty, isolated research database")
    for year in range(2018, 2024):
        print("NFL", year, flush=True)
        load_nfl(path, year)
    for year in range(2021, 2024):
        mlb = json.loads((path / f"mlb{year}.json").read_text())
        mlb["teams"] = json.loads((path / f"mlb{year}.teams").read_text())["teams"]
        nhl = {"games": [g for f in sorted(path.glob(f"nhl{year}*.json")) for g in json.loads(f.read_text())["games"]]}
        for sport, payload in [("MLB", mlb), ("NHL", nhl)]:
            print(sport, year, import_schedule(sport, year, payload), flush=True)


if __name__ == "__main__":
    import sys

    django.setup()
    main(Path(sys.argv[1]))
