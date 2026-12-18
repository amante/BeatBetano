"""Run from repository root: python -m nhl.goalie_league_replay CACHE [--download].

Historical proxy. Each team gets its own first 20 regular-season games.
Only game IDs, teams and dates are read from the schedule CSV.
"""
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
from random import Random
from statistics import mean
from urllib.request import urlopen

from nhl.goalie_starter_replay import replay

SCHEDULE = Path("reports/nhl/goalie-candidate-2026-11-02/evidence/labels.csv")
VARIANTS = {"challenger": (0.5, 0.25), "rest_only": (0, 0.25), "recent_only": (0.5, 0)}
YEARS = ("2024", "2025")


def schedule(rows, limit=20):
    groups = defaultdict(list)
    seen = set()
    for row in sorted(rows, key=lambda r: (r["date"], r["game_id"])):
        game = row["game_id"]
        year = game[:4]
        if year not in YEARS or game[4:6] != "02":
            continue
        if not game.isdigit() or len(game) != 10 or game in seen or row["home"] == row["away"]:
            raise ValueError(f"invalid schedule entry {game}")
        seen.add(game)
        for team in (row["home"], row["away"]):
            games = groups[year, team]
            if len(games) < limit:
                games.append(row)
    clubs = {team for _, team in groups}
    if len(clubs) != 32 or any(len(groups[y, t]) != limit for y in YEARS for t in clubs):
        raise ValueError(f"expected 32 teams with {limit} games each per season")
    return groups


def load_box(row, cache, download):
    game = row["game_id"]
    path = cache / f"{game}.json"
    if not path.exists() and download:
        with urlopen(f"https://api-web.nhle.com/v1/gamecenter/{game}/boxscore", timeout=30) as f:
            box = json.load(f)
    else:
        box = json.loads(path.read_text())
    year = int(game[:4])
    if (str(box["id"]) != game or box["gameDate"] != row["date"]
            or str(box["season"]) != f"{year}{year+1}"
            or any(box[s + "Team"]["abbrev"] != row[s] for s in ("home", "away"))):
        raise ValueError(f"boxscore mismatch {game}")
    if download and not path.exists():
        path.write_text(json.dumps(box))
    return box


def aggregate(results):
    # Equal team weights because each window has exactly 15 scored games.
    if not results or any(r["eligible"] != 15 for r in results):
        raise ValueError("incomplete evaluation")
    return {name: {m: mean(r["metrics"][name][m] for r in results)
                   for m in ("brier", "log_loss")}
            for name in ("baseline", *VARIANTS)}


def reliability(results, name):
    bins = defaultdict(list)
    for result in results:
        for row in result["metrics"][name]["reliability"]:
            bins[row["lower"]].append(row)
    curve = []
    for lower, values in sorted(bins.items()):
        n = sum(v["n"] for v in values)
        curve.append({"lower": lower, "n": n, **{
            k: sum(v["n"] * v[k] for v in values) / n for k in ("confidence", "accuracy")}})
    return curve


def paired_summary(by_team):
    rng = Random(647)
    output = {}
    for metric in ("brier", "log_loss"):
        delta = [v["challenger"][metric] - v["baseline"][metric] for v in by_team.values()]
        draws = sorted(sum(rng.choices(delta, k=len(delta))) / len(delta) for _ in range(10000))
        output[metric] = {"improved": sum(d < 0 for d in delta), "delta": mean(delta),
                          "team_bootstrap_95": [draws[249], draws[9749]]}
    return output


def league(cache, download=False):
    with SCHEDULE.open() as f:
        groups = schedule(csv.DictReader(f))
    cache.mkdir(parents=True, exist_ok=True)
    rows = {r["game_id"]: r for games in groups.values() for r in games}
    boxes = {i: load_box(r, cache, download) for i, r in rows.items()}
    results = {}
    for (year, team), games in sorted(groups.items()):
        sample = [boxes[r["game_id"]] for r in games]
        variants = {}
        for name, weights in VARIANTS.items():
            report, = replay(sample, team, *weights)["seasons"].values()
            variants[name] = report["metrics"]["challenger"]
        report["metrics"].update(variants)
        results[year, team] = report
    summary = {}
    for period in (*YEARS, "combined"):
        subset = {(y, t): v for (y, t), v in results.items() if period in (y, "combined")}
        teams = sorted({t for y, t in subset})
        by_team = {t: aggregate([v for (_, club), v in subset.items() if club == t]) for t in teams}
        scored = {r["game_id"] for key in subset for r in groups[key][5:]}
        summary[period] = {"unique_scored_games": len(scored),
                           "reliability": {name: reliability(subset.values(), name)
                                           for name in ("baseline", "challenger")},
                           "n": sum(v["eligible"] for v in subset.values()),
                           "missing": sum(v["missing_starter"] for v in subset.values()),
                           "metrics": aggregate(list(subset.values())), "paired": paired_summary(by_team)}
    return {"retrospective_proxy": True, "official": False, "unique_games": len(boxes),
            "summary": summary, "details": {f"{y}-{t}": v for (y, t), v in results.items()}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    print(json.dumps(league(args.cache, args.download), indent=2))
