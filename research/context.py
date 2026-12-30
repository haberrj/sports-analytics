"""Research-only covariates. Never derive starters or weather from the target box score."""

import csv
import gzip
from collections import Counter, defaultdict, deque
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path

from predictions.pipeline.dataset import available_at, day_start


def released_games(games):
    """Provide completed games before the next prediction boundary, including delayed results."""
    pending = deque(sorted(games, key=available_at))
    for game in sorted(games, key=lambda g: g.start_time):
        prior = []
        while pending and available_at(pending[0]) <= day_start(game.start_time):
            prior.append(pending.popleft())
        yield game, prior


ALIASES = {
    "COL": "DEN",
    "NYJ": "NYG",
    "LAC": "LA",
    "BOS": "NE",
    "AZ": "ARI",
    "CHC": "CHI",
    "CWS": "CHI",
    "LAA": "LA",
    "LAD": "LA",
    "NYM": "NYG",
    "NYY": "NYG",
    "WSH": "WAS",
    "TEX": "DAL",
}
STATIONS = {
    t: s for t, s, _ in (line.split() for line in Path(__file__).with_name("stations.txt").read_text().splitlines())
}


@lru_cache(maxsize=48)
def hourly(path):
    observations = {}
    with gzip.open(path, "rt") as file:
        for row in csv.DictReader(file):
            if all(row.get(k) and row[k + "_source"] in {"isd_lite", "ghcnh", "metar"} for k in ("temp", "wspd")):
                dt = datetime(*(int(row[k]) for k in ("year", "month", "day", "hour")), tzinfo=UTC)
                observations[dt] = (float(row["temp"]), float(row["wspd"]))
    return observations


def weather(path, game, indoor):
    code = game.home_team.abbreviation
    station = STATIONS[ALIASES.get(code, code)]
    # Allow two full hours for reporting. No interpolated weather or final game-time conditions.
    stamp = (game.start_time.astimezone(UTC) - timedelta(hours=2)).replace(minute=0, second=0, microsecond=0)
    reading = None if game.neutral_site or indoor else hourly(path / f"{station}{stamp.year}.gz").get(stamp)
    return {
        "covered": int(indoor),
        "no_observation": int(reading is None),
        "temp": reading[0] if reading else 15,
        "wind": reading[1] if reading else 0,
    }


def football(path, games):
    reports = defaultdict(list)
    for file in sorted(path.glob("inj*.csv")):
        with file.open() as stream:
            for r in csv.DictReader(stream):
                if r["date_modified"] and r["report_status"] in {"Out", "Doubtful", "Questionable"}:
                    reports[r["season"], int(r["week"]), r["team"]].append(r)
    with (path / "nfl.csv").open() as stream:
        schedule = {r["game_id"]: r for r in csv.DictReader(stream)}
    with_stats = {}
    for file in sorted(path.glob("stats*.csv")):
        if file.stem == "stats":
            continue
        with file.open() as stream:
            for r in csv.DictReader(stream):
                with_stats[r["game_id"], r["team"]] = r

    starters = defaultdict(lambda: deque(maxlen=6))
    quality = defaultdict(lambda: deque(maxlen=16))
    last = {}
    for game, prior in released_games(games):
        for played in prior:
            for side in ("home", "away"):
                team = getattr(played, side + "_team").abbreviation
                last[team] = played.start_time
                qb = schedule[played.external_id][side + "_qb_id"]
                stats = with_stats.get((played.external_id, team))
                if qb and stats:
                    starters[team].appendleft(qb)
                    quality[qb].append((float(stats["passing_epa"] or 0), int(stats["attempts"] or 0)))
        rest, injury, passer = {}, {}, {}
        for side in ("home", "away"):
            team = getattr(game, side + "_team").abbreviation
            gap = (game.start_time - last[team]).total_seconds() / 86400 if team in last else 7
            rest[side + "_rest"] = min(14, gap)
            rest[side + "_short"] = int(gap < 5)
            visible = [
                r
                for r in reports[game.season.name, game.week.number, team]
                if datetime.fromisoformat(r["date_modified"]) < game.start_time - timedelta(hours=2)
            ]
            out = {r["gsis_id"] for r in visible if r["report_status"] == "Out"}
            injury[side + "_out"] = len(out)
            injury[side + "_uncertain"] = len(visible) - len(out)
            injury[side + "_qb_out"] = int(any(r["position"] == "QB" and r["gsis_id"] in out for r in visible))
            projected = next((q for q in starters[team] if q not in out), None)
            history = quality[projected]
            passer[side + "_qb_epa"] = sum(x for x, n in history) / (100 + sum(n for x, n in history))
            passer[side + "_starts"] = len(history)
            passer[side + "_change"] = int(bool(starters[team]) and starters[team][0] != projected)
        venue = game.home_team.abbreviation
        context = weather(
            path, game, venue in {"ATL", "ARI", "DAL", "DET", "HOU", "IND", "LA", "LAC", "LV", "MIN", "NO"}
        )
        context["turf"] = int(
            venue in {"ATL", "BUF", "DAL", "DET", "HOU", "IND", "LA", "LAC", "MIN", "NE", "NO", "NYG", "NYJ", "SEA"}
        )
        yield game.pk, {"61_rest": rest, "62_injuries": injury, "63_projected_qb": passer, "64_venue": context}


def load_plays(path):
    import io
    import zipfile

    import polars as pl

    columns = [
        "gid",
        "gametype",
        "batteam",
        "pitteam",
        "batter",
        "pitcher",
        "pa",
        "ab",
        "single",
        "double",
        "triple",
        "hr",
        "br2_pre",
        "br3_pre",
        "nump",
        "walk",
        "k",
        "inning",
        "score_v",
        "score_h",
    ]
    for file in sorted(path.glob("plays*.zip")):
        with zipfile.ZipFile(file) as archive:
            df = pl.read_csv(
                io.BytesIO(archive.read(archive.namelist()[0])),
                columns=columns,
                schema_overrides={"br2_pre": pl.String, "br3_pre": pl.String, "nump": pl.String},
                infer_schema_length=10000,
            )
        df = df.filter((pl.col("gametype") == "regular") & (pl.col("pa") == 1)).select(
            "gid",
            "batteam",
            "pitteam",
            "batter",
            "pitcher",
            "ab",
            pl.sum_horizontal("single", "double", "triple", "hr").alias("hit"),
            (pl.col("br2_pre").is_not_null() | pl.col("br3_pre").is_not_null()).alias("risp"),
            ((pl.col("inning") >= 7) & ((pl.col("score_v") - pl.col("score_h")).abs() <= 1)).alias("close"),
            (pl.col("k") - pl.col("walk")).alias("kw"),
            pl.col("nump").cast(pl.Int64, strict=False).fill_null(0),
        )
        yield from df.iter_rows()


RETRO = {
    "AZ": "ARI",
    "CHC": "CHN",
    "CWS": "CHA",
    "KC": "KCA",
    "LAA": "ANA",
    "LAD": "LAN",
    "NYM": "NYN",
    "NYY": "NYA",
    "SD": "SDN",
    "SF": "SFN",
    "STL": "SLN",
    "TB": "TBA",
    "WSH": "WAS",
}


def baseball(path, games):
    from itertools import groupby

    events = defaultdict(list)
    for gid, bat, pit, *event in load_plays(path):
        events[gid].append((bat, pit, *event))
    if not events:
        raise ValueError("Missing parsed regular-season plays")
    outcomes = {}
    ordered = sorted(games, key=lambda g: (g.home_team_id, g.start_time))
    for (team, date), group in groupby(ordered, lambda g: (g.home_team.abbreviation, day_start(g.start_time).date())):
        prefix = RETRO.get(team, team) + date.strftime("%Y%m%d")
        day = list(group)
        for i, g in enumerate(day, 1):
            # Do not guess doubleheader order for suspended games.
            if g.result_after or g.start_time.date() != day_start(g.start_time).date() and len(day) > 1:
                continue
            gid = prefix + (str(i) if len(day) > 1 else "0")
            plays = events.get(gid, [])
            away = g.away_team.abbreviation
            if plays and {p[0] for p in plays} == {RETRO.get(away, away), RETRO.get(team, team)}:
                outcomes[g.pk] = plays
    if len(outcomes) < 0.9 * len(games):
        raise ValueError(f"Only {len(outcomes)} Retrosheet games matched out of {len(games)}")
    recent = defaultdict(lambda: deque(maxlen=30))
    hitters = defaultdict(lambda: deque(maxlen=200))
    pitchers = defaultdict(lambda: deque(maxlen=300))
    parks = defaultdict(lambda: deque(maxlen=100))
    for game, prior in released_games(games):
        for played in prior:
            parks[played.venue_code].append(played.home_score + played.away_score)
            if played.pk not in outcomes:
                continue
            box = defaultdict(Counter)
            for bat, pit, batter, pitcher, ab, hit, risp, close, kw, pitches in outcomes[played.pk]:
                offense, defense = box[bat], box[pit]
                defense.setdefault("starter", pitcher)
                offense.setdefault("lineup", set()).add(batter)
                hitters[batter].append((hit, ab))
                pitchers[pitcher].append(kw)
                if risp:
                    offense.update(risp_hits=hit, risp_ab=ab)
                if close:
                    offense.update(close_hits=hit, close_ab=ab)
                if pitcher == defense["starter"]:
                    defense["starter_pa"] += 1
                else:
                    defense.update(relief=1, workload=pitches, kw=kw)
            for team, stats in box.items():
                recent[team].append((day_start(played.start_time), stats))
        clutch, rotation, pen, workload, lineup = {}, {}, {}, {}, {}
        for side in ("home", "away"):
            team = getattr(game, side + "_team").abbreviation
            prior_stats = recent[RETRO.get(team, team)]
            totals = Counter()
            candidates = Counter()
            projected = None
            usage = 0
            for i, (date, stats) in enumerate(reversed(prior_stats)):
                age = (day_start(game.start_time) - date).days
                totals.update({k: v for k, v in stats.items() if isinstance(v, int)})
                if i < 3:
                    candidates.update(sorted(stats["lineup"]))
                if age <= 3:
                    usage += stats["workload"]
                if 5 <= age <= 7 and not projected and stats["starter_pa"] >= 12:
                    projected = stats["starter"]
            for key in ("risp", "close"):
                clutch[side + "_" + key] = (totals[key + "_hits"] + 12.5) / (totals[key + "_ab"] + 50)
            rotation[side + "_starter_kw"] = (sum(pitchers[projected]) + 15) / (100 + len(pitchers[projected]))
            rotation[side + "_unknown"] = int(not projected)
            pen[side + "_relief_kw"] = (totals["kw"] + 15) / (totals["relief"] + 100)
            workload[side + "_pitches"] = usage
            projected_nine = [player for player, count in candidates.most_common(9)]
            lineup[side + "_avg"] = sum(
                (sum(h for h, a in hitters[player]) + 12.5) / (sum(a for h, a in hitters[player]) + 50)
                for player in projected_nine
            ) / max(1, len(projected_nine))
            lineup[side + "_continuity"] = sum(n == 3 for n in candidates.values())
        park = parks[game.venue_code]
        yield (
            game.pk,
            {
                "67_situational": clutch,
                "68_rotation": rotation,
                "69_bullpen": pen,
                "69_workload": workload,
                "70_park": {"park_runs": (sum(park) + 450) / (50 + len(park))},
                "70_weather": weather(
                    path, game, game.home_team.abbreviation in {"AZ", "HOU", "MIA", "MIL", "SEA", "TB", "TEX", "TOR"}
                ),
                "71_lineup": lineup,
            },
        )
