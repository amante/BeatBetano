"""Audit historical NHL starting goalies from official first-period shift charts.

This is a postgame reconstruction for historical training evidence. It does
not claim a pregame confirmation and never guesses from boxscore TOI or order.
"""
import argparse
import csv
import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

SHIFT_URL = "https://api.nhle.com/stats/rest/en/shiftcharts"
ZERO_CLOCKS = {"00:00", "0:00", "00:00:00", "0:00:00"}


def fetch_shifts(game_id, timeout=20):
    query = urlencode({"cayenneExp": f"gameId={game_id}"})
    url = f"{SHIFT_URL}?{query}"
    request = Request(url, headers={"Accept": "application/json",
                                    "User-Agent": "PULSO-NHL-historical-audit/1.0"})
    with urlopen(request, timeout=timeout) as response:
        raw = response.read(5_000_001)
    if len(raw) > 5_000_000:
        raise ValueError("Oversized shift-chart response")
    payload = json.loads(raw)
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("Shift chart has no data list")
    return rows, hashlib.sha256(raw).hexdigest(), url


def _goalie_ids(record, side):
    teams = record.get("teams") or {}
    data = teams.get(side) or {}
    rows = data.get("goalies")
    if not isinstance(rows, list):
        raise ValueError(f"Missing {side} boxscore goalie list")
    ids = {row.get("player_id") for row in rows
           if type(row.get("player_id")) is int and row["player_id"] > 0}
    if not ids:
        raise ValueError(f"No {side} goalie IDs in boxscore")
    return ids


def _first_period_zero(row):
    period = row.get("period")
    if str(period) != "1":
        return False
    start = row.get("startTime")
    if isinstance(start, (int, float)):
        return start == 0
    return str(start).strip() in ZERO_CLOCKS


def reconcile_game(label, record, shifts, source_url, source_sha256):
    gid = str(label["game_id"])
    if str(record.get("game_id")) != gid:
        raise ValueError("Game ID mismatch")
    if any(record.get(key) != label[key] for key in ("date", "home", "away")):
        raise ValueError("Fixture identity mismatch")
    if not isinstance(shifts, list):
        raise ValueError("Invalid shift chart")
    goalies = {side: _goalie_ids(record, side) for side in ("home", "away")}
    result = {}
    for side in ("home", "away"):
        candidates = set()
        for shift in shifts:
            if not isinstance(shift, dict) or not _first_period_zero(shift):
                continue
            pid = shift.get("playerId")
            if type(pid) is int and pid in goalies[side]:
                candidates.add(pid)
        if len(candidates) != 1:
            result[side] = {"status": "blocked_no_unique_opening_goalie",
                            "candidate_goalie_ids": sorted(candidates)}
        else:
            result[side] = {"status": "reconstructed_from_official_shift_chart",
                            "starter_id": next(iter(candidates)),
                            "evidence": "official shift chart: period 1, shift start 00:00; player ID also appears in NHL boxscore goalie list"}
    eligible = all(result[side]["status"] == "reconstructed_from_official_shift_chart"
                   for side in ("home", "away"))
    return {"game_id": gid, "date": label["date"], "home": label["home"],
            "away": label["away"], "status": "eligible" if eligible else "blocked",
            "starter_evidence_class": "postgame_reconstructed_not_pregame_confirmation",
            "teams": result,
            "shift_chart_source": {"url": source_url, "sha256": source_sha256},
            "odds_used": False, "probabilities_changed": False}


def sample_indices(total, count):
    if total < 1 or count < 1:
        return []
    count = min(total, count)
    if count == 1:
        return [0]
    return sorted({round(i * (total - 1) / (count - 1)) for i in range(count)})


def audit(labels_path, archive_dir, sample_size=50, fetcher=fetch_shifts):
    with Path(labels_path).open(newline="") as handle:
        labels = list(csv.DictReader(handle))
    if not labels:
        raise ValueError("No historical labels")
    indices = sample_indices(len(labels), sample_size)
    rows = []
    for index in indices:
        label = labels[index]
        gid = str(label["game_id"])
        record_path = Path(archive_dir) / f"{gid}.json"
        try:
            record = json.loads(record_path.read_text())
            shifts, digest, url = fetcher(gid)
            rows.append(reconcile_game(label, record, shifts, url, digest))
        except (OSError, ValueError, TypeError, KeyError) as error:
            rows.append({"game_id": gid, "date": label.get("date"),
                         "home": label.get("home"), "away": label.get("away"),
                         "status": "blocked_" + type(error).__name__,
                         "reason": str(error)[:180],
                         "starter_evidence_class": "postgame_reconstructed_not_pregame_confirmation",
                         "odds_used": False, "probabilities_changed": False})
    eligible = sum(row["status"] == "eligible" for row in rows)
    blocked = len(rows) - eligible
    return {"kind": "nhl_historical_starter_shiftchart_audit_631",
            "source_game_count": len(labels), "sample_size": len(rows),
            "eligible_games": eligible, "blocked_games": blocked,
            "coverage_pct": round(100 * eligible / len(rows), 2) if rows else None,
            "decision": "eligible_for_full_historical_reconciliation" if eligible else "inspect_source_coverage_before_backfill",
            "starter_evidence_class": "postgame_reconstructed_not_pregame_confirmation",
            "games": rows, "odds_used": False, "probabilities_changed": False}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--labels", required=True)
    parser.add_argument("--archive-dir", required=True)
    parser.add_argument("--sample-size", type=int, default=50)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    if not 1 <= args.sample_size <= 100:
        raise ValueError("Sample size must be 1..100")
    result = audit(args.labels, args.archive_dir, args.sample_size)
    destination = Path(args.out)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(result, indent=2))
    print(json.dumps({key: result[key] for key in
                      ("sample_size", "eligible_games", "blocked_games",
                       "coverage_pct", "decision")}))
if __name__ == "__main__":
    main()
