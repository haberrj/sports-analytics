"""Evaluate individual hypotheses without mutating production defaults or live forecasts."""

import json
import sys
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import django
import numpy as np
from sklearn.feature_extraction import DictVectorizer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

django.setup()

from context import baseball, football  # noqa: E402
from hockey import hockey  # noqa: E402

from games.models import Game  # noqa: E402
from predictions.models import Backtest  # noqa: E402
from predictions.pipeline.dataset import dataset  # noqa: E402
from predictions.pipeline.engine import VERSION, classifier, folds, predict  # noqa: E402
from predictions.pipeline.metrics import summarize  # noqa: E402


def margins(train, test):
    regress = make_pipeline(
        DictVectorizer(sparse=False),
        SimpleImputer(strategy="median", keep_empty_features=True),
        StandardScaler(),
        Ridge(alpha=200),
    )
    target = [r.game.home_score - r.game.away_score for r in train]
    regress.fit([r.features for r in train], target)
    return regress.predict([r.features for r in test])


def evaluate(sport, path, output):
    month = 3 if sport == "MLB" else 7
    start = datetime(2023, month, 1, tzinfo=UTC)
    end = datetime(2024, month, 1, tzinfo=UTC)

    def run(year):
        return Backtest.objects.filter(
            sport=sport,
            configuration__version=VERSION,
            configuration__start=datetime(year, month, 1, tzinfo=UTC).isoformat(),
            configuration__end=datetime(year + 1, month, 1, tzinfo=UTC).isoformat(),
        ).latest("pk")

    validation = run(2022)
    holdout = run(2023)
    name = validation.report["selected"]
    baseline = dict(holdout.predictions.filter(model=name).values_list("game_id", "home_probability"))
    games = list(
        Game.objects.filter(
            season__league__abbreviation=sport, status=Game.Status.FINAL, start_time__lt=end
        ).select_related("home_team", "away_team", "season", "week")
    )
    source = {"NFL": football, "MLB": baseball, "NHL": hockey}[sport]
    candidates = dict(source(path, games))
    rows = dataset(sport, end)
    scores = defaultdict(list)
    losses = []
    rng = np.random.default_rng(42)
    for period, train, test in folds(rows, start, end):
        for row in test:
            scores["v1"].append((baseline[row.game.pk], row.label))
        for key in sorted(candidates[test[0].game.pk]):

            def enrich(row, key=key):
                return replace(row, features={**row.features, **candidates[row.game.pk][key]})

            ps = predict(classifier(name), list(map(enrich, train)), list(map(enrich, test)))
            scores[key].extend((p, r.label) for p, r in zip(ps, test, strict=True))
        if sport == "NFL":
            # Use prior chronological residuals from a separate calibration window.
            split = int(0.8 * len(train))
            fitted = margins(train[:split], train[split:])
            errors = np.array([r.game.home_score - r.game.away_score for r in train[split:]]) - fitted
            draws = rng.choice(errors, size=50000)
            for row, margin in zip(test, margins(train, test), strict=True):
                actual = row.game.home_score - row.game.away_score
                losses.append((row.game.external_id, period, float(margin), actual))
                scores["66_simulation"].append((float(np.mean(margin + draws > 0)), row.label))
        print(period, flush=True)
    if len(scores["v1"]) != len(baseline) or not baseline:
        raise ValueError("The original test games do not match")
    metrics = {k: summarize(v) for k, v in scores.items()}
    for key in ("log_loss", "brier", "accuracy", "ece"):
        if abs(metrics["v1"][key] - holdout.report["overall"][name][key]) > 1e-10:
            raise ValueError("Baseline mismatch")
    report = {"model": name, "version": VERSION, "metrics": metrics}
    if losses:
        observed = np.array([a for _, _, m, a in losses])
        errors = np.array([m - a for _, _, m, a in losses])
        report["65_margin"] = {
            "mae": float(np.abs(errors).mean()),
            "rmse": float(np.sqrt(np.mean(errors**2))),
            "zero_margin_mae": float(np.abs(observed).mean()),
            "bias": float(errors.mean()),
        }
        output.with_suffix(".margins.json").write_text(json.dumps(losses))
    output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    evaluate(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]))
