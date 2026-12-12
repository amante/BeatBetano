"""Exploratory calibration and paired matchday uncertainty for 1X2 forecasts."""
import math
import random
from collections import defaultdict

CLASSES = ("home", "draw", "away")


def calibration_by_class(predictions, rows, bins=10):
    if bins < 2 or len(predictions) != len(rows) or not rows:
        raise ValueError("Calibration requires aligned predictions, results and bins")
    output = {}
    for class_index, name in enumerate(CLASSES):
        groups = [[] for _ in range(bins)]
        for prediction, row in zip(predictions, rows):
            if len(prediction) != 3:
                raise ValueError("Expected 1X2 probabilities")
            outcome = 0 if row["hg"] > row["ag"] else 1 if row["hg"] == row["ag"] else 2
            probability = prediction[class_index]
            if not math.isfinite(probability) or not 0 <= probability <= 1:
                raise ValueError("Invalid class probability")
            index = min(bins - 1, int(probability * bins))
            groups[index].append((probability, int(outcome == class_index)))
        records = []
        for index, values in enumerate(groups):
            if not values:
                continue
            n = len(values)
            forecast = sum(p for p, _ in values) / n
            observed = sum(y for _, y in values) / n
            records.append({
                "lower": index / bins, "upper": (index + 1) / bins, "n": n,
                "mean_probability": forecast, "observed_rate": observed,
                "calibration_error": forecast - observed,
            })
        output[name] = records
    return {"games": len(rows), "bins_per_class": bins, "classes": output,
            "interpretation": "Descriptive reliability only; sparse bins are unstable."}


def _scores(prediction, row):
    outcome = 0 if row["hg"] > row["ag"] else 1 if row["hg"] == row["ag"] else 2
    brier = sum((p - int(i == outcome)) ** 2 for i, p in enumerate(prediction))
    log_loss = -math.log(max(prediction[outcome], 1e-15))
    return brier, log_loss


def paired_matchday_bootstrap(predictions, baseline, rows, replicates=2000, seed=20261211):
    """Bootstrap paired model-minus-baseline losses by resampling matchdays."""
    if len(predictions) != len(rows) or not rows or len(baseline) != 3:
        raise ValueError("Bootstrap inputs must be non-empty and aligned")
    if replicates < 100:
        raise ValueError("At least 100 bootstrap replicates required")
    dates = defaultdict(list)
    for index, row in enumerate(rows):
        dates[row["date"]].append(index)
    matchdays = [dates[day] for day in sorted(dates)]
    if len(matchdays) < 2:
        return {"status": "insufficient_matchdays", "matchdays": len(matchdays),
                "replicates": 0, "deltas": None}
    rng = random.Random(seed)
    deltas = {"brier": [], "log_loss": []}
    for _ in range(replicates):
        sampled = [rng.choice(matchdays) for _ in matchdays]
        indices = [index for group in sampled for index in group]
        differences = {"brier": 0.0, "log_loss": 0.0}
        for index in indices:
            model_scores = _scores(predictions[index], rows[index])
            baseline_scores = _scores(baseline, rows[index])
            differences["brier"] += model_scores[0] - baseline_scores[0]
            differences["log_loss"] += model_scores[1] - baseline_scores[1]
        n = len(indices)
        for metric in deltas:
            deltas[metric].append(differences[metric] / n)
    def quantile(values, q):
        ordered = sorted(values)
        position = (len(ordered) - 1) * q
        lower = int(position)
        upper = min(lower + 1, len(ordered) - 1)
        fraction = position - lower
        return ordered[lower] * (1 - fraction) + ordered[upper] * fraction
    summary = {}
    for metric, values in deltas.items():
        summary[metric] = {
            "mean_delta_model_minus_baseline": sum(values) / len(values),
            "interval_95": [quantile(values, .025), quantile(values, .975)],
            "lower_is_better": True,
        }
    return {
        "status": "exploratory_paired_cluster_bootstrap",
        "matchdays": len(matchdays), "replicates": replicates, "seed": seed,
        "resampling_unit": "calendar matchday; all matches on sampled date travel together",
        "deltas": summary,
        "interpretation": "An interval crossing zero is inconclusive; this is not a promotion test.",
    }
