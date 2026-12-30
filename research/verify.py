"""Check a V1 archive replay against the frozen results and each stored prediction."""

import argparse
import json
from collections import defaultdict
from datetime import datetime
from math import isclose
from pathlib import Path

import django

django.setup()

from predictions.models import Backtest  # noqa: E402
from predictions.pipeline.dataset import dataset  # noqa: E402
from predictions.pipeline.engine import MODELS, VERSION, folds  # noqa: E402
from predictions.pipeline.metrics import select_model, summarize  # noqa: E402

RESULTS = Path(__file__).parent / "results"


def check_scores(actual, expected, location):
    for key in ("games", "accuracy", "brier", "log_loss", "ece"):
        if not isclose(actual[key], expected[key], abs_tol=1e-10):
            raise ValueError(f"{location}: {key} {actual[key]} differs from {expected[key]}")
    for left, right in zip(actual["bins"], expected["bins"], strict=True):
        if left.keys() != right.keys() or any(not isclose(left[k], right[k], abs_tol=1e-10) for k in left):
            raise ValueError(f"{location}: calibration bins differ")


def verify(name, reference):
    sport = name.split("-")[0]
    start, end = (datetime.fromisoformat(reference[key]) for key in ("start", "end"))
    run = Backtest.objects.filter(
        sport=sport,
        configuration__start=reference["start"],
        configuration__end=reference["end"],
        configuration__version=VERSION,
    ).latest("pk")
    for key in ("features", "version", "seed"):
        if run.configuration[key] != reference[key]:
            raise ValueError(f"{name}: unexpected {key}")
    predictions = {(p.model, p.game_id): p for p in run.predictions.all()}
    totals = defaultdict(list)
    rows = dataset(sport, end)
    if not rows or sorted(rows[0].features) != reference["features"]:
        raise ValueError(f"{name}: empty or incompatible dataset")
    periods = set()
    for period, train, test in folds(rows, start, end):
        periods.add(period)
        training_ids = {row.game.pk for row in train}
        if max(row.available for row in train) > min(row.cutoff for row in test):
            raise ValueError(f"{period}: training includes an unavailable result")
        stored = run.report["periods"][period]
        if stored["training_games"] != len(train) or any(row.game.pk in training_ids for row in test):
            raise ValueError(f"{period}: wrong training count or training overlaps test data")
        for model in MODELS:
            pairs = []
            for row in test:
                prediction = predictions.pop((model, row.game.pk))
                if (
                    prediction.training_cutoff != row.cutoff
                    or row.cutoff > row.game.start_time
                    or prediction.context["period"] != period
                    or prediction.observed_home_win != row.label
                ):
                    raise ValueError(f"{period} {model}: bad forecast association for {row.game.external_id}")
                pairs.append((prediction.home_probability, row.label))
            check_scores(summarize(pairs), stored["metrics"][model], f"{period} {model}")
            totals[model].extend(pairs)
    if predictions or len(periods) != reference["period_count"] or periods != set(run.report["periods"]):
        raise ValueError(f"{name}: unexpected periods or leftover predictions")
    metrics = {model: summarize(pairs) for model, pairs in totals.items()}
    for model in MODELS:
        check_scores(metrics[model], run.report["overall"][model], f"{name} {model} in database")
        check_scores(metrics[model], reference["metrics"][model], f"{name} {model} in archive")
    if select_model(metrics) != reference["selected"] or run.report["selected"] != reference["selected"]:
        raise ValueError(f"{name}: model ranking changed")
    print(f"{name} verified {len(periods)} periods and {sum(map(len, totals.values()))} forecasts", flush=True)


def verify_experiments(directory):
    for league, filename in {"NFL": "football", "MLB": "baseball", "NHL": "hockey"}.items():
        archived = json.loads((RESULTS / f"{filename}.json").read_text())
        actual = json.loads((directory / f"{league}.json").read_text())
        for field in ("version", "model"):
            if actual[field] != archived[field]:
                raise ValueError(f"{league}: experimental {field} changed")
        if actual["metrics"].keys() != archived["metrics"].keys():
            raise ValueError(f"{league}: unexpected set of experiments")
        for candidate, scores in archived["metrics"].items():
            check_scores(actual["metrics"][candidate], scores, f"{league} {candidate}")
        if league == "NFL":
            for key, expected in archived["65_margin"].items():
                if not isclose(actual["65_margin"][key], expected, abs_tol=1e-10):
                    raise ValueError(f"Margin regression {key} changed")
        print(f"{league} experimental metrics match the archive")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--experiments", type=Path, help="Also compare the NFL, MLB and NHL experiment JSON files")
    args = parser.parse_args()
    for name, reference in json.loads((RESULTS / "v1.json").read_text()).items():
        verify(name, reference)
    if args.experiments:
        verify_experiments(args.experiments)
