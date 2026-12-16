"""Compare a team+goalie model with prior-season NHL EDGE features added.

Both models use the same chronological fit/validation/holdout fixtures. This
report is evidence only and never promotes a model or changes PULSO output.
"""
import argparse
import json
import math
from datetime import date
from pathlib import Path

from nhl.pulso_goalie_model_269 import logit, predict, score, split, train

BASE_FEATURES = (
    "home_goalie_prior_sv", "away_goalie_prior_sv",
    "home_team_prior_strength", "away_team_prior_strength",
)
EDGE_FEATURES = (
    "edge_5v5_sv_diff", "edge_high_danger_sv_diff", "edge_goals_against_diff",
)
FEATURE_MAP = {
    "edge_5v5_sv_diff": ("edge_home_save_pct_5v5", "edge_away_save_pct_5v5", 1),
    "edge_high_danger_sv_diff": ("edge_home_save_pct_high_danger", "edge_away_save_pct_high_danger", 1),
    "edge_goals_against_diff": ("edge_home_goals_against_average", "edge_away_goals_against_average", -1),
}


def feature_vector(row, include_edge):
    values = [float(row[name]) for name in BASE_FEATURES]
    if not all(math.isfinite(x) for x in values):
        raise ValueError("Nonfinite baseline feature")
    if not all(0 <= value <= 1 for value in values[:2]):
        raise ValueError("Invalid goalie prior save percentage")
    if include_edge:
        for name in EDGE_FEATURES:
            home, away, direction = FEATURE_MAP[name]
            values.append((float(row[home]) - float(row[away])) * direction)
    return values


def _check_rows(rows):
    seen = set()
    clean = []
    for row in rows:
        gid = str(row.get("game_id", ""))
        if not gid or gid in seen:
            raise ValueError("Missing or duplicate fixture")
        seen.add(gid)
        if row.get("ml_winner") not in ("home", "away"):
            raise ValueError("Invalid outcome")
        game_day = date.fromisoformat(row["date"])
        if date.fromisoformat(row["feature_as_of_date"]) >= game_day:
            raise ValueError("Baseline feature leaks postgame data")
        season = row.get("edge_metric_season", "")
        year, month, _ = map(int, row["date"].split("-"))
        current_start = year if month >= 7 else year - 1
        expected = f"{current_start - 1}{current_start}"
        if season != expected:
            raise ValueError("EDGE feature is not from the preceding completed season")
        feature_vector(row, True)
        clean.append(row)
    return sorted(clean, key=lambda x: (x["date"], str(x["game_id"])))


def _fit_score(fit_rows, validation_rows, holdout_rows, include_edge):
    vector = lambda row: feature_vector(row, include_edge)
    outcome = lambda row: int(row["ml_winner"] == "home")
    fit_x = [vector(row) for row in fit_rows]
    fit_y = [outcome(row) for row in fit_rows]
    val_x = [vector(row) for row in validation_rows]
    val_y = [outcome(row) for row in validation_rows]
    hold_x = [vector(row) for row in holdout_rows]
    hold_y = [outcome(row) for row in holdout_rows]
    model = train(fit_x, fit_y)
    val_raw = [predict(model, x) for x in val_x]
    calibration = train([[logit(p)] for p in val_raw], val_y, l2=.005)
    raw = [predict(model, x) for x in hold_x]
    calibrated = [predict(calibration, [logit(p)]) for p in raw]
    return {"uncalibrated_holdout": score(raw, hold_y),
            "calibrated_holdout": score(calibrated, hold_y),
            "calibration_fitted_on": "validation_only",
            "coefficients": model, "platt_calibration": calibration}


def evaluate(report):
    if report.get("kind") != "nhl_historical_prior_season_edge_features_281" or report.get("official_predictions") != 0 or report.get("odds_used") is not False:
        raise ValueError("Expected prior-season EDGE research features")
    rows = _check_rows(report.get("eligible_rows", []))
    if len(rows) != report.get("eligible_count"):
        raise ValueError("EDGE feature count mismatch")
    if len({row["date"] for row in rows}) < 6:
        return {"kind": "nhl_edge_goalie_chronological_ablation_282", "source_game_count": report.get("source_game_count"),
            "eligible_rows": len(rows), "blocked_rows": report.get("blocked_count"), "status": "blocked_insufficient_chronological_sample",
            "decision": "do_not_connect_to_probability_yet", "official_predictions": 0, "odds_used": False,
            "note": "Not enough EDGE-eligible dates to create fit, validation and holdout partitions."}
    groups, (fit_end, validation_end) = split(rows)
    fit, validation, holdout = groups
    if min(len(fit), len(validation), len(holdout)) < 100:
        return {"kind": "nhl_edge_goalie_chronological_ablation_282", "source_game_count": report.get("source_game_count"),
            "eligible_rows": len(rows), "fit_n": len(fit), "validation_n": len(validation), "holdout_n": len(holdout),
            "fit_through": fit_end, "validation_through": validation_end, "status": "blocked_insufficient_chronological_sample",
            "decision": "do_not_connect_to_probability_yet", "official_predictions": 0, "odds_used": False,
            "note": "Each chronological partition needs at least 100 matched games before comparing models."}
    baseline = _fit_score(fit, validation, holdout, False)
    challenger = _fit_score(fit, validation, holdout, True)
    b = baseline["calibrated_holdout"]
    c = challenger["calibrated_holdout"]
    improves = c["brier"] < b["brier"] and c["log_loss"] < b["log_loss"]
    return {"kind": "nhl_edge_goalie_chronological_ablation_282", "status": "evaluated", "source_game_count": report.get("source_game_count"),
        "eligible_rows": len(rows), "fit_n": len(fit), "validation_n": len(validation), "holdout_n": len(holdout),
        "fit_through": fit_end, "validation_through": validation_end,
        "base_features": list(BASE_FEATURES), "edge_features": list(EDGE_FEATURES),
        "baseline_team_goalie": baseline, "challenger_team_goalie_plus_edge": challenger,
        "incremental_brier": round(c["brier"] - b["brier"], 6),
        "incremental_log_loss": round(c["log_loss"] - b["log_loss"], 6),
        "beats_baseline_both_metrics": improves,
        "decision": "eligible_for_prospective_shadow_review" if improves else "do_not_connect_to_probability_yet",
        "automatic_promotion": False, "official_predictions": 0, "odds_used": False,
        "note": "Same fixtures and time split for both models; EDGE predictors use only the completed season before each game. Holdout evaluation is one research screen, not certification."}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--features", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    result = evaluate(json.loads(Path(args.features).read_text()))
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, indent=2))
    print(json.dumps({key: result.get(key) for key in ("eligible_rows", "fit_n", "validation_n", "holdout_n",
        "incremental_brier", "incremental_log_loss", "beats_baseline_both_metrics", "decision")}))


if __name__ == "__main__":
    main()
