"""Connect the NHL opponent-style walk-forward candidate to daily joint scenarios.

This is a separate experimental probability. It never replaces the published NHL
baseline and uses only completed opponent-style source records dated before the
target NHL schedule day.
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from nhl.opponent_style_walkforward import (
    _forecast,
    _league_prior,
    _team_game_record,
    _team_rates,
    _valid_record,
    home_win_probability,
    WINDOWS,
    LOCATION_COEFFICIENTS,
    MIN_PRIOR_GAMES,
)


def _utc(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must include timezone")
    return parsed.astimezone(timezone.utc)


def _read(path):
    if not path or not Path(path).is_file():
        return {}
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _history(source):
    if source.get("kind") != "nhl_gamecenter_opponent_style_source_audit_v1":
        return [], {"missing_or_invalid_source_report": 1}
    rows, excluded, seen = [], {}, set()
    for item in source.get("games", []):
        if not isinstance(item, dict) or item.get("status") != "captured":
            excluded["not_captured"] = excluded.get("not_captured", 0) + 1
            continue
        profile = item.get("team_style_profile")
        row = {
            "game_id": str(item.get("game_id", "")),
            "date": item.get("date"),
            "home": item.get("home"),
            "away": item.get("away"),
            "result_final": {
                "home_goals": item.get("home_goals"),
                "away_goals": item.get("away_goals"),
            },
            "opponent_style_features_version": 1,
            "opponent_style_profile": profile,
            "retrieved_at_utc": item.get("retrieved_at_utc"),
        }
        valid, reason = _valid_record(row)
        if not valid:
            excluded[reason] = excluded.get(reason, 0) + 1
            continue
        if not row["game_id"] or row["game_id"] in seen:
            excluded["duplicate_or_missing_game_id"] = excluded.get("duplicate_or_missing_game_id", 0) + 1
            continue
        try:
            _utc(row["retrieved_at_utc"])
            datetime.strptime(str(row["date"]), "%Y-%m-%d")
        except (TypeError, ValueError):
            excluded["invalid_date_or_capture_time"] = excluded.get("invalid_date_or_capture_time", 0) + 1
            continue
        seen.add(row["game_id"])
        rows.append(row)
    rows.sort(key=lambda item: (item["date"], item["game_id"]))
    return rows, dict(sorted(excluded.items()))


def _validation_config(report):
    if report.get("kind") != "nhl_opponent_style_chronological_evaluation_v1":
        return None, "walkforward_validation_report_unavailable"
    window = report.get("feature_window_games")
    alpha = report.get("close_location_coefficient")
    if type(window) is not int or window not in WINDOWS:
        return None, "invalid_walkforward_window"
    if type(alpha) not in (int, float) or alpha not in LOCATION_COEFFICIENTS:
        return None, "invalid_walkforward_coefficient"
    tune = report.get("tune_window") or {}
    holdout = report.get("untouched_holdout") or {}
    baseline = holdout.get("baseline") or {}
    candidate = holdout.get("candidate") or {}
    delta = report.get("holdout_delta_candidate_minus_baseline") or {}
    if not baseline or not candidate or not delta:
        return None, "walkforward_holdout_metrics_missing"
    return {
        "window": window,
        "alpha": float(alpha),
        "holdout_games": holdout.get("games"),
        "holdout_from": holdout.get("from"),
        "tune_through_exclusive": tune.get("through_exclusive"),
        "validation_input_rows_sha256": report.get("input_rows_sha256"),
        "baseline_metrics": baseline,
        "candidate_metrics": candidate,
        "holdout_delta": delta,
        "improved_moneyline_brier": (report.get("interpretation") or {}).get("improved_moneyline_brier"),
        "improved_team_goal_poisson_nll": (report.get("interpretation") or {}).get("improved_team_goal_poisson_nll"),
        "report_kind": report["kind"],
    }, None


def _score_game(game, target_day, source, validation, rows, excluded):
    start = _utc(game["start_utc"])
    created = source.get("created_at_utc")
    try:
        if not created or _utc(created) >= start:
            return {"status": "source_report_not_available_before_puck_drop",
                    "candidate_probability": None, "official_probability_changed": False}
    except (TypeError, ValueError):
        return {"status": "source_report_capture_time_invalid",
                "candidate_probability": None, "official_probability_changed": False}
    prior = []
    for row in rows:
        if row["date"] >= target_day:
            continue
        try:
            if _utc(row["retrieved_at_utc"]) >= start:
                continue
        except (TypeError, ValueError):
            continue
        prior.append(row)
    if config.get("tune_through_exclusive") and config["tune_through_exclusive"] > target_day:
        return {"status": "walkforward_tuning_uses_future_games",
                "tune_through_exclusive": config["tune_through_exclusive"],
                "target_schedule_day": target_day,
                "candidate_probability": None, "official_probability_changed": False}
    if len(prior) < MIN_PRIOR_GAMES:
        return {"status": "insufficient_prior_style_history",
                "prior_games": len(prior), "minimum_prior_games": MIN_PRIOR_GAMES,
                "candidate_probability": None, "official_probability_changed": False}

    config, error = _validation_config(validation)
    if error:
        return {"status": error, "prior_games": len(prior),
                "candidate_probability": None, "official_probability_changed": False}
    team_history = {}
    for team in (game["home"], game["away"]):
        history = []
        for prior_game in prior:
            if team in (prior_game["home"], prior_game["away"]):
                team_row = _team_game_record(prior_game, team)
                team_row["game_id"] = prior_game["game_id"]
                history.append(team_row)
        team_history[team] = history
    min_team_games = min(len(team_history[game["home"]]), len(team_history[game["away"]]))
    if min_team_games < 5:
        return {"status": "insufficient_team_style_history",
                "prior_games": len(prior), "team_history_games": {
                    game["home"]: len(team_history[game["home"]]),
                    game["away"]: len(team_history[game["away"]])},
                "candidate_probability": None, "official_probability_changed": False}

    league = _league_prior(prior)
    rates = {
        team: _team_rates(team_history[team], league, config["window"])
        for team in (game["home"], game["away"])
    }
    forecast_row = {
        "base_home_goals": rates[game["home"]]["base_goals"],
        "base_away_goals": rates[game["away"]]["base_goals"],
        "home_volume_ratio": rates[game["home"]]["volume_ratio"],
        "away_volume_ratio": rates[game["away"]]["volume_ratio"],
        "home_close_delta": rates[game["home"]]["close_delta"],
        "away_close_delta": rates[game["away"]]["close_delta"],
    }
    baseline_rates = _forecast(forecast_row, "baseline")
    style_rates = _forecast(forecast_row, "style", config["alpha"])
    p_baseline = home_win_probability(*baseline_rates)
    p_candidate = home_win_probability(*style_rates)
    return {
        "status": "experimental_candidate",
        "model": "nhl_opponent_style_walkforward",
        "home_probability": round(p_candidate, 6),
        "away_probability": round(1 - p_candidate, 6),
        "baseline_home_probability": round(p_baseline, 6),
        "delta_home_percentage_points": round((p_candidate - p_baseline) * 100, 3),
        "expected_goals": {
            game["home"]: round(style_rates[0], 4),
            game["away"]: round(style_rates[1], 4),
        },
        "baseline_expected_goals": {
            game["home"]: round(baseline_rates[0], 4),
            game["away"]: round(baseline_rates[1], 4),
        },
        "prior_game_ids": {
            game["home"]: [row["game_id"] for row in team_history[game["home"]][-config["window"]:]],
            game["away"]: [row["game_id"] for row in team_history[game["away"]][-config["window"]:]],
        },
        "team_history_games": {
            game["home"]: rates[game["home"]]["history_games"],
            game["away"]: rates[game["away"]]["history_games"],
        },
        "prior_games_in_source": len(prior),
        "validation_input_rows_sha256": config["validation_input_rows_sha256"],
        "tune_through_exclusive": config["tune_through_exclusive"],
        "feature_window_games": config["window"],
        "close_location_coefficient": config["alpha"],
        "holdout": {
            "games": config["holdout_games"],
            "from": config["holdout_from"],
            "delta": config["holdout_delta"],
            "improved_moneyline_brier": config["improved_moneyline_brier"],
            "improved_team_goal_poisson_nll": config["improved_team_goal_poisson_nll"],
        },
        "captured_before_puck_drop": True,
        "same_schedule_day_results_excluded": True,
        "official_probability_changed": False,
        "production_approved": False,
        "odds_used": False,
    }


def connect(joint, source, validation):
    if joint.get("kind") != "nhl_joint_match_daily_runs_v322":
        raise ValueError("Expected NHL joint-match daily run")
    rows, excluded = _history(source)
    day = joint.get("date")
    games = joint.get("games", [])
    if not isinstance(day, str) or not isinstance(games, list):
        raise ValueError("Invalid NHL joint-match slate")
    connected, candidates = 0, 0
    for game in games:
        if not game.get("game_id") or not game.get("home") or not game.get("away") or not game.get("start_utc"):
            raise ValueError("Invalid joint-match fixture")
        result = _score_game(game, day, source, validation, rows, excluded)
        game["opponent_style_matchup"] = result
        connected += 1
        candidates += result.get("status") == "experimental_candidate"
    joint["opponent_style_module"] = {
        "connected": True,
        "data_status": "captured" if source.get("kind") == "nhl_gamecenter_opponent_style_source_audit_v1" else "source_report_unavailable",
        "games_connected": connected,
        "experimental_candidates": candidates,
        "source_games_eligible": len(rows),
        "source_games_excluded": excluded,
        "validation_report_available": validation.get("kind") == "nhl_opponent_style_chronological_evaluation_v1",
        "source_created_at_utc": source.get("created_at_utc"),
        "source_date_window": source.get("date_window"),
        "validation_input_rows_sha256": validation.get("input_rows_sha256"),
        "scope": "team-level shot-volume and near-goal-location profile; not player-defender assignments or NHL EDGE xG",
        "official_probabilities_changed": False,
        "production_approved": False,
        "odds_used": False,
        "note": "El candidato de estilo se calcula por separado para evaluación; no reemplaza ni modifica la probabilidad base publicada.",
    }
    return joint


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-audit", required=True)
    parser.add_argument("--validation", required=False)
    parser.add_argument("--joint-runs", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    result = connect(_read(args.joint_runs), _read(args.source_audit), _read(args.validation))
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"games_connected": result["opponent_style_module"]["games_connected"],
                      "experimental_candidates": result["opponent_style_module"]["experimental_candidates"],
                      "official_probabilities_changed": False}, indent=2))


if __name__ == "__main__":
    main()
