"""Research-only MoneyPuck.com game summaries. See research README for use restrictions."""

import csv
import io
import math
import zipfile
from collections import Counter, defaultdict, deque
from zoneinfo import ZoneInfo

from context import released_games

from predictions.pipeline.dataset import day_start

# Approximate city centres, not inferred itineraries.
CITIES = {
    "ANA": (33.8, -117.9),
    "ARI": (33.4, -112),
    "BOS": (42.4, -71),
    "BUF": (42.9, -78.9),
    "CAR": (35.8, -78.6),
    "CBJ": (40, -83),
    "CGY": (51, -114),
    "CHI": (41.9, -87.6),
    "COL": (39.7, -105),
    "DAL": (32.8, -96.8),
    "DET": (42.3, -83),
    "EDM": (53.5, -113.5),
    "FLA": (26.2, -80.3),
    "LAK": (34, -118.3),
    "MIN": (45, -93.1),
    "MTL": (45.5, -73.6),
    "NJD": (40.7, -74.2),
    "NSH": (36.2, -86.8),
    "NYI": (40.7, -73.7),
    "NYR": (40.8, -74),
    "OTT": (45.3, -75.9),
    "PHI": (39.9, -75.2),
    "PIT": (40.4, -80),
    "SEA": (47.6, -122.3),
    "SJS": (37.3, -121.9),
    "STL": (38.6, -90.2),
    "TBL": (28, -82.5),
    "TOR": (43.6, -79.4),
    "VAN": (49.3, -123.1),
    "VGK": (36.1, -115.2),
    "WPG": (49.9, -97.1),
    "WSH": (38.9, -77),
}


ZONES = {
    team: ZoneInfo("America/" + zone)
    for zone, clubs in {
        "New_York": "BOS BUF CAR CBJ DET FLA MTL NJD NYI NYR OTT PHI PIT TBL TOR WSH",
        "Chicago": "CHI DAL MIN NSH STL WPG",
        "Denver": "CGY COL EDM",
        "Phoenix": "ARI",
        "Los_Angeles": "ANA LAK SEA SJS VAN VGK",
    }.items()
    for team in clubs.split()
}


def shift_hours(origin, game):
    if not origin or game.neutral_site:
        return 0
    start = game.start_time
    a = start.astimezone(ZONES[origin]).utcoffset()
    b = start.astimezone(ZONES[game.home_team.abbreviation]).utcoffset()
    return (b - a).total_seconds() / 3600


def distance(a, b):
    if not a or not b:
        return 0
    x, y = map(math.radians, CITIES[a])
    u, v = map(math.radians, CITIES[b])
    return 6371 * math.acos(min(1, math.sin(x) * math.sin(u) + math.cos(x) * math.cos(u) * math.cos(y - v)))


def hockey(path, games):
    summaries = defaultdict(dict)
    keep = {g.external_id.split(":")[1] for g in games}
    with (path / "mp.csv").open() as stream:
        for r in csv.DictReader(stream):
            if r["gameId"] in keep:
                summaries[r["gameId"], r["home_or_away"]][r["situation"]] = r
    net = defaultdict(list)
    for file in sorted(path.glob("goalies*.zip")):
        with zipfile.ZipFile(file) as archive, archive.open(archive.namelist()[0]) as data:
            for r in csv.DictReader(io.TextIOWrapper(data)):
                if r["situation"] == "all":
                    net[r["gameId"], r["home_or_away"]].append(r)
    recent = defaultdict(lambda: deque(maxlen=30))
    quality = defaultdict(lambda: deque(maxlen=30))
    for game, prior in released_games(games):
        for played in prior:
            gid = played.external_id.split(":")[1]
            for side in ("home", "away"):
                team = getattr(played, side + "_team_id")
                box = summaries[gid, side.upper()]
                appearances = net[gid, side.upper()]
                if not box or not appearances:
                    raise ValueError(f"Missing MoneyPuck data for {gid} {side}")
                for r in appearances:
                    quality[r["playerId"]].append((float(r["goals"]), float(r["ongoal"])))
                likely = max(appearances, key=lambda r: float(r["icetime"]))["playerId"]
                recent[team].append(
                    (
                        day_start(played.start_time),
                        None if played.neutral_site else played.home_team.abbreviation,
                        likely,
                        box,
                    )
                )
        goalie, shots, special, travel = {}, {}, {}, {}
        for side in ("home", "away"):
            history = list(recent[getattr(game, side + "_team_id")])
            if not history:
                continue
            date, city, last, _ = history[-1]
            gap = (day_start(game.start_time) - date).days
            probable = Counter(h[2] for h in reversed(history[-6:]))
            if gap == 1 and len(probable) > 1:
                probable.pop(last, None)
            player, count = probable.most_common(1)[0]
            starts = quality[player]
            goalie[side + "_projected_sv"] = 1 - (sum(a for a, b in starts) + 9) / (sum(b for a, b in starts) + 100)
            goalie[side + "_share"] = count / 6
            for key in ("xGoalsFor", "xGoalsAgainst"):
                shots[side + "_" + key] = sum(float(h[3]["all"][key]) for h in history) / len(history)
            for situation, key in (("5on4", "goalsFor"), ("4on5", "goalsAgainst")):
                units = [h[3][situation] for h in history]
                special[side + "_" + situation] = (
                    3600 * (sum(float(u[key]) for u in units) + 6) / (3600 + sum(float(u["iceTime"]) for u in units))
                )
            travel[side + "_rest"] = min(gap - 1, 5)
            travel[side + "_b2b"] = int(gap == 1)
            travel[side + "_density"] = sum((day_start(game.start_time) - h[0]).days <= 7 for h in history)
            travel[side + "_shift"] = shift_hours(city, game) if gap <= 4 else 0
            travel[side + "_km"] = (
                distance(city, game.home_team.abbreviation) if gap <= 4 and not game.neutral_site else 0
            )
        yield (
            game.pk,
            {
                "72_goalie": goalie,
                "73_xg": shots,
                "74_special": special,
                "74_with_xg": {**shots, **special},
                "75_schedule": travel,
            },
        )
