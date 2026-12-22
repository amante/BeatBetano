"""Backfill pregame tennis results with ESPN player IDs for the Elo history."""
import argparse
import json
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from tennis.scoreboard import parse_scoreboard, event_key, merge_observation, moment
from collections import Counter

BASE = "https://site.api.espn.com/apis/site/v2/sports/tennis"
TOURS = ("ATP", "WTA")
MAX_DAYS = 3 * 366
SPLIT_THRESHOLD = 900


def _request(tour, start, end, diagnostics=None):
    # Include tournaments that began before the requested slice.
    query_start = start - timedelta(days=21)
    query = urlencode({"dates": f"{query_start:%Y%m%d}-{end:%Y%m%d}", "limit": 1000})
    url = f"{BASE}/{tour.lower()}/scoreboard?{query}"
    request = Request(url, headers={"User-Agent": "BeatBetano tennis history research/1.0",
                                    "Accept": "application/json"})
    last_error = None
    issues = []
    for attempt in range(3):
        try:
            with urlopen(request, timeout=25) as response:
                payload = json.load(response)
            events = payload.get("events")
            if not isinstance(events, list):
                raise ValueError(f"Unexpected ESPN scoreboard schema for {tour} {start}..{end}")
            if len(events) >= SPLIT_THRESHOLD and start < end:
                middle = start + timedelta(days=(end - start).days // 2)
                return (_request(tour, start, middle, diagnostics)
                        + _request(tour, middle + timedelta(days=1), end, diagnostics))
            observed = datetime.now(timezone.utc).isoformat()
            parsed, issues = parse_scoreboard(payload, tour, observed)
            if issues:
                print(json.dumps({"tour": tour, "start": str(start), "end": str(end),
                                  "partial_parse": issues[:30], "issue_count": len(issues)}))
            rows = [r for r in parsed if r["normal_completion"]
                    and start <= moment(r["start_utc"]).date() <= end]
            # A nonempty response with unknown structure cannot silently become a valid empty slice.
            if issues and not parsed:
                raise ValueError("Tennis response cannot be parsed")
            if diagnostics is not None:
                diagnostics.append({"tour":tour,"start":str(start),"end":str(end),
                                    "tournaments":len(events),"parsed_matches":len(parsed),
                                    "normal_finals_in_range":len(rows),"parse_issue_count":len(issues),
                                    "parse_issues":issues[:30]})
            return rows
        except Exception as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(1 + attempt)
    if diagnostics is not None:
        diagnostics.append({"tour":tour,"start":str(start),"end":str(end),
                            "error":str(last_error),"parse_issue_count":len(issues),
                            "parse_issues":issues[:30]})
    raise RuntimeError(f"ESPN fetch failed for {tour} {start}..{end}: {last_error}") from last_error


def collect(start, end, diagnostics=None):
    if end < start:
        raise ValueError("end-date must be on or after start-date")
    if (end - start).days > MAX_DAYS:
        raise ValueError(f"Range exceeds the {MAX_DAYS}-day safety limit")
    rows = []
    cursor = start
    while cursor <= end:
        chunk_end = min(end, cursor + timedelta(days=27))
        for tour in TOURS:
            rows.extend(_request(tour, cursor, chunk_end, diagnostics))
        cursor = chunk_end + timedelta(days=1)
    by_id = {}
    for row in rows:
        event_id = str(row.get("id") or "")
        if not event_id:
            continue
        storage_key = event_key(row)
        by_id[storage_key] = merge_observation(by_id.get(storage_key), row)
    return sorted(by_id.values(), key=lambda row: (row["start_utc"], row["league"], row["id"]))


def merge(history_path, additions):
    existing = json.loads(history_path.read_text()) if history_path.exists() else []
    if not isinstance(existing, list):
        raise ValueError("History file must contain a JSON list")
    keyed = {event_key(row): row for row in existing
             if isinstance(row, dict) and row.get("id") is not None}
    added = 0
    for row in additions:
        key = event_key(row)
        added += key not in keyed
        keyed[key] = merge_observation(keyed.get(key), row)
    merged = sorted(keyed.values(), key=lambda row: (
        str(row.get("start_utc") or ""), str(row.get("sport") or ""), str(row.get("id") or "")))
    temp = history_path.with_suffix(history_path.suffix + ".tmp")
    temp.parent.mkdir(parents=True, exist_ok=True)
    temp.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n")
    temp.replace(history_path)
    return added, len(merged)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-date", required=True, type=date.fromisoformat)
    parser.add_argument("--end-date", required=True, type=date.fromisoformat)
    parser.add_argument("--history", default="frontend/data/history.json")
    parser.add_argument("--summary", default="tennis-backfill-summary.json")
    args = parser.parse_args()
    diagnostics = []
    summary = {
        "sport": "tennis",
        "source": "ESPN public ATP/WTA scoreboards",
        "range_start": args.start_date.isoformat(),
        "range_end": args.end_date.isoformat(),
        "slices": diagnostics,
        "coverage_verified_against_independent_draw": False,
        "availability_policy": "first observed final; retrospective rows usable prospectively only",
        "forecast_role": "historical training evidence only; no predictions are generated here",
    }
    try:
        rows = collect(args.start_date, args.end_date, diagnostics)
        summary.update(results_fetched=len(rows), results_by_tour=dict(Counter(r["league"] for r in rows)))
        if not rows:
            raise RuntimeError("ESPN returned no completed singles matches; history was not changed")
        added, total = merge(Path(args.history), rows)
        summary.update(status="completed", results_added=added, history_rows_after_merge=total)
    except Exception as exc:
        summary.update(status="failed", error=str(exc))
        raise
    finally:
        summary.update(captured_at_utc=datetime.now(timezone.utc).isoformat(),
                       parse_issue_count=sum(x.get("parse_issue_count",0) for x in diagnostics))
        summary_path = Path(args.summary)
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
        print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
