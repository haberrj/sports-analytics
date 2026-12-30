from collections import Counter, defaultdict
from math import sqrt
from random import Random

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import F, Q
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from betting.models import OddsSnapshot
from games.models import Game, Season
from players.models import NFLPlayer
from portal.context import experimental_scores
from portal.models import Report
from portal.views import games_with_forecasts, sport_code
from predictions.models import Backtest, Prediction
from predictions.pipeline.metrics import summarize
from teams.models import Team, TeamSeason


def coverage(pairs):
    metrics = summarize(pairs)
    if metrics:
        p = metrics["accuracy"]
        n = metrics["games"]
        z = 1.96
        center = p + z * z / (2 * n)
        half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n))
        metrics["interval"] = [(center + d) / (1 + z * z / n) for d in (-half, half)]
    return metrics


def explore(request, sport):
    sport = sport_code(sport)
    seasons = Season.objects.filter(league__abbreviation=sport).order_by("-start_date")
    games = games_with_forecasts(sport)
    runs = Backtest.objects.filter(sport=sport).order_by("-created_at")
    season = request.GET.get("season", "")
    model = request.GET.get("model", "")
    run = request.GET.get("run", "")
    if season:
        games = games.filter(season__name=season)
    models = Prediction.objects.filter(game__in=games).order_by().values_list("model", flat=True).distinct()
    rows = Prediction.objects.filter(game__in=games).select_related(
        "game__season", "game__home_team", "game__away_team"
    )
    if run.isdecimal() and len(run) <= 18:
        rows = rows.filter(backtest=get_object_or_404(runs, pk=run))
    else:
        rows = rows.filter(backtest=None, generated_at__lt=F("game__start_time"))
    if model:
        rows = rows.filter(model=model)
    series = defaultdict(list)
    seen = set()
    pairs = []
    for g, m, p, h, a, final, observed in rows.order_by("-generated_at", "-pk").values_list(
        "game_id",
        "model",
        "home_probability",
        "game__home_score",
        "game__away_score",
        "game__status",
        "observed_home_win",
    ):
        if (g, m) in seen:
            continue
        if observed is None and (final != "final" or h == a or None in (a, h)):
            continue
        seen.add((g, m))
        result = (p, observed if observed is not None else h > a)
        series[m].append(result)
        pairs.append((g, result))
    overall = {}
    for gid, pair in pairs:
        overall.setdefault(gid, pair)
    missed = games.filter(status="final").exclude(pk__in=rows.values_list("game_id", flat=True)).order_by("-start_time")
    records = Paginator(rows.order_by("-game__start_time", "-generated_at", "-pk"), 40).get_page(
        request.GET.get("page")
    )
    for row in records:
        outcome = row.observed_home_win
        if (
            outcome is None
            and row.game.status == "final"
            and row.game.home_score != row.game.away_score
            and None not in [row.game.home_score, row.game.away_score]
        ):
            outcome = row.game.home_score > row.game.away_score
        row.outcome = (
            "Unscored" if outcome is None else ("Correct" if (row.home_probability >= 0.5) == outcome else "Miss")
        )
    params = request.GET.copy()
    params.pop("page", None)
    return render(
        request,
        "performance.html",
        {
            "sport": sport,
            "seasons": seasons,
            "season": season,
            "models": models,
            "model": model,
            "runs": runs,
            "run_id": run,
            "records": records,
            "query": params.urlencode(),
            "metrics": coverage(overall.values()),
            "by_model": {k: coverage(v) for k, v in series.items()},
            "missing": missed.count(),
            "missed": missed[:8],
            "experiments": experimental_scores(sport),
        },
    )


def closing(game, forecast, country=None):
    if not game.start_time or game.start_time > timezone.now():
        return []
    snapshots = (
        OddsSnapshot.objects.filter(
            sportsbook_fixture__game=game,
            market_type="moneyline",
            fetched_at__lt=game.start_time,
            source_changed_at__lt=game.start_time,
            decimal_odds__gt=1,
            side__in=["home", "away"],
        )
        .select_related("sportsbook_fixture__sportsbook_region__sportsbook")
        .order_by("source_changed_at", "pk")
    )
    last = {}
    for quote in snapshots:
        if country and quote.sportsbook_fixture.sportsbook_region.country_code != country:
            continue
        p = getattr(forecast, quote.side + "_probability") if forecast else None
        implied = 1 / float(quote.decimal_odds)
        last[quote.sportsbook_fixture_id, quote.side] = {
            "quote": quote,
            "implied": implied,
            "side": getattr(game, quote.side + "_team"),
            "model": p,
            "gap": 100 * (p - implied) if p is not None else None,
        }
    return last.values()


def news(request, sport):
    sport = sport_code(sport)
    reports = Report.objects.filter(league=sport, superseded=None).select_related("team").order_by("-published")
    if request.GET.get("team"):
        reports = reports.filter(team__slug=request.GET["team"])
    if request.GET.get("topic"):
        reports = reports.filter(topic=request.GET["topic"])
    params = request.GET.copy()
    params.pop("page", None)
    return render(
        request,
        "news.html",
        {
            "sport": sport,
            "teams": teams(sport),
            "query": params.urlencode(),
            "topics": ["news", "lineup", "injury", "stats"],
            "reports": Paginator(reports, 30).get_page(request.GET.get("page")),
        },
    )


def teams(sport):
    return (
        Team.objects.filter(season_memberships__season__league__abbreviation=sport).distinct().order_by("city", "name")
    )


@login_required
def following(request):
    p = request.profile
    query = Q(home_team_id__in=p.teams) | Q(away_team_id__in=p.teams) | Q(season__league__abbreviation__in=p.leagues)
    games = (
        Game.objects.filter(query, status="scheduled", start_time__gt=timezone.now())
        .select_related("season__league", "away_team", "home_team")
        .order_by("start_time")
    )
    reports = Report.objects.filter(Q(team_id__in=p.teams) | Q(league__in=p.leagues), superseded=None).order_by(
        "-published"
    )
    return render(request, "following.html", {"upcoming": games[:24], "reports": reports[:15]})


def team(request, sport, slug):
    sport = sport_code(sport)
    club = get_object_or_404(teams(sport), slug=slug)
    all_games = games_with_forecasts(sport).filter(Q(home_team=club) | Q(away_team=club))
    final = all_games.filter(status="final")
    season = request.GET.get("season")
    other = request.GET.get("against")
    if season:
        final = final.filter(season__name=season)
    if other:
        final = final.filter(Q(home_team__slug=other) | Q(away_team__slug=other))
    final = final.filter(home_score__isnull=False, away_score__isnull=False).order_by("-start_time")
    scored = allowed = wins = ties = n = 0
    for home, h, a in final.values_list("home_team_id", "home_score", "away_score"):
        x, y = (h, a) if home == club.pk else (a, h)
        wins += x > y
        ties += x == y
        scored += x
        allowed += y
        n += 1
    reports = Report.objects.filter(team=club, superseded=None).order_by("-published")
    return render(
        request,
        "team.html",
        {
            "sport": sport,
            "team": club,
            "others": teams(sport).exclude(pk=club.pk),
            "seasons": club.season_memberships.select_related("season").order_by("-season__start_date"),
            "games": final[:12],
            "count": n,
            "wins": wins,
            "ties": ties,
            "losses": n - wins - ties,
            "scored": scored / n if n else None,
            "allowed": allowed / n if n else None,
            "next_games": all_games.filter(status="scheduled", start_time__gt=timezone.now()).order_by("start_time")[
                :8
            ],
            "reports": reports[:20],
            "players": NFLPlayer.objects.filter(nfl_game_stats__team=club).distinct() if sport == "NFL" else [],
        },
    )


def player(request, sport, pk, source):
    sport = sport_code(sport)
    if source == "nfl" and sport == "NFL":
        athlete = get_object_or_404(NFLPlayer, pk=pk)
        stats = (
            athlete.nfl_game_stats.filter(game__status="final")
            .select_related("game__home_team", "game__away_team")
            .order_by("-game__start_time")
        )
        return render(
            request,
            "player.html",
            {
                "sport": sport,
                "athlete": athlete,
                "stats": stats[:24],
                "statuses": athlete.game_statuses.order_by("-captured_at")[:8],
            },
        )
    item = get_object_or_404(Report.objects.exclude(player_key=""), pk=pk, league=sport)
    reports = Report.objects.filter(player_key=item.player_key, league=sport, superseded=None).order_by("-published")
    return render(
        request, "player.html", {"sport": sport, "athlete": item.player or item.player_key, "reports": reports[:30]}
    )


def rank(sport, line):
    wins, losses, ties, ot, diff = line
    played = wins + losses + ties + ot
    return ((2 * wins + ot + ties) if sport == "NHL" else (wins + 0.5 * ties) / max(1, played), wins, diff)


def field(sport, ordered, groups):
    """Return pairs of team IDs for round one, including first-round byes."""
    if len(groups) != {"NFL": 4, "MLB": 3, "NHL": 2}[sport] or None in groups:
        return []
    leaders = [next(t for t in ordered if t in group) for group in groups.values()]
    leaders.sort(key=ordered.index)
    others = [t for t in ordered if t not in leaders]
    if sport == "NHL":
        divisions = [[t for t in ordered if t in group][:3] for group in groups.values()]
        divisions.sort(key=lambda d: ordered.index(d[0]))
        wc = [t for t in ordered if all(t not in d for d in divisions)]
        if len(wc) < 2 or any(len(d) < 3 for d in divisions):
            return []
        a, b = divisions
        return [(a[0], wc[1]), (a[1], a[2]), (b[0], wc[0]), (b[1], b[2])]
    if len(others) < 3:
        return []
    seeds = leaders + others[:3]
    if sport == "NFL":
        return [(seeds[0], None), (seeds[1], seeds[6]), (seeds[2], seeds[5]), (seeds[3], seeds[4])]
    return [(seeds[0], None), (seeds[3], seeds[4]), (seeds[1], None), (seeds[2], seeds[5])]


def playoff_winner(sport, brackets, records, rng):
    """Simulate the current playoff format given two seeded conference fields."""

    def strength(team):
        w, losses, t, ot, _ = records[team]
        # Odds after adding two virtual wins and losses. Avoid certainties for short seasons.
        return (w + 0.5 * t + 2) / (losses + ot + 0.5 * t + 2)

    def series(a, b, best_of):
        if b is None:
            return a
        p = strength(a) / (strength(a) + strength(b))
        return a if sum(rng.random() < p for _ in range(best_of)) > best_of // 2 else b

    champions = []
    for field in brackets:
        first = {"NFL": 1, "MLB": 3, "NHL": 7}[sport]
        next_round = [series(a, b, first) for a, b in field]
        if sport == "NFL":
            # 1 has a bye, then the best remaining seed faces the worst.
            seeds = [a for a, _ in field] + [b for _, b in reversed(field) if b]
            next_round.sort(key=seeds.index)
            next_round = [next_round[i] for i in [0, 3, 1, 2]]
        second = {"NFL": 1, "MLB": 5, "NHL": 7}[sport]
        left = series(*next_round[:2], second)
        right = series(*next_round[2:], second)
        champions.append(series(left, right, 1 if sport == "NFL" else 7))
    return series(*champions, 1 if sport == "NFL" else 7)


def standings(request, sport):
    sport = sport_code(sport)
    seasons = Season.objects.filter(league__abbreviation=sport).order_by("-start_date")
    season = get_object_or_404(seasons, name=request.GET["season"]) if request.GET.get("season") else seasons.first()
    if not season:
        return render(request, "standings.html", {"sport": sport})
    clubs = {
        m.team_id: m
        for m in TeamSeason.objects.filter(season=season)
        .order_by("team__external_id")
        .select_related("team", "division", "conference")
    }
    groups = defaultdict(lambda: defaultdict(set))
    for k, m in clubs.items():
        groups[m.conference_id][m.division_id].add(k)
    table = {k: [0, 0, 0, 0, 0] for k in clubs}
    games = games_with_forecasts(sport).filter(season=season, phase="regular_season")
    remaining = []
    for g in games.order_by("pk"):
        h, a = g.home_team_id, g.away_team_id
        if h not in table or a not in table:
            continue
        if g.status == "scheduled" and g.start_time and g.start_time > timezone.now():
            remaining.append((h, a, g.live[0].home_probability if g.live else 0.5))
        if g.status != "final" or None in (g.home_score, g.away_score):
            continue
        diff = g.home_score - g.away_score
        table[h][4] += diff
        table[a][4] -= diff
        if diff == 0:
            table[h][2] += 1
            table[a][2] += 1
        else:
            winner, loser = (h, a) if diff > 0 else (a, h)
            table[winner][0] += 1
            table[loser][3 if sport == "NHL" and g.finish_type in ("overtime", "shootout") else 1] += 1

    def order(results):
        return sorted(results, key=lambda t: (rank(sport, results[t]), clubs[t].team.external_id), reverse=True)

    def brackets(results):
        ordered = order(results)
        for group in groups.values():
            yield field(sport, [t for t in ordered if any(t in d for d in group.values())], group)

    fields = list(brackets(table)) if len(groups) == 2 and None not in groups else []
    # Incomplete membership data can make a club look artificially likely to qualify.
    complete = len(clubs) == {"MLB": 30, "NFL": 32, "NHL": 32}[sport] and fields and all(fields)
    draws = 200 if request.GET.get("simulate") and complete else 0
    titles = Counter()
    chance = Counter()
    seed = (
        int(request.GET.get("seed", "42"))
        if request.GET.get("seed", "").isdecimal() and len(request.GET["seed"]) <= 8
        else 42
    )
    rng = Random(seed)
    for _ in range(draws):
        sim = {t: r.copy() for t, r in table.items()}
        for h, a, p in remaining:
            w, loser = (h, a) if rng.random() < p else (a, h)
            sim[w][0] += 1
            sim[loser][1] += 1
        simulated = list(brackets(sim))
        titles[playoff_winner(sport, simulated, sim, rng)] += 1
        for matches in simulated:
            chance.update(t for pair in matches for t in pair if t)
    matches = [[(clubs[a], clubs.get(b)) for a, b in pairs] for pairs in fields] if complete else []
    output = [
        (
            clubs[t],
            table[t],
            rank(sport, table[t])[0],
            chance[t] / draws if draws else None,
            titles[t] / draws if draws else None,
        )
        for t in order(table)
    ]
    return render(
        request,
        "standings.html",
        {
            "sport": sport,
            "seasons": seasons,
            "season": season,
            "table": output,
            "brackets": matches,
            "draws": draws,
            "seed": seed,
            "remaining": len(remaining),
        },
    )
