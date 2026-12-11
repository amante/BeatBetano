"""Backfill pregame tennis results with ESPN player IDs for the Elo history."""
import argparse
import json
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from frontend.collect_daily import parse_event

BASE = "https://site.api.espn.com/apis/site/v2/sports/tennis"
TOURS = ("ATP", "WTA")
FINAL = {"STATUS_FINAL", "STATUS_FULL_TIME", "FINAL"}
MAX_DAYS = 3 * 366
SPLIT_THRESHOLD = 900


def _request(tour, start, end):
    query = urlencode({"dates": f"{start:%Y%m%d}-{end:%Y%m%d}", "limit": 1000})
    url = f"{BASE}/{tour.lower()}/scoreboard?{query}"
    request = Request(url, headers={"User-Agent": "BeatBetano tennis history research/1.0",
                                    "Accept": "application/json"})
    last_error = None
    for attempt in range(3):
        try:
            with urlopen(request, timeout=25) as response:
                payload = json.load(response)
            events = payload.get("events")
            if not isinstance(events, list):
                raise ValueError(f"Unexpected ESPN scoreboard schema for {tour} {start}..{end}")
            if len(events) >= SPLIT_THRESHOLD and start < end:
                middle = start + timedelta(days=(end - start).days // 2)
                return (_request(tour, start, middle)
                        + _request(tour, middle + timedelta(days=1), end))
            rows = []
            for event in events:
                row = parse_event(event, "tennis", league=tour)
                if not row or row.get("completed") is not True:
                    continue
                if str(row.get("status", "")).upper() not in FINAL:
                    continue
                first, second, winner = (row.get("home_player_id"), row.get("away_player_id"),
                                         row.get("winner_player_id"))
                if not first or not second or not winner or first == second or winner not in (first, second):
                    continue
                started = datetime.fromisoformat(row["start_utc"].replace("Z", "+00:00"))
                if started.date() < start or started.date() > end:
                    continue
                rows.append(row)
            return rows
        except Exception as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(1 + attempt)
    raise RuntimeError(f"ESPN fetch failed for {tour} {start}..{end}: {last_error}") from last_error


def collect(start, end):
    if end < start:
        raise ValueError("end-date must be on or after start-date")
    if (end - start).days > MAX_DAYS:
        raise ValueError(f"Range exceeds the {MAX_DAYS}-day safety limit")
    rows = []
    cursor = start
    while cursor <= end:
        chunk_end = min(end, cursor + timedelta(days=27))
        for tour in TOURS:
            rows.extend(_request(tour, cursor, chunk_end))
        cursor = chunk_end + timedelta(days=1)
    by_id = {}
    for row in rows:
        event_id = str(row.get("id") or "")
        if not event_id:
            continue
        storage_key = f"{row.get('league')}:{event_id}"
        existing = by_id.get(storage_key)
        if existing is not None:
            identity = ("start_utc", "league", "home_player_id", "away_player_id", "winner_player_id")
            if any(existing.get(key) != row.get(key) for key in identity):
                raise ValueError(f"Conflicting ESPN tennis result for event {storage_key}")
        by_id[storage_key] = row
    return sorted(by_id.values(), key=lambda row: (row["start_utc"], row["league"], row["id"]))


def merge(history_path, additions):
    existing = json.loads(history_path.read_text()) if history_path.exists() else []
    if not isinstance(existing, list):
        raise ValueError("History file must contain a JSON list")
    keyed = {f"{row.get('sport', '')}:{row.get('id')}": row
             for row in existing if isinstance(row, dict) and row.get("id") is not None}
    added = 0
    for row in additions:
        key = f"{row['sport']}:{row['id']}"
        old = keyed.get(key)
        if old is not None:
            identity = ("sport", "start_utc", "league", "home_player_id", "away_player_id", "winner_player_id")
            if any(old.get(field) not in (None, row.get(field)) for field in identity):
                raise ValueError(f"History conflicts with ESPN event {key}; no file written")
            keyed[key] = {**old, **row}
        else:
            keyed[key] = row
            added += 1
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
    rows = collect(args.start_date, args.end_date)
    if not rows:
        raise RuntimeError("ESPN returned no completed singles matches; history was not changed")
    added, total = merge(Path(args.history), rows)
    summary = {
        "sport": "tennis",
        "source": "ESPN public ATP/WTA scoreboards",
        "range_start": args.start_date.isoformat(),
        "range_end": args.end_date.isoformat(),
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "results_fetched": len(rows),
        "results_added": added,
        "history_rows_after_merge": total,
        "forecast_role": "historical training evidence only; no predictions are generated here",
    }
    summary_path = Path(args.summary)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
