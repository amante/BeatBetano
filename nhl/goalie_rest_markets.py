"""Offline NHL rest sensitivity using prior team data and independent Poisson mixtures."""
import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from random import Random
from statistics import mean

from nhl.goal_process import poisson
from nhl.goalie_league_replay import SCHEDULE, YEARS, load_box, schedule
from nhl.goalie_starter_replay import extract, rotation_pairs
from nhl.joint_match_engine_320 import _aggregate_scoring_rate

MODES = ("baseline", "rest", "short_only")


def histories(records, cutoff):
    """Materialize each snapshot before adding its own outcome and goalie stats."""
    records = sorted(records, key=lambda item: item[0][0])
    weights = dict(rotation_pairs([r[0] for r in records], 0, .25))
    shots, saves = Counter(), Counter()
    gf = ga = 0
    previous = None
    snapshots = {}
    for n, ((start, _, _), game, goals, allowed, goalies) in enumerate(records):
        if start.date() > cutoff:
            pair = weights[start]
            short = (start - previous).total_seconds() < 30 * 3600
            total = sum(shots.values())
            # Shrink small goalie samples toward prior team save rate.
            prior = sum(saves.values()) / total
            rates = {i: (saves[i] + 200 * prior) / (shots[i] + 200) for i in pair["baseline"]}
            snapshots[game] = {
                "season": {"goals_for_per_game": gf / n, "goals_against_per_game": ga / n,
                           "shots_against_per_game": total / n},
                "rates": rates, "short": short, "shots": dict(shots), "baseline": pair["baseline"],
                "rest": pair["challenger"],
                "short_only": pair["challenger"] if short else pair["baseline"],
            }
        previous = start
        gf += goals
        ga += allowed
        for goalie in goalies:
            i = str(goalie["playerId"])
            shots[i] += goalie["shotsAgainst"]
            saves[i] += goalie["saves"]
    return snapshots


def mixtures(attack, defense):
    distributions = {}
    for i, rate in defense["rates"].items():
        lam = _aggregate_scoring_rate(attack, defense, {"save_pct": rate})["expected_goals"]
        distributions[i] = poisson(lam)
    return {mode: [sum(w * distributions[i][k] for i, w in defense[mode].items())
                   for k in range(len(next(iter(distributions.values()))))] for mode in MODES}


def markets(h, a):
    draw = sum(x * y for x, y in zip(h, a))
    win = sum(p * sum(a[:k]) for k, p in enumerate(h))
    return {"ML": {"home": win + draw / 2, "away": 1 - win - draw / 2},
            "RT": {"home": win, "draw": draw, "away": 1 - win - draw}}


def score(p, label):
    # Binary ML Brier and multiclass RT Brier.
    brier = sum((v - (i == label)) ** 2 for i, v in p.items())
    return brier / (2 if len(p) == 2 else 1), -math.log(max(1e-15, p[label]))


def paired_ci(values):
    """Approximate paired interval resampling calendar weeks."""
    blocks = list(values.values())
    rng = Random(648)
    draws = []
    for _ in range(3000):
        sample = rng.choices(blocks, k=len(blocks))
        draws.append(sum(s for s, n in sample) / sum(n for s, n in sample))
    draws.sort()
    return [draws[74], draws[2924]]


def summary(games):
    result = {"n": len(games)}
    for market in ("ML", "RT"):
        result[market] = {}
        for mode in MODES:
            metrics = {}
            for j, name in enumerate(("brier", "log_loss")):
                values = [scores[market][mode][j] for _, _, scores in games]
                metrics[name] = mean(values)
                if mode != "baseline":
                    weeks = defaultdict(list)
                    for value, (day, _, scores) in zip(values, games):
                        weeks[day.isocalendar()[:2]].append(value - scores[market]["baseline"][j])
                    metrics[name + "_delta_ci"] = paired_ci(
                        {k: (sum(v), len(v)) for k, v in weeks.items()})
            result[market][mode] = metrics
    return result


def matchups(cache, download=False):
    with SCHEDULE.open() as f:
        groups = schedule(csv.DictReader(f), limit=82)
    cache.mkdir(parents=True, exist_ok=True)
    rows = {r["game_id"]: r for games in groups.values() for r in games}
    records = defaultdict(list)
    for game, row in rows.items():
        box = load_box(row, cache, download)
        for side, other in (("home", "away"), ("away", "home")):
            team = row[side]
            records[game[:4], team].append((
                extract(box, team), game, int(row[f"rt_{side}_goals"]), int(row[f"rt_{other}_goals"]),
                box["playerByGameStats"][side + "Team"]["goalies"]))
    cutoffs = {y: max(sorted(r[0][0] for r in games)[19].date()
                      for (year, _), games in records.items() if year == y) for y in YEARS}
    snapshots = {key: histories(games, cutoffs[key[0]]) for key, games in records.items()}
    starts = {r[1]: r[0][0] for games in records.values() for r in games}
    for game, row in rows.items():
        year, day = game[:4], starts[game].date()
        if day <= cutoffs[year]:
            continue
        home, away = (snapshots[year, row[s]][game] for s in ("home", "away"))
        yield year, day, home, away, row


def evaluate(cache, download=False):
    samples = defaultdict(list)
    for year, day, home, away, row in matchups(cache, download):
        h, a = mixtures(home, away), mixtures(away, home)
        forecasts = {mode: markets(h[mode], a[mode]) for mode in MODES}
        scores = {market: {mode: score(forecasts[mode][market], row[field]) for mode in MODES}
                  for market, field in (("ML", "ml_winner"), ("RT", "rt_result"))}
        samples[year].append((day, home["short"] or away["short"], scores))
    all_games = sum(samples.values(), [])
    samples["combined"] = all_games
    samples["any_short"] = [g for g in all_games if g[1]]
    samples["neither_short"] = [g for g in all_games if not g[1]]
    return {"official": False, "retrospective_proxy": True,
            "results": {k: summary(v) for k, v in samples.items()}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    print(json.dumps(evaluate(args.cache, args.download), indent=2))
