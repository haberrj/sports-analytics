"""Fetch raw research inputs into a private directory. Verify frozen input digests before replay."""

import argparse
import hashlib
import json
from pathlib import Path

import requests

ROOT = Path(__file__).parent
CLUBS = (
    "ANA ARI BOS BUF CAR CBJ CGY CHI COL DAL DET EDM FLA LAK MIN MTL NJD NSH NYI "
    "NYR OTT PHI PIT SEA SJS STL TBL TOR VAN VGK WPG WSH"
)


def sources():
    base = "https://github.com/nflverse/nflverse-data/releases/download"
    yield "nfl.csv", "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"
    for year in range(2018, 2024):
        yield f"stats{year}.csv", f"{base}/stats_team/stats_team_week_{year}.csv"
        yield f"inj{year}.csv", f"{base}/injuries/injuries_{year}.csv"
    for year in range(2021, 2024):
        mlb = "https://statsapi.mlb.com/api/v1"
        yield f"mlb{year}.json", f"{mlb}/schedule?sportId=1&season={year}&gameType=R"
        yield f"mlb{year}.teams", f"{mlb}/teams?sportId=1&season={year}"
        yield f"plays{year}.zip", f"https://www.retrosheet.org/downloads/plays/{year}plays.zip"
        for club in CLUBS.split():
            yield f"nhl{year}{club}.json", f"https://api-web.nhle.com/v1/club-schedule-season/{club}/{year}{year + 1}"
        yield (
            f"goalies{year}.zip",
            f"https://peter-tanner.com/moneypuck/downloads/seasonPlayersSummary/goalies/{year}.zip",
        )
    yield "mp.csv", "https://moneypuck.com/moneypuck/playerData/careers/gameByGame/all_teams.csv"
    for line in (ROOT / "stations.txt").read_text().splitlines():
        _, code, station = line.split()
        for year in range(2018, 2025):
            yield f"{code}{year}.gz", f"https://data.meteostat.net/hourly/{year}/{station}.csv.gz"


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--fetch", action="store_true", help="Download missing archives after checking provider terms")
    args = parser.parse_args()
    args.directory.mkdir(parents=True, exist_ok=True)
    frozen = json.loads((ROOT / "inputs.json").read_text())
    changed = []
    for name, url in sources():
        file = args.directory / name
        if not file.exists() and args.fetch:
            with requests.get(url, timeout=120, stream=True) as response:
                response.raise_for_status()
                partial = file.with_suffix(file.suffix + ".partial")
                with partial.open("wb") as target:
                    for part in response.iter_content(1024 * 1024):
                        target.write(part)
                partial.replace(file)
        if not file.exists() or digest(file) != frozen[name]:
            changed.append(name)
    if changed:
        raise SystemExit(f"Missing or revised archives. Do not label this an exact replay: {changed}")
    print(f"Verified {len(frozen)} archived inputs")


if __name__ == "__main__":
    main()
