"""PULSO #260: capture point-in-time NHL game logs for EVERY #258 goalie candidate.

External roster candidates are not automatically starters. Sources remain
descriptive; this module neither fits probabilities nor substitutes GSAx.
"""
import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from nhl.pulso_goalie_history_251 import fetch, metrics, season_for
from nhl.pulso_pregame_v7 import parse_utc
from nhl.goalie_strength_state_657 import MAX_GAMES, prior_records, fetch_batch, profiles, fetch as fetch_strength
from nhl.goalie_strength_reliability_658 import walk_forward

def collect(scenarios, report, fetcher=fetch, strength_fetcher=None):
    if scenarios.get("kind") != "nhl_goalie_conditional_scenarios_258":
        raise ValueError("Wrong scenario evidence")
    if report.get("data_kind") != "source_readiness_only":
        raise ValueError("Wrong report evidence")
    asof = parse_utc(report["generated_at_utc"])
    if parse_utc(scenarios["as_of_utc"]) != asof:
        raise ValueError("Capture timestamp mismatch")
    fixture_index = {str(f["game_id"]): f for f in report["games"]}
    if len(fixture_index) != len(report["games"]):
        raise ValueError("Duplicate fixture")
    requests = {}
    for game in scenarios["games"]:
        gid = str(game["game_id"])
        fixture = fixture_index.get(gid)
        if fixture is None or (fixture["home"], fixture["away"]) != (game["home"], game["away"]):
            raise ValueError("Fixture mismatch")
        start = parse_utc(fixture["start_utc"])
        if start <= asof:
            raise ValueError("Not a pregame fixture")
        for team in (game["home"], game["away"]):
            for candidate in game["goalie_candidates"][team]:
                pid = candidate["player_id"]
                if type(pid) is not int or pid <= 0:
                    raise ValueError("Invalid candidate goalie ID")
                requests.setdefault(pid, set()).add(gid)
    season = season_for(asof.date().isoformat())
    fetched = {}
    def retrieve(pid):
        try:
            return pid, fetcher(pid, season), None
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return pid, None, type(exc).__name__
    with ThreadPoolExecutor(max_workers=5) as pool:
        for task in as_completed([pool.submit(retrieve, pid) for pid in sorted(requests)]):
            pid, response, error = task.result()
            fetched[pid] = (response, error)
    records = {}
    if strength_fetcher is not None:
        for pid, (response, error) in fetched.items():
            if error or response is None:
                continue
            try:
                records[pid] = prior_records(response[0], asof.date().isoformat(), limit=None)
            except (ValueError, KeyError, TypeError, AttributeError, IndexError):
                records[pid] = []
    recent = {pid: rows[-MAX_GAMES:] for pid, rows in records.items()}
    batch = fetch_batch(recent, asof.date().isoformat(), strength_fetcher) if records else {}
    older = {pid: [row for row in rows if row["game_id"] not in batch] for pid, rows in records.items()}
    if any(older.values()):
        batch.update(fetch_batch(older, asof.date().isoformat(), strength_fetcher,
                                 deadline_monotonic=time.monotonic()+120))
    replay_rows = []
    games = []
    observed = 0
    for game in scenarios["games"]:
        gid = str(game["game_id"])
        fixture = fixture_index[gid]
        start = parse_utc(fixture["start_utc"])
        teams = {}
        for team in (game["home"], game["away"]):
            candidates = []
            for candidate in game["goalie_candidates"][team]:
                pid = candidate["player_id"]
                response, error = fetched[pid]
                entry = {"player_id": pid, "name": candidate["name"],
                         "candidate_source": candidate["source"],
                         "candidate_status": candidate["status"],
                         "independently_confirmed_starter": False,
                         "official_ml_impact": None}
                if error:
                    entry.update(status="blocked", reason="fetch_" + error)
                else:
                    payload, meta = response
                    try:
                        retrieved = parse_utc(meta["retrieved_at"])
                        if not (asof <= retrieved < start):
                            entry.update(status="blocked", reason="outside_fixture_pregame_window")
                        else:
                            summary = metrics(payload, asof.date().isoformat())
                            entry.update(status="observed" if summary["season_to_date"]["games"] else "no_prior_games",
                                         metrics=summary, source=meta)
                            observed += entry["status"] == "observed"
                    except (KeyError, TypeError, ValueError) as exc:
                        entry.update(status="blocked", reason="malformed_history_" + type(exc).__name__)
                candidates.append(entry)
            if strength_fetcher is not None:
                observed_ids = [c["player_id"] for c in candidates if c["status"] == "observed"]
                try:
                    by_id = profiles(team, observed_ids, recent, batch, asof, start)
                except (ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
                    by_id = {pid: {"status": "unavailable", "reason": "malformed_strength_" + type(exc).__name__} for pid in observed_ids}
                for candidate in candidates:
                    candidate["strength_state"] = by_id.get(candidate["player_id"], {
                        "status": "unavailable", "reason": "no_reconciled_prior_goalie_history"})
                try:
                    season_profiles = profiles(team, observed_ids, records, batch, asof, start, sample_limit=None)
                    for candidate in candidates:
                        pid = candidate["player_id"]
                        season_profile = season_profiles.get(pid)
                        if not season_profile or season_profile["status"] != "observed":
                            continue
                        candidate["strength_season_658"] = season_profile
                        for game_id in season_profile["game_ids"]:
                            parsed = batch[game_id]["data"]
                            replay_rows.append({"player_id": pid, "game_id": game_id,
                                                "date": parsed["date"], "season": season,
                                                "team": parsed["goalie_teams"][pid], "states": parsed["goalies"][pid]})
                except (ValueError, KeyError, TypeError, AttributeError, IndexError):
                    pass  # only the optional season comparison is unavailable
            teams[team] = candidates
        games.append({"game_id": gid, "home": game["home"], "away": game["away"], "teams": teams})
    if len(games) != len(fixture_index):
        raise ValueError("Incomplete fixture coverage")
    try:
        reliability_diagnostic = walk_forward(replay_rows)
    except (ValueError, KeyError, TypeError, ArithmeticError):
        reliability_diagnostic = {"status": "unavailable", "reason": "invalid_replay_evidence"}
    return {"kind": "nhl_all_goalie_candidates_history_260", "as_of_utc": report["generated_at_utc"],
            "season": season, "games": games, "distinct_candidate_ids": len(requests),
            "candidate_fixture_sides": sum(len(v) for g in games for v in g["teams"].values()),
            "observed_candidates": observed, "official_predictions": 0,
            "odds_used": False, "calibrated": False,
            "strength_reliability_walkforward": reliability_diagnostic,
            "strength_reliability_replay_rows": replay_rows,
            "strength_capture": {"requested_unique_games": len(batch),
                                 "parsed_unique_games": sum("data" in item for item in batch.values()),
                                 "blocked_games": [{"game_id": gid, "reason": item["reason"]} for gid, item in batch.items() if "reason" in item]},
            "note": "Every scenario candidate gets a dated observation or an explicit blocker; not starter confirmation or fitted probabilities."}

def main():
    parser = argparse.ArgumentParser()
    for key in ("scenarios", "report", "out"):
        parser.add_argument("--" + key, required=True)
    args = parser.parse_args()
    result = collect(json.loads(Path(args.scenarios).read_text()),
                     json.loads(Path(args.report).read_text()), strength_fetcher=fetch_strength)
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, indent=2))
    print(json.dumps({k: result[k] for k in ("distinct_candidate_ids", "candidate_fixture_sides",
                                           "observed_candidates", "official_predictions")}))
    print(json.dumps({"strength_capture": {k:v for k,v in result["strength_capture"].items() if k != "blocked_games"},
                      "strength_games_blocked": len(result["strength_capture"]["blocked_games"]),
                      "strength_walkforward_status": result["strength_reliability_walkforward"]["status"],
                      "strength_walkforward_scored_dates": result["strength_reliability_walkforward"].get("scored_dates", 0)}))
if __name__ == "__main__":
    main()

