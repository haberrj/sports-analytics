from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from heapq import heappop, heappush
from itertools import groupby
from zoneinfo import ZoneInfo

from django.db.models import Min

from games.models import Game, Season
from predictions.nfl.dataset import NFLTrainingDataService
from predictions.nfl.preprocessing import NFLPreprocessingService
from stats.models import NFLTeamProfile

EASTERN = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class Example:
    game: Game
    period: str
    cutoff: datetime
    available: datetime
    features: dict

    @property
    def label(self):
        if self.game.status != Game.Status.FINAL or None in (self.game.home_score, self.game.away_score):
            return None
        if self.game.home_score == self.game.away_score:
            return None
        return int(self.game.home_score > self.game.away_score)


def day_start(stamp):
    """A baseball/hockey day starts at 06:00 Eastern, after the West Coast slate."""
    local = stamp.astimezone(EASTERN)
    return datetime.combine((local - timedelta(hours=6)).date(), time(6), tzinfo=EASTERN)


def available_at(game):
    last = max(game.start_time, game.result_after or game.start_time)
    return max(day_start(last) + timedelta(days=1), last + timedelta(hours=6))


def rolling_features(history, game):
    features = {"neutral_site": int(game.neutral_site)}
    for side in ("home", "away"):
        scores = history[getattr(game, side + "_team_id")]
        if not scores:
            return None
        n = len(scores)
        features.update(
            {
                f"{side}_scored": sum(a for a, b in scores) / n,
                f"{side}_allowed": sum(b for a, b in scores) / n,
                f"{side}_win_rate": sum(a > b for a, b in scores) / n,
            }
        )
    return features


def daily_examples(games, as_of):
    history = defaultdict(lambda: deque(maxlen=30))
    waiting = []
    for boundary, group in groupby(games, lambda g: day_start(g.start_time)):
        cutoff = min(as_of, boundary)
        while waiting and waiting[0][0] <= cutoff:
            _, _, played = heappop(waiting)
            history[played.home_team_id].append((played.home_score, played.away_score))
            history[played.away_team_id].append((played.away_score, played.home_score))
        for game in group:
            available = available_at(game)
            if game.status == Game.Status.FINAL and None not in (game.home_score, game.away_score):
                heappush(waiting, (available, game.external_id or str(game.pk), game))
            features = rolling_features(history, game)
            if features:
                yield Example(game, boundary.date().isoformat(), cutoff, available, features)


def nfl_examples(games, as_of):
    excluded = NFLPreprocessingService.METADATA_COLUMNS | NFLPreprocessingService.TARGET_COLUMNS
    # League-relative values depend on all earlier results. An out-of-order
    # completion invalidates even profiles for teams not involved in that game.
    last_available = None
    profiles = defaultdict(list)
    # A final with no kickoff is absent from the timeline but can still be in
    # every team's league-relative aggregates. Fall back to an earlier profile.
    undated = dict(
        Game.objects.filter(season__league__abbreviation="NFL", status=Game.Status.FINAL, start_time=None)
        .values("season_id")
        .annotate(first_week=Min("week__number"))
        .values_list("season_id", "first_week")
    )
    for profile in NFLTeamProfile.objects.select_related("through_week").order_by("through_week__number"):
        first_unknown = undated.get(profile.season_id)
        if first_unknown is not None and profile.through_week.number >= first_unknown:
            continue
        profiles[profile.season_id, profile.team_id].append(profile)
    seasons = list(
        Season.objects.filter(league__abbreviation="NFL").order_by("start_date").values_list("pk", flat=True)
    )
    previous = dict(zip(seasons[1:], seasons[:-1], strict=True))

    def before(game, team_id):
        current = profiles[game.season_id, team_id]
        earlier = next((p for p in reversed(current) if p.through_week.number < game.week.number), None)
        prior = profiles[previous.get(game.season_id), team_id]
        return earlier or (prior[-1] if prior else None)

    for (season, week), group in groupby(games, lambda g: (g.season.name, g.week.number)):
        fixtures = list(group)
        cutoff = min(as_of, min(g.start_time for g in fixtures))
        if last_available is None or last_available <= cutoff:
            for game in fixtures:
                row = NFLTrainingDataService.from_profiles(
                    game, before(game, game.home_team_id), before(game, game.away_team_id)
                )
                if row:
                    features = {k: v for k, v in row.items() if k not in excluded}
                    yield Example(game, f"{season}-W{week:02d}", cutoff, available_at(game), features)
        for game in fixtures:
            if game.status == Game.Status.FINAL:
                last_available = max(last_available or game.start_time, available_at(game))


def dataset(sport, as_of, horizon=None):
    """Bound historical labels by as_of. Only scheduled rows may extend past it."""
    games = Game.objects.filter(
        season__league__abbreviation=sport,
        start_time__isnull=False,
        status__in=[Game.Status.FINAL, Game.Status.SCHEDULED],
    ).select_related("season", "week", "home_team", "away_team")
    if sport == "NFL":
        games = games.filter(week__isnull=False).order_by(
            "season__start_date", "week__number", "start_time", "external_id"
        )
        examples = nfl_examples(games, as_of)
    else:
        examples = daily_examples(games.order_by("start_time", "external_id"), as_of)
    return [
        row
        for row in examples
        if (row.label is not None and row.available <= as_of)
        or (horizon and row.game.status == Game.Status.SCHEDULED and as_of < row.game.start_time <= horizon)
    ]
