"""Evaluate fixed season frequency + rest after the 20-game pilot."""
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from nhl.goalie_league_replay import YEARS, SCHEDULE, load_box, paired_summary, schedule
from nhl.goalie_starter_replay import extract, rotation_pairs
from nhl.goalie_starter_validation import summarize


def windows(games, cutoff):
    games = sorted(games)
    if len(games) != 82:
        raise ValueError("expected a full regular season")
    previous = games[4][0]
    for number, (start, pair) in enumerate(rotation_pairs(games, 0, 0.25), 6):
        yield "full", pair
        if number > 20:
            yield "after_20", pair
            if start.date() > cutoff:
                yield "holdout", pair
                gap = (start - previous).total_seconds() / 3600
                yield "under_30h" if gap < 30 else "at_least_30h", pair
        previous = start


def evaluate_seasons(cache, download=False):
    with SCHEDULE.open() as f:
        groups = schedule(csv.DictReader(f), limit=82)
    cache.mkdir(parents=True, exist_ok=True)
    games = defaultdict(list)
    rows = {r["game_id"]: r for season in groups.values() for r in season}
    for game, row in rows.items():
        box = load_box(row, cache, download)
        for team in (row["home"], row["away"]):
            games[game[:4], team].append(extract(box, team))

    # Exclude the entire UTC date of the last pilot puck drop league-wide.
    cutoffs = {year: max(sorted(v)[19][0].date() for (y, _), v in games.items() if y == year)
               for year in YEARS}
    samples = defaultdict(lambda: defaultdict(list))
    for (year, team), history in sorted(games.items()):
        for window, pair in windows(history, cutoffs[year]):
            for period in (year, "combined"):
                samples[period, window][team].append(pair)

    reports = defaultdict(dict)
    for (period, window), clubs in samples.items():
        result = summarize([p for records in clubs.values() for p in records])
        if window == "holdout":
            details = {t: summarize(records) for t, records in clubs.items()}
            result["by_team"] = details
            # Bootstrap equal-weight club means, distinct from pooled scores.
            result["paired_club_means"] = paired_summary({t: d["metrics"] for t, d in details.items()})
        reports[period][window] = result
    return {"official": False, "retrospective_proxy": True, "games": len(rows),
            "excluded_through_utc": {y: d.isoformat() for y, d in cutoffs.items()},
            "recent_weight": 0, "rest_weight": 0.25, "results": reports}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    print(json.dumps(evaluate_seasons(args.cache, args.download), indent=2))
