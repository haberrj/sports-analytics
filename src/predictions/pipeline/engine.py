from collections import defaultdict
from datetime import timedelta
from itertools import groupby

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from games.models import Game
from predictions.models import Backtest, Prediction
from predictions.nfl.models.logistic import NFLLogisticRegressionModel
from predictions.nfl.models.random_forest import NFLRandomForestModel
from predictions.nfl.models.xgboost import NFLXGBoostModel
from predictions.pipeline.dataset import dataset
from predictions.pipeline.metrics import select_model, summarize

VERSION = "team-v1.0"
MODELS = ("logistic", "forest", "xgboost")


def classifier(name):
    """Reuse the existing sport-independent dict-vectorizer pipelines."""
    if name == "logistic":
        model = NFLLogisticRegressionModel()
        model.model.set_params(classifier__C=0.01)
    elif name == "forest":
        model = NFLRandomForestModel(n_estimators=50, max_depth=6, min_samples_leaf=15, n_jobs=1)
    elif name == "xgboost":
        model = NFLXGBoostModel(
            n_estimators=40,
            max_depth=3,
            learning_rate=0.05,
            min_child_weight=5,
            subsample=0.85,
            colsample_bytree=0.8,
            reg_alpha=0,
            reg_lambda=2,
            n_jobs=1,
        )
    else:
        raise ValueError(f"Unknown production model: {name}")
    model.model.set_params(imputer__keep_empty_features=True)
    return model


def contributions(model, features):
    if isinstance(model, (NFLRandomForestModel, NFLXGBoostModel)):
        # Local sensitivity to replacing one input with its training median.
        replacements = []
        keys = []
        for key, median in zip(model.vectorizer.feature_names_, model.model[0].statistics_, strict=True):
            if features.get(key) is not None and features[key] != median:
                keys.append(key)
                replacements.append({**features, key: float(median)})
        base, *altered = model.predict_proba([features, *replacements])
        effects = [
            {
                "feature": key.replace("_", " "),
                "value": round(float(features[key]), 3),
                "delta": round(100 * (base - p), 2),
            }
            for key, p in zip(keys, altered, strict=True)
            if abs(base - p) > 0.0001
        ]
        return sorted(effects, key=lambda t: abs(t["delta"]), reverse=True)[:5]
    if not isinstance(model, NFLLogisticRegressionModel):
        return []
    x = model.vectorizer.transform([features])
    values = model.model[:-1].transform(x)[0] * model.model[-1].coef_[0]
    terms = [
        {"feature": key.replace("_", " "), "value": round(float(features[key]), 3), "log_odds": round(float(value), 4)}
        for key, value in zip(model.vectorizer.feature_names_, values, strict=True)
        if features.get(key) is not None and abs(value) >= 0.0001
    ]
    return sorted(terms, key=lambda t: abs(t["log_odds"]), reverse=True)[:5]


def folds(rows, start, end):
    past = []
    for period, group in groupby(rows, lambda row: row.period):
        test = list(group)
        cutoff = test[0].cutoff
        if start <= cutoff < end:
            train = [row for row in past if row.available <= cutoff and row.label is not None]
            if {r.label for r in train} == {0, 1}:
                yield period, train, test
        past.extend(test)


def predict(model, train, test):
    model.fit([row.features for row in train], [row.label for row in train])
    return model.predict_proba([row.features for row in test])


def compare(sport, start, end):
    if start >= end or end > timezone.now():
        raise ValueError("Provide a completed historical interval with start < end")
    rows = dataset(sport, end)
    periods = {}
    predictions = []
    scores = defaultdict(list)
    for period, train, test in folds(rows, start, end):
        metrics = {}
        for name in MODELS:
            probabilities = predict(classifier(name), train, test)
            pairs = [(p, r.label) for r, p in zip(test, probabilities, strict=True)]
            metrics[name] = summarize(pairs)
            scores[name].extend(pairs)
            for row, p in zip(test, probabilities, strict=True):
                predictions.append(
                    Prediction(
                        game=row.game,
                        training_cutoff=row.cutoff,
                        model=name,
                        version=VERSION,
                        home_probability=p,
                        observed_home_win=bool(row.label),
                        context={"period": period},
                    )
                )
        periods[period] = {"training_games": len(train), "metrics": metrics}
    if not periods:
        raise ValueError("No eligible test periods with both training classes. Import more history.")
    overall = {key: summarize(pairs) for key, pairs in scores.items()}
    report = {"periods": periods, "overall": overall, "selected": select_model(overall)}
    with transaction.atomic():
        run = Backtest.objects.create(
            sport=sport,
            configuration={
                "start": start.isoformat(),
                "end": end.isoformat(),
                "version": VERSION,
                "features": sorted(rows[0].features),
                "seed": 42,
            },
            report=report,
        )
        for snapshot in predictions:
            snapshot.backtest = run
        Prediction.objects.bulk_create(predictions, batch_size=500)
    return run


def generate(sport, days=7):
    if not 1 <= days <= 60:
        raise ValueError("Choose a horizon of 1–60 days")
    now = timezone.now()
    horizon = now + timedelta(days=days)
    name = settings.PRODUCTION_MODELS[sport]
    rows = dataset(sport, now, horizon)
    upcoming = Game.objects.filter(
        season__league__abbreviation=sport, status=Game.Status.SCHEDULED, start_time__gt=now, start_time__lte=horizon
    )
    skipped = dict.fromkeys(upcoming.values_list("pk", flat=True), "insufficient pregame features")
    forecasts = []
    for _, group in groupby(rows, lambda row: row.period):
        games = [row for row in group if row.label is None]
        if not games:
            continue
        cutoff = games[0].cutoff
        train = [
            row for row in rows if row.label is not None and row.available <= cutoff and row.period < games[0].period
        ]
        if {r.label for r in train} != {0, 1}:
            for row in games:
                skipped[row.game.pk] = "need both classes in earlier results"
            continue
        model = classifier(name)
        for row, p in zip(games, predict(model, train, games), strict=True):
            if not 0 <= p <= 1:
                raise ValueError("Invalid probability")
            forecasts.append(
                Prediction(
                    game=row.game,
                    training_cutoff=row.cutoff,
                    model=name,
                    version=VERSION,
                    home_probability=p,
                    context={
                        "terms": contributions(model, row.features),
                        "training_games": len(train),
                        "form": [
                            {
                                "side": side,
                                "scored": row.features.get(
                                    side + "_scored", row.features.get(side + "_points_for_per_game")
                                ),
                                "allowed": row.features.get(
                                    side + "_allowed", row.features.get(side + "_points_allowed_per_game")
                                ),
                            }
                            for side in ("away", "home")
                        ],
                    },
                )
            )
    with transaction.atomic():
        locked = {g.pk: g for g in upcoming.select_for_update()}
        valid = []
        for f in forecasts:
            current = locked.get(f.game_id)
            if current and current.start_time > timezone.now() and current.last_synced_at == f.game.last_synced_at:
                valid.append(f)
                skipped.pop(f.game_id)
            else:
                skipped[f.game_id] = "schedule changed during prediction"
        Prediction.objects.bulk_create(valid)
    return valid, skipped
