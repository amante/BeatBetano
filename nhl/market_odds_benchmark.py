"""Compare a captured two-way market with an NHL forecast, never as model input."""
import argparse
import json
import math
from datetime import datetime, timezone
from pathlib import Path

KIND = "nhl_market_probability_benchmark_v1"


def _decimal(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 1:
        raise ValueError("Invalid decimal odds: " + label)
    return float(value)


def build(odds, forecast, captured_at=None):
    if odds.get("kind") != "nhl_user_supplied_market_odds_v1":
        raise ValueError("Expected user supplied NHL market odds")
    if odds.get("used_in_model") is not False:
        raise ValueError("Market file must explicitly remain outside the model")
    if forecast.get("official") is not False or forecast.get("odds_used") is not False:
        raise ValueError("Expected a non-official forecast artifact")
    forecast_games = {}
    for row in forecast.get("games", []):
        key = (row.get("home"), row.get("away"))
        if not all(key) or key in forecast_games:
            raise ValueError("Invalid or duplicate forecast fixture")
        forecast_games[key] = row
    results = []
    unmatched = []
    seen = set()
    for row in odds.get("games", []):
        key = (row.get("home"), row.get("away"))
        if not all(key) or key in seen:
            raise ValueError("Invalid or duplicate market fixture")
        seen.add(key)
        home_odds = _decimal(row.get("home_decimal"), "home")
        away_odds = _decimal(row.get("away_decimal"), "away")
        implied_home, implied_away = 1 / home_odds, 1 / away_odds
        overround = implied_home + implied_away - 1
        fair_home = implied_home / (implied_home + implied_away)
        fair_away = 1 - fair_home
        game = forecast_games.get(key)
        if game is None:
            unmatched.append({"home": key[0], "away": key[1], "reason": "forecast_fixture_missing"})
            continue
        model_home = (game.get("ml") or {}).get("home")
        if isinstance(model_home, bool) or not isinstance(model_home, (int, float)) or not math.isfinite(model_home) or not 0 <= model_home <= 1:
            model_home = None
        results.append({
            "game_id": str(game.get("game_id")),
            "home": key[0], "away": key[1],
            "market_decimal": {"home": home_odds, "away": away_odds},
            "raw_implied_probability": {"home": implied_home, "away": implied_away},
            "no_vig_probability": {"home": fair_home, "away": fair_away},
            "overround": overround,
            "model_probability_home": model_home,
            "model_minus_market_home_pp": (100 * (model_home - fair_home) if model_home is not None else None),
        })
    return {
        "kind": KIND,
        "date": odds.get("date"),
        "captured_at_utc": captured_at or datetime.now(timezone.utc).isoformat(),
        "market_source": odds.get("source"),
        "market_source_detail": odds.get("source_detail"),
        "market_used_as_model_input": False,
        "forecast_run_id": forecast.get("run_id"),
        "games": results, "unmatched_market_fixtures": unmatched,
        "official": False,
        "limitations": [
            "No-vig probability is a proportional two-way normalization, not a guaranteed fair price.",
            "Only comparable two-way moneyline prices are supported; puck line and totals are not inferred.",
            "This is a diagnostic comparison, not model validation without official results.",
        ],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--odds", required=True)
    parser.add_argument("--forecast", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    odds = json.loads(Path(args.odds).read_text())
    forecast = json.loads(Path(args.forecast).read_text())
    result = build(odds, forecast)
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, indent=2))
    print(json.dumps({"games": len(result["games"]), "unmatched": len(result["unmatched_market_fixtures"]), "market_used_as_model_input": False}))


if __name__ == "__main__":
    main()
