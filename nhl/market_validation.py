"""Offline season transfer and division/rivalry ablation. No production changes."""
import json
import math
from collections import defaultdict
from statistics import mean

from nhl.division_rivalry import estimate, load_history, MAX_DIFFERENTIAL_DELTA
from nhl.goal_process import calculate
from nhl.goalie_league_replay import SCHEDULE, YEARS
from nhl.goalie_rest_markets import score


def scale(p, exponent):
    values = {k: max(v, 1e-12) ** exponent for k, v in p.items()}
    return {k: v / sum(values.values()) for k, v in values.items()}


def metrics(rows):
    losses = [score(p, y) for p, y in rows]
    bins = defaultdict(list)
    for p, y in rows:
        top = max(p, key=p.get)
        bins[min(9, int(p[top]*10))].append((p[top], int(top == y)))
    return {"n": len(rows), "brier": mean(x for x, _ in losses),
            "log_loss": mean(x for _, x in losses),
            "reliability": {k: [len(v), mean(x for x, _ in v), mean(y for _, y in v)]
                            for k, v in sorted(bins.items())}}


def observations(m, row):
    yield "ML", m["illustrative_ml"], row["ml_winner"]
    yield "RT", m["regulation"], row["rt_result"]
    for side, other in (("home", "away"), ("away", "home")):
        margin = int(row[f"rt_{side}_goals"]) - int(row[f"rt_{other}_goals"])
        for label, key, event in (
            ("DUAL", "double_chance_regulation", margin >= 0),
            ("FUERTE", "strong_win_regulation", margin >= 2),
            ("plus3", "three_goal_lead", row[side + "_reached_plus3"] == "True")):
            p = m[key][side]
            yield label, {True: p, False: 1-p}, event
    first = m["first_to_three_goal_lead"]
    yield "first_plus3", dict(first, neither=max(0, 1-sum(first.values()))), row["first_to_plus3"] or "neither"


def evaluate():
    labels, _ = load_history(SCHEDULE)
    rows = [r for r in labels if r["game_id"][:4] in YEARS]
    sets = defaultdict(list)
    counts = defaultdict(int)
    for year in YEARS:
        history = defaultdict(list)
        season = sorted((r for r in rows if r["game_id"].startswith(year)), key=lambda r:r["date"])
        if len(season) != 1312:
            raise ValueError("incomplete regular season")
        for row in season:
            h, a = row["home"], row["away"]
            home, away = history[h], history[a]
            if min(len(home), len(away)) >= 20:
                # Aggregate sporting proxy, using regulation goals before this game only.
                x = math.sqrt(mean(g for g, _ in home)*mean(g for _, g in away))
                y = math.sqrt(mean(g for g, _ in away)*mean(g for _, g in home))
                m = calculate(x, y)
                for label, p, actual in observations(m, row):
                    sets[year, label].append((p, actual))
                if year == YEARS[-1]:
                    e = estimate(h, a, row["date"], rows)
                    if e["rivalry"]:
                        counts["flagged"] += 1
                    d = e.get("division_adjustment_goal_differential", 0.)
                    div = max(-MAX_DIFFERENTIAL_DELTA, min(MAX_DIFFERENTIAL_DELTA, d))
                    full = e["expected_goal_differential_delta"]
                    if e["rivalry"] and abs(full-div) > 1e-9:
                        counts["changed"] += 1
                        for name, shift in (("none", 0), ("division", div), ("rivalry", full)):
                            pred = calculate(x+shift/2, y-shift/2)
                            for label, p, actual in observations(pred, row):
                                sets[name, label].append((p, actual))
            gf, ga = int(row["rt_home_goals"]), int(row["rt_away_goals"])
            home.append((gf, ga))
            away.append((ga, gf))
    result = {"official": False, "rivalry_counts": dict(counts), "markets": {}}
    for label in ("ML", "RT", "DUAL", "FUERTE", "plus3", "first_plus3"):
        train, test = (sets[y, label] for y in YEARS)
        raw = metrics(test)
        flat = {k: sum(y == k for _, y in train)/len(train) for k in train[0][0]}
        report = {"raw": raw, "prior_season_frequency": metrics([(flat,y) for _,y in test])}
        if label in ("ML", "RT"):
            exponent = min((1., .5, .75, 1.25, 1.5, 2.),
                           key=lambda t: sum(score(scale(p,t), y)[1] for p,y in train))
            report.update(exponent=exponent, calibrated_trial=metrics([(scale(p,exponent),y) for p,y in test]))
        if counts["changed"]:
            report["rivalry_subset"] = {name: metrics(sets[name,label]) for name in ("none","division","rivalry")}
        result["markets"][label] = report
    return result


if __name__ == "__main__":
    print(json.dumps(evaluate(), indent=2))
