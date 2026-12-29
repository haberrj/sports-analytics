from dataclasses import asdict
from math import isfinite, log

from predictions.evaluation import ClassificationEvaluator


def summarize(pairs):
    """Score (home probability, outcome) pairs, including one-class periods."""
    pairs = list(pairs)
    if not pairs:
        return {}
    if any(not isfinite(p) or not 0 <= p <= 1 or y not in (0, 1) for p, y in pairs):
        raise ValueError("Expected finite probabilities and binary outcomes")
    n = len(pairs)
    bins = ClassificationEvaluator._calibration(
        probabilities=[p for p, y in pairs], targets=[int(y) for p, y in pairs], num_bins=10
    )
    return {
        "games": n,
        "accuracy": sum((p >= 0.5) == y for p, y in pairs) / n,
        "brier": sum((p - y) ** 2 for p, y in pairs) / n,
        "log_loss": -sum(log(max(1e-15, p if y else 1 - p)) for p, y in pairs) / n,
        "ece": ClassificationEvaluator._expected_calibration_error(bins, total_count=n),
        "bins": [asdict(b) for b in bins],
    }


def select_model(metrics):
    if not metrics or len({m["games"] for m in metrics.values()}) != 1:
        raise ValueError("Compare models on the same games")
    return min(
        metrics,
        key=lambda m: (metrics[m]["log_loss"], metrics[m]["brier"], metrics[m]["ece"], -metrics[m]["accuracy"], m),
    )
