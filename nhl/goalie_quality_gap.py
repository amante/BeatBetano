"""Paired goalie-quality and rest ablations using the #649 historical proxy."""
import argparse
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean

from nhl.goalie_rest_markets import matchups, markets, mixtures, paired_ci, score

MIN_SHOTS = 200
GAP = .015


def classify(team):
    # Smoothed start shares preserve the ranking by starts. Tie-break by ID.
    ids = sorted(team["baseline"], key=lambda i: (-team["baseline"][i], int(i)))[:2]
    if len(ids) < 2 or any(team["shots"].get(i, 0) < MIN_SHOTS for i in ids):
        return "unknown", ids
    first, second = ids
    gap = team["rates"][first] - team["rates"][second]
    if abs(gap) + 1e-12 < GAP:
        return "small", ids
    return ("primary_better" if gap > 0 else "secondary_better"), ids


def prepare(team):
    category, ids = classify(team)
    wide = category in ("primary_better", "secondary_better")
    rates = team["rates"].copy()
    if wide:
        # Equalize the two rates, holding their frequency-weighted mean fixed.
        weights = team["baseline"]
        pooled = sum(weights[i] * rates[i] for i in ids) / sum(weights[i] for i in ids)
        for i in ids:
            rates[i] = pooled
    return category, dict(team, rates=rates), dict(team, short_only=(
        team["short_only"] if wide and team["short"] else team["baseline"]))


def compare(home, away):
    hc, hp, hs = prepare(home)
    ac, ap, ats = prepare(away)
    h, a = mixtures(hs, ats), mixtures(ats, hs)
    forecasts = {
        "quality": markets(h["baseline"], a["baseline"]),
        "pooled": markets(mixtures(hp, ap)["baseline"], mixtures(ap, hp)["baseline"]),
        "selective_rest": markets(h["short_only"], a["short_only"]),
    }
    return (hc, ac), forecasts


def summarize(rows):
    report = {"n": len(rows)}
    for market in ("ML", "RT"):
        report[market] = {}
        for j, metric in enumerate(("brier", "log_loss")):
            values = {model: mean(r[market][model][j] for _, r in rows)
                      for model in ("pooled", "quality", "selective_rest")}
            for model, ref in (("quality", "pooled"), ("selective_rest", "quality")):
                blocks = defaultdict(list)
                for day, r in rows:
                    blocks[day.isocalendar()[:2]].append(r[market][model][j] - r[market][ref][j])
                values[model + "_minus_" + ref] = {
                    "delta": values[model] - values[ref],
                    "ci95": paired_ci({k: (sum(v), len(v)) for k, v in blocks.items()})}
            report[market][metric] = values
    return report


def evaluate(cache, download=False):
    groups = defaultdict(list)
    counts = defaultdict(int)
    for year, day, home, away, row in matchups(cache, download):
        categories, forecasts = compare(home, away)
        wide = [c.endswith("_better") for c in categories]
        for c in categories:
            counts[c] += 1
        short = any(w and t["short"] for w, t in zip(wide, (home, away)))
        scores = {m: {k: score(p[m], row[field]) for k, p in forecasts.items()}
                  for m, field in (("ML", "ml_winner"), ("RT", "rt_result"))}
        for period in (year, "combined"):
            for group, include in (("all", True), ("wide", any(wide)), ("wide_short", short)):
                if include:
                    groups[f"{period}_{group}"].append((day, scores))
    return {"official": False, "retrospective_proxy": True, "team_counts": dict(counts),
            "min_shots": MIN_SHOTS, "absolute_gap": GAP,
            "results": {k: summarize(v) for k, v in groups.items()}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    print(json.dumps(evaluate(args.cache, args.download), indent=2))
