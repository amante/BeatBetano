"""Build prior-season NHL EDGE features for the audited goalie history.

Only a completed season strictly before the fixture is queried. Current-season
EDGE aggregates are never backdated into historical rows.
"""
import argparse
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.error import HTTPError, URLError

from nhl.pulso_goalie_edge_280 import ENDPOINTS, _profile_metrics, _walk, fetch_json

HISTORICAL_ENDPOINTS = {key: ENDPOINTS[key] for key in ("goalie_detail", "five_on_five", "shot_location")}
EDGE_TRACKING_START = 2021


def prior_season(game_date):
    year, month, _ = map(int, game_date.split("-"))
    season_start = year if month >= 7 else year - 1
    start = season_start - 1
    return f"{start}{start + 1}"


def build(features, fetcher=fetch_json):
    if features.get("kind") != "nhl_historical_goalie_features_267" or features.get("official_predictions") != 0:
        raise ValueError("Expected audited, nonofficial historical features #267")
    rows = features.get("eligible_rows")
    if not isinstance(rows, list) or len(rows) != features.get("eligible_count"):
        raise ValueError("Historical feature rows are incomplete")
    lookup = {}
    blocked = []
    for row in rows:
        gid = str(row.get("game_id", ""))
        season = prior_season(row.get("date", ""))
        if not gid or gid in lookup:
            raise ValueError("Duplicate or missing historical fixture")
        if not row.get("feature_as_of_date", "") < row.get("date", ""):
            raise ValueError("Historical baseline features are not pregame")
        ids = (row.get("home_goalie_id"), row.get("away_goalie_id"))
        if any(type(pid) is not int or pid <= 0 for pid in ids):
            raise ValueError("Historical explicit goalie ID missing")
        lookup[gid] = (row, season)
        if int(season[:4]) < EDGE_TRACKING_START:
            blocked.append({"game_id": gid, "reason": "before_nhl_edge_tracking_history"})

    requests = sorted({(pid, season) for row, season in lookup.values()
        if int(season[:4]) >= EDGE_TRACKING_START
        for pid in (row["home_goalie_id"], row["away_goalie_id"])})
    lock = threading.Lock()
    last_start = [0.0]

    def throttled(pid, endpoint, season):
        with lock:
            delay = 0.35 - (time.monotonic() - last_start[0])
            if delay > 0:
                time.sleep(delay)
            last_start[0] = time.monotonic()
        return fetcher(pid, endpoint, season)

    def get_one(pid, season, label, endpoint):
        try:
            payload, metadata = throttled(pid, endpoint, season)
            return (pid, season, label), {"status": "observed" if payload else "empty",
                "metadata": metadata, "numeric_fields": _walk(payload)}
        except HTTPError as exc:
            return (pid, season, label), {"status": "blocked", "reason": "http_" + str(exc.code)}
        except (URLError, OSError, TimeoutError, ValueError, TypeError) as exc:
            return (pid, season, label), {"status": "blocked", "reason": type(exc).__name__}

    endpoints = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(get_one, pid, season, label, endpoint)
            for pid, season in requests for label, endpoint in HISTORICAL_ENDPOINTS.items()]
        for future in as_completed(jobs):
            key, result = future.result()
            endpoints[key] = result

    profiles = {}
    for pid, season in requests:
        grouped = {label: endpoints.get((pid, season, label), {"status": "blocked", "reason": "missing_endpoint"})
                   for label in HISTORICAL_ENDPOINTS}
        metrics, flat = _profile_metrics(grouped)
        profiles[(pid, season)] = {"player_id": pid, "season": season,
            "status": "observed" if any(x["status"] == "observed" for x in grouped.values()) else "unavailable",
            "metrics": metrics, "source_numeric_fields": flat, "endpoints": grouped}

    eligible = []
    missing_field_counts = {}
    for gid, (row, season) in lookup.items():
        if int(season[:4]) < EDGE_TRACKING_START:
            continue
        home = profiles[(row["home_goalie_id"], season)]
        away = profiles[(row["away_goalie_id"], season)]
        hm, am = home["metrics"], away["metrics"]
        fields = {
            "edge_home_save_pct_5v5": hm.get("save_pct_5v5"),
            "edge_away_save_pct_5v5": am.get("save_pct_5v5"),
            "edge_home_save_pct_high_danger": hm.get("save_pct_high_danger"),
            "edge_away_save_pct_high_danger": am.get("save_pct_high_danger"),
            "edge_home_goals_against_average": hm.get("goals_against_average"),
            "edge_away_goals_against_average": am.get("goals_against_average"),
        }
        missing = [name for name, value in fields.items() if type(value) not in (int, float)]
        if missing:
            for field in missing:
                missing_field_counts[field] = missing_field_counts.get(field, 0) + 1
            blocked.append({"game_id": gid, "reason": "prior_season_edge_metrics_missing", "fields": missing})
            continue
        output = dict(row)
        output.update(fields)
        output.update({
            "edge_metric_season": season,
            "edge_source_effective_end": f"{season[4:]}-06-30",
            "edge_home_goalie_id": row["home_goalie_id"],
            "edge_away_goalie_id": row["away_goalie_id"],
        })
        eligible.append(output)

    blocked_reason_counts = {}
    for item in blocked:
        reason = item.get("reason", "unknown")
        blocked_reason_counts[reason] = blocked_reason_counts.get(reason, 0) + 1
    profile_metric_coverage = {
        metric: sum(type(profile["metrics"].get(metric)) in (int, float) for profile in profiles.values())
        for metric in ("save_pct_5v5", "save_pct_high_danger", "goals_against_average")
    }
    return {"kind": "nhl_historical_prior_season_edge_features_281", "source_game_count": features.get("source_game_count"),
        "input_feature_count": len(rows), "eligible_rows": eligible, "eligible_count": len(eligible),
        "blocked_fixtures": blocked, "blocked_count": len(blocked), "blocked_reason_counts": blocked_reason_counts,
        "missing_edge_field_counts": missing_field_counts, "profile_metric_coverage": profile_metric_coverage,
        "candidate_goalie_season_profiles": len(profiles), "profiles": list(profiles.values()),
        "odds_used": False, "official_predictions": 0, "calibrated": False,
        "feature_policy": "Only the completed NHL EDGE season before each fixture; current-season aggregates are excluded from historical training.",
        "limitations": ["Historical EDGE coverage is evaluated from season-specific endpoint data. Rows are blocked only when the previous season predates the available source history or required metrics are absent.",
            "A historical season aggregate is not a per-game snapshot; it is admissible only as a previous-season feature.",
            "The output is for research and does not change any published probability."]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--features", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    result = build(json.loads(Path(args.features).read_text()))
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, indent=2))
    print(json.dumps({"eligible": result["eligible_count"], "blocked": result["blocked_count"],
        "blocked_reason_counts": result["blocked_reason_counts"],
        "missing_edge_field_counts": result["missing_edge_field_counts"],
        "profile_metric_coverage": result["profile_metric_coverage"],
        "goalie_season_profiles": result["candidate_goalie_season_profiles"], "official_predictions": 0}))


if __name__ == "__main__":
    main()
