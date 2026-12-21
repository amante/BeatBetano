"""Capture official NHL EDGE goalie metrics for each prospective goalie candidate.

This is an immutable, pregame source snapshot. EDGE data is evidence only here;
it does not create or change game probabilities until a separate model has
chronological, out-of-sample validation.
"""
import argparse
import hashlib
import json
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from nhl.pulso_goalie_history_251 import season_for
from nhl.pulso_pregame_v7 import parse_utc

ROOT = "https://api-web.nhle.com/v1/edge"
ENDPOINTS = {
    "goalie_detail": "goalie-detail",
    "five_on_five": "goalie-5v5-detail",
    "shot_location": "goalie-shot-location-detail",
    "save_percentage": "goalie-save-percentage-detail",
    "recent_comparison": "goalie-comparison",
}
PRIOR_SEASON_ENDPOINTS = {
    "goalie_detail": ENDPOINTS["goalie_detail"],
    "five_on_five": ENDPOINTS["five_on_five"],
    "shot_location": ENDPOINTS["shot_location"],
}
MAX_BYTES = 2_000_000


def fetch_json(player_id, endpoint, season, timeout=20):
    url = f"{ROOT}/{endpoint}/{player_id}/{season}/2"
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "BeatBetano/1.0 NHL EDGE research"})
    with urlopen(request, timeout=timeout) as response:
        body = response.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise ValueError("oversized_response")
        payload = json.loads(body)
        if not isinstance(payload, (dict, list)):
            raise ValueError("unexpected_json_shape")
        return payload, {
            "http_status": response.status,
            "url": url,
            "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
            "sha256": hashlib.sha256(body).hexdigest(),
            "top_level_fields": sorted(payload.keys())[:80] if isinstance(payload, dict) else [],
            "record_count": len(payload) if isinstance(payload, list) else None,
        }


def _category_label(item):
    """Return NHL EDGE's categorical shot-zone label when traversing arrays."""
    if not isinstance(item, dict):
        return None
    for key in ("area", "zone", "danger", "dangerLevel", "shotLocation", "location", "locationCode", "name", "category"):
        value = item.get(key)
        if isinstance(value, dict):
            value = value.get("default") or value.get("label") or value.get("name")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _walk(value, path=""):
    """Return numeric leaves and preserve categorical labels such as highDanger."""
    found = {}
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith(("{", "[")):
            try:
                return _walk(json.loads(stripped), path)
            except json.JSONDecodeError:
                return found
        return found
    if isinstance(value, dict):
        numeric_value = value.get("value")
        if type(numeric_value) in (int, float) and path:
            found[path] = numeric_value
        for key, child in value.items():
            if key in ("percentile", "leagueAvg", "leagueAverage", "rank"):
                if type(child) in (int, float):
                    found[path + "." + key if path else key] = child
                continue
            child_path = path + "." + str(key) if path else str(key)
            if type(child) in (int, float):
                found[child_path] = child
            elif isinstance(child, (dict, list, str)):
                found.update(_walk(child, child_path))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            if isinstance(child, (dict, list, str)):
                label = _category_label(child)
                segment = f"[{_key(label)}]" if label else f"[{index}]"
                found.update(_walk(child, path + segment))
    return found


def _key(value):
    return re.sub(r"[^a-z0-9]", "", value.lower())


# The season aggregates and the last-ten-game array coexist in this
# endpoint. Never infer an aggregate from a substring match or array order.
SEASON_5V5_PATH = "savePctg5v5Details.savePctg"
SEASON_5V5_CLOSE_PATH = "savePctg5v5Details.savePctgClose"
SEASON_5V5_SHOTS_PATH = "savePctg5v5Details.shots"


def _exact_number(fields, path):
    values = [fields[key] for key in (path, path + ".value") if key in fields]
    if not values or any(type(v) not in (int, float) or not math.isfinite(v) for v in values):
        return None
    return values[0] if all(v == values[0] for v in values) else None


def season_5v5_metrics(fields):
    """Read only season detail fields from the attested five_on_five endpoint."""
    def fraction(path):
        value = _exact_number(fields, path)
        return float(value) if value is not None and 0 <= value <= 1 else None

    shots = _exact_number(fields, SEASON_5V5_SHOTS_PATH)
    return {
        "save_pct_5v5": fraction(SEASON_5V5_PATH),
        "save_pct_5v5_close": fraction(SEASON_5V5_CLOSE_PATH),
        "shots_5v5": int(shots) if shots is not None and shots > 0 and shots == int(shots) else None,
    }


def _canonical_metrics(flat, *, season_fields=None):
    rows = [(_key(name), value) for name, value in flat.items()]

    def first(predicate):
        for name, value in rows:
            if predicate(name) and type(value) in (int, float):
                return value
        return None

    def rate(value):
        if value is None:
            return None
        value = float(value)
        if 1 < value <= 100:
            value /= 100
        return round(value, 6) if 0 <= value <= 1 else None

    def is_rate(key):
        return "pct" in key or "pctg" in key or "percentage" in key

    # Direct callers supply unprefixed numeric leaves from one payload.
    # Profile callers pass only the five_on_five endpoint explicitly.
    if season_fields is None:
        prefix = "five_on_five."
        season_fields = ({k[len(prefix):]: v for k, v in flat.items() if k.startswith(prefix)}
                         if any(k.startswith(prefix) for k in flat) else flat)
    return {
        **season_5v5_metrics(season_fields),
        "save_pct_high_danger": rate(first(lambda k: ("highdanger" in k or "shotlocationsummaryhigh" in k or "shotlocationtotalshigh" in k) and "save" in k and is_rate(k))),
        "save_pct_mid_range": rate(first(lambda k: ("midrange" in k or "midrang" in k) and "save" in k and is_rate(k))),
        "save_pct_long_range": rate(first(lambda k: "longrange" in k and "save" in k and is_rate(k))),
        "games_above_900": first(lambda k: "gamesabove900" in k),
        # NHL EDGE uses the API field goalsAgainstAvg (not only goalsAgainstAverage/GAA).
        "goals_against_average": first(lambda k: k.endswith("gaa") or any(alias in k for alias in (
            "goalsagainstaverage", "goalsagainstavg", "playergoalsagainstavg"))),
        "goal_differential_per_60": first(lambda k: "goaldifferentialper60" in k),
        "goal_support_average": first(lambda k: "goalsupportavg" in k or "goalsupportaverage" in k),
    }


def _profile_metrics(endpoints):
    flat = {}
    for label, result in endpoints.items():
        for field, value in result.get("numeric_fields", {}).items():
            flat[label + "." + field] = value
    season_fields = (endpoints.get("five_on_five") or {}).get("numeric_fields") or {}
    return _canonical_metrics(flat, season_fields=season_fields), flat


def capture(report, scenarios, fetcher=fetch_json):
    if report.get("data_kind") != "source_readiness_only" or scenarios.get("kind") != "nhl_goalie_conditional_scenarios_258":
        raise ValueError("Expected prospective NHL report and goalie scenarios #258")
    as_of = parse_utc(report["generated_at_utc"])
    if parse_utc(scenarios["as_of_utc"]) != as_of:
        raise ValueError("Report and goalie scenarios have different capture times")
    fixtures = {str(game["game_id"]): game for game in report["games"]}
    if len(fixtures) != len(report["games"]):
        raise ValueError("Duplicate fixture identity")
    candidates = {}
    for game in scenarios["games"]:
        fixture = fixtures.get(str(game["game_id"]))
        if not fixture or (fixture["home"], fixture["away"]) != (game["home"], game["away"]):
            raise ValueError("Scenario fixture mismatch")
        if parse_utc(fixture["start_utc"]) <= as_of:
            raise ValueError("EDGE capture requires a future fixture")
        for team in (game["home"], game["away"]):
            for candidate in game["goalie_candidates"][team]:
                player_id = candidate.get("player_id")
                if type(player_id) is not int or player_id <= 0:
                    raise ValueError("Invalid NHL goalie ID")
                item = candidates.setdefault(player_id, {"player_id": player_id, "name": candidate.get("name"),
                    "sources": [], "provider_statuses": [], "fixtures": []})
                item["sources"].append(candidate.get("source"))
                item["provider_statuses"].append(candidate.get("status"))
                item["fixtures"].append({"game_id": str(game["game_id"]), "team": team,
                    "start_utc": fixture["start_utc"]})

    season = season_for(as_of.date().isoformat())
    season_start = int(season[:4])
    prior_season = f"{season_start - 1}{season_start}"
    requested = ([(pid, season, label, endpoint) for pid in sorted(candidates)
                  for label, endpoint in ENDPOINTS.items()] +
                 [(pid, prior_season, label, endpoint) for pid in sorted(candidates)
                  for label, endpoint in PRIOR_SEASON_ENDPOINTS.items()])
    records = {}

    request_lock = threading.Lock()
    last_request = [0.0]

    def throttled_fetch(player_id, endpoint, season_value):
        with request_lock:
            wait = 0.35 - (time.monotonic() - last_request[0])
            if wait > 0:
                time.sleep(wait)
            last_request[0] = time.monotonic()
        return fetcher(player_id, endpoint, season_value)

    def request_one(player_id, season_value, label, endpoint):
        try:
            payload, meta = throttled_fetch(player_id, endpoint, season_value)
            return player_id, season_value, label, {"status": "observed" if payload else "empty", "metadata": meta,
                                      "numeric_fields": _walk(payload), "season": season_value}
        except HTTPError as error:
            return player_id, season_value, label, {"status": "blocked", "reason": "http_" + str(error.code)}
        except (URLError, TimeoutError, OSError, ValueError, TypeError, json.JSONDecodeError) as error:
            return player_id, season_value, label, {"status": "blocked", "reason": type(error).__name__}

    # Keep the public endpoint load modest; do not retry repeated 429 responses.
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(request_one, *item) for item in requested]
        for future in as_completed(futures):
            player_id, season_value, label, result = future.result()
            records.setdefault((player_id, season_value), {})[label] = result

    profiles = []
    for player_id, candidate in candidates.items():
        endpoints = {"current_season": records.get((player_id, season), {}),
                     "prior_season": records.get((player_id, prior_season), {})}
        current_metrics, current_flat = _profile_metrics(endpoints["current_season"])
        prior_metrics, prior_flat = _profile_metrics(endpoints["prior_season"])
        profile = {**candidate,
            "season": season,
            "prior_completed_season": prior_season,
            "status": "observed" if any(x.get("status") == "observed" for group in endpoints.values() for x in group.values()) else "unavailable",
            "metrics": current_metrics,
            "prior_season_metrics": prior_metrics,
            "source_numeric_fields": current_flat,
            "prior_season_numeric_fields": prior_flat,
            "endpoints": endpoints}
        profiles.append(profile)

    games = []
    for game in scenarios["games"]:
        fixture = fixtures[str(game["game_id"])]
        teams = {}
        for team in (game["home"], game["away"]):
            entries = []
            for candidate in game["goalie_candidates"][team]:
                profile = next(x for x in profiles if x["player_id"] == candidate["player_id"])
                retrieved = [parse_utc(x["metadata"]["retrieved_at_utc"])
                    for group in profile["endpoints"].values() for x in group.values() if x.get("metadata")]
                timely = bool(retrieved) and all(as_of <= stamp < parse_utc(fixture["start_utc"])
                    for stamp in retrieved)
                entries.append({"player_id": candidate["player_id"], "name": candidate["name"],
                    "provider_status": candidate["status"], "starter_confirmed": False,
                    "source_metrics": profile["metrics"] if timely else None,
                    "prior_season_metrics": profile["prior_season_metrics"] if timely else None,
                    "prior_completed_season": profile["prior_completed_season"],
                    "profile_status": profile["status"] if timely else "blocked_outside_pregame_window"})
            teams[team] = entries
        games.append({"game_id": str(game["game_id"]), "home": game["home"], "away": game["away"], "teams": teams})

    return {"kind": "nhl_edge_goalie_observations_280", "as_of_utc": report["generated_at_utc"],
        "captured_at_utc": datetime.now(timezone.utc).isoformat(), "season": season,
        "source_url": "https://www.nhl.com/nhl-edge/goalies", "api_root": ROOT,
        "candidate_goalies": len(profiles), "fixtures": len(games), "games": games,
        "profiles": profiles, "official_predictions": 0, "probability_impact": "none",
        "odds_used": False, "calibrated": False,
        "limitations": ["Season and recent-rate features are not point-in-time model inputs until historically reconstructed and validated.",
            "EDGE tracking metrics are evidence only in this capture; this artifact does not alter PULSO probabilities.",
            "Goalie identity and starter certainty continue to come from the existing pregame source reconciliation."]}


def main():
    parser = argparse.ArgumentParser()
    for name in ("report", "scenarios", "out"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args()
    report = json.loads(Path(args.report).read_text())
    scenarios = json.loads(Path(args.scenarios).read_text())
    result = capture(report, scenarios)
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, indent=2))
    print(json.dumps({"candidate_goalies": result["candidate_goalies"], "fixtures": result["fixtures"],
        "observed_profiles": sum(x["status"] == "observed" for x in result["profiles"]),
        "official_predictions": result["official_predictions"], "probability_impact": result["probability_impact"]}))


if __name__ == "__main__":
    main()

