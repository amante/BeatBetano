"""NFL 691: retrospective, odds-free team strength and joint score experiment.

Run with python -m validation.nfl_team_strength. No production publication.
"""
import argparse
from collections import defaultdict, deque
import json
from pathlib import Path

import numpy as np
import pandas as pd

from nfl.nfl_hoy import franchise

VERSION = "nfl-team-strength-691-v1"
GAME_TYPES = {"REG", "WC", "DIV", "CON", "SB"}
PBP_COLUMNS = ["game_id", "play_id", "posteam", "defteam", "play_type",
               "qb_dropback", "qb_kneel", "qb_spike", "epa", "success",
               "down", "yardline_100", "qtr", "game_seconds_remaining",
               "total_home_score", "total_away_score"]
SEGMENTS = ("dropback", "rush", "early", "late", "redzone")
PRIOR = np.array([0., .45])
FORM = ["home_attack", "home_allowed", "away_attack", "away_allowed"]
CONTEXT = ["home_field", "rest_diff"]
EFF = [f"{side}_{unit}_{seg}_{metric}" for side in ("home", "away")
       for unit in ("off", "def") for seg in SEGMENTS for metric in ("epa", "success")]
CORE = [k for k in EFF if "_dropback_" in k or "_rush_" in k]
SPREADS = (-10., -7., -3., -2.5, 0., 2.5, 3., 7., 10.)
# Conditional score distribution learned from actual historical pairs.
# Fixed hyperparameters before diagnostic runs; no tuning on reported seasons.
NEIGHBORS, GLOBAL_WEIGHT, MIN_TRAIN = 250, .15, 500


def games_frame(raw):
    columns = ["game_id", "season", "gameday", "gametime", "game_type",
               "home_team", "away_team", "home_score", "away_score", "location"]
    if not set(columns) <= set(raw):
        raise ValueError("Missing schedule columns: " + str(set(columns)-set(raw)))
    d = raw[columns].copy()
    d = d[d.game_type.isin(GAME_TYPES)].dropna(subset=["home_score", "away_score"])
    d["date"] = pd.to_datetime(d.gameday, format="%Y-%m-%d", errors="raise")
    d["home_team"] = d.home_team.map(franchise)
    d["away_team"] = d.away_team.map(franchise)
    if d[["game_id", "home_team", "away_team", "season"]].isna().any().any():
        raise ValueError("Unrecognized completed game identity")
    if (d.home_team == d.away_team).any():
        raise ValueError("Invalid same-franchise matchup")
    for c in ["home_score", "away_score"]:
        d[c] = pd.to_numeric(d[c], errors="raise")
        v = d[c].to_numpy()
        if not np.isfinite(v).all() or (v < 0).any() or (v % 1 != 0).any():
            raise ValueError("Invalid finalized score")
        d[c] = d[c].astype(int)
    if ((d.game_type != "REG") & (d.home_score == d.away_score)).any():
        raise ValueError("Tied postseason final")
    d = d.drop_duplicates()
    if d.game_id.duplicated().any() or d.duplicated(["date", "home_team", "away_team"]).any():
        raise ValueError("Conflicting schedule identities")
    # Historical daily forecast cutoff: 06:01 ET (PR690 prior-day buffer).
    # Exclude early/unknown kickoff from evaluation, but retain completed outcome
    # in later history. nflverse gametime is ET; precise availability unverified.
    parsed = pd.to_datetime(d.gametime, format="%H:%M", errors="coerce")
    d["pregame_cutoff_valid"] = (parsed.dt.hour*60 + parsed.dt.minute > 361)
    d["home_field"] = d.location.astype(str).str.strip().str.lower().map({"home": 1., "neutral": 0.})
    d["season"] = d.season.astype(int)
    return d.sort_values(["date", "game_id"]).reset_index(drop=True)


def aggregate_pbp(pbp, games):
    """Return only usable completed games, never features from target game."""
    if not set(PBP_COLUMNS) <= set(pbp):
        raise ValueError("Missing PBP columns: " + str(set(PBP_COLUMNS)-set(pbp)))
    data = pbp[PBP_COLUMNS].copy()
    data = data[data.game_id.isin(games.game_id)]
    data["posteam"] = data.posteam.map(franchise)
    data["defteam"] = data.defteam.map(franchise)
    schedule = {r.game_id: r for r in games.itertuples()}
    result, rejected = {}, defaultdict(int)
    for gid, all_plays in data.groupby("game_id", sort=False):
        r = schedule[gid]
        # Terminal score + end-of-regulation coverage. This is a conservative
        # integrity check, not proof that every play was captured.
        if (all_plays.play_id.isna().any()
            or all_plays.play_id.duplicated().any()
            or all_plays.total_home_score.max() != r.home_score
            or all_plays.total_away_score.max() != r.away_score
            or not ((all_plays.qtr >= 4) & (all_plays.game_seconds_remaining == 0)).any()):
            rejected["terminal_score_or_play_ids"] += 1
            continue
        p = all_plays[all_plays.play_type.isin(["pass", "run"])
                      & (all_plays.qb_kneel != 1) & (all_plays.qb_spike != 1)].copy()
        p = p[np.isfinite(p.epa) & p.success.isin([0, 1])]
        teams = {r.home_team, r.away_team}
        if (set(p.posteam) != teams or set(p.defteam) != teams
            or (p.posteam == p.defteam).any()
            or p.groupby("posteam").size().min() < 20):
            rejected["team_or_play_coverage"] += 1
            continue
        # Scrambles classified with QB dropbacks, sacks already pass plays.
        dropback = (p.play_type == "pass") | (p.qb_dropback == 1)
        masks = dict(dropback=dropback, rush=~dropback,
                     early=p.down.isin([1, 2]), late=p.down.isin([3, 4]),
                     redzone=p.yardline_100.between(1, 20))
        per_game = {}
        for team in teams:
            stats = {}
            for unit, team_col in (("off", "posteam"), ("def", "defteam")):
                for seg, mask in masks.items():
                    q = p[mask & (p[team_col] == team)]
                    stats[(unit, seg)] = (len(q), q[["epa", "success"]].sum().to_numpy(float))
            per_game[team] = stats
        result[gid] = per_game
    rejected["no_pbp_rows"] = len(schedule)-data.game_id.nunique()
    return result, dict(rejected)


def efficiency(history, season, adjusted, unit, seg):
    # Play-volume weighted with prior 80 pseudo plays, previous season downweight.
    # Adjusted units are deviations around the same neutral prior.
    count, sums = 80., 80.*PRIOR.copy()
    for row in history:
        stats = row["adj" if adjusted else "raw"]
        if stats is None:
            continue
        weight = 1. if row["season"] == season else .35
        n, s = stats[(unit, seg)]
        count += weight*n
        sums += weight*s
    return sums/count


def adjusted_stats(team_raw, opponent_history, season):
    result = {}
    for (unit, seg), (n, sums) in team_raw.items():
        opposing_unit = "def" if unit == "off" else "off"
        expected = efficiency(opponent_history, season, False, opposing_unit, seg)
        result[(unit, seg)] = n, sums-n*(expected-PRIOR)
    return result


def build_features(games, pbp_games):
    hist = defaultdict(lambda: deque(maxlen=8))
    dates, ratings = {}, {}
    previous_season = None
    rows = []
    for day, batch in games.groupby("date", sort=True):
        season = int(batch.season.iloc[0])
        if batch.season.nunique() != 1:
            raise ValueError("Mixed seasons on same date")
        if previous_season is not None and previous_season != season:
            ratings = {t: 1500+.75*(v-1500) for t, v in ratings.items()}
        previous_season = season
        updates = []
        for r in batch.itertuples():
            h, a = r.home_team, r.away_team
            rh, ra = hist[h], hist[a]
            hfa = 0. if r.home_field == 0. else 55.
            elo = 1/(1+10**(-(ratings.get(h, 1500)-ratings.get(a, 1500)+hfa)/400))
            actual = 1. if r.home_score > r.away_score else 0. if r.home_score < r.away_score else .5
            rec = {"game_id": r.game_id, "season": season, "date": day.date().isoformat(),
                   "home": h, "away": a, "game_type": r.game_type,
                   "home_score": r.home_score, "away_score": r.away_score,
                   "home_field": r.home_field, "elo": elo}
            def rest(t):
                return min(21, (day-dates[t]).days) if t in dates else 7.
            rec["rest_diff"] = rest(h)-rest(a)
            for side, history in (("home", rh), ("away", ra)):
                n = len(history)
                rec[side+"_attack"] = (44.+sum(x["scored"] for x in history))/(2+n)
                rec[side+"_allowed"] = (44.+sum(x["allowed"] for x in history))/(2+n)
                rec[side+"_pbp_games"] = sum(x["raw"] is not None for x in history)
                for unit in ("off", "def"):
                    for seg in SEGMENTS:
                        for adj in (False, True):
                            values = efficiency(history, season, adj, unit, seg)
                            for metric, value in zip(("epa", "success"), values):
                                key = f"{side}_{unit}_{seg}_{metric}"
                                rec[("adj_" if adj else "")+key] = float(value)
            rec["eligible"] = bool(r.pregame_cutoff_valid and np.isfinite(r.home_field)
                                  and min(rec["home_pbp_games"], rec["away_pbp_games"]) >= 3)
            rows.append(rec)
            # Target PBP is accessed only AFTER constructing the row, and
            # neither side's update is applied until all same-date rows are built.
            raw = pbp_games.get(r.game_id)
            for team, opp, scored, allowed in ((h, a, r.home_score, r.away_score),
                                               (a, h, r.away_score, r.home_score)):
                stats = raw[team] if raw is not None else None
                adj = adjusted_stats(stats, hist[opp], season) if stats is not None else None
                updates.append((team, {"season": season, "scored": scored, "allowed": allowed,
                                       "raw": stats, "adj": adj}))
            updates[-2][1]["elo_delta"] = 20*(actual-elo)
            updates[-1][1]["elo_delta"] = -20*(actual-elo)
        for team, row in updates:
            hist[team].append(row)
            dates[team] = day
            ratings[team] = ratings.get(team, 1500)+row["elo_delta"]
    return pd.DataFrame(rows)


VARIANTS = {"score_form": FORM+CONTEXT,
            "epa_raw": FORM+CONTEXT+CORE,
            "epa_adjusted": FORM+CONTEXT+["adj_"+k for k in CORE],
            "epa_situational": FORM+CONTEXT+["adj_"+k for k in EFF],
            "epa_adjusted_no_score_form": CONTEXT+["adj_"+k for k in CORE]}


def score_distribution(train, target, columns, neighbors=NEIGHBORS):
    """Weighted empirical joint score pairs; no independent score marginals."""
    # Postseason final scores cannot tie. Regular-season data may contain ties.
    t = (train[train.game_type == "REG"] if target["game_type"] == "REG"
         else train[train.home_score != train.away_score])
    if len(t) < 2:
        raise ValueError("No score support")
    x = t[columns].to_numpy(float)
    query = np.array([target[k] for k in columns], float)
    scale = x.std(axis=0)
    scale[scale < 1e-9] = 1.
    distances = np.mean(((x-query)/scale)**2, axis=1)
    # Deterministic ordering for tied distances, train already sorted by game.
    idx = np.argsort(distances, kind="stable")[:neighbors]
    # Local distance weights; global component preserves observed rare outcomes.
    w = np.full(len(t), GLOBAL_WEIGHT/len(t))
    weights = np.exp(-.5*(distances[idx]-distances[idx].min()))
    w[idx] += (1-GLOBAL_WEIGHT)*weights/weights.sum()
    support = defaultdict(float)
    for h, a, weight in zip(t.home_score, t.away_score, w):
        support[(int(h), int(a))] += float(weight)
    return dict(support)


def distribution_summary(support):
    hwa = [0., 0., 0.]  # home win, tie, away win
    expected_h = expected_a = 0.
    spreads = {str(line): [0., 0., 0.] for line in SPREADS}
    for (h, a), p in support.items():
        margin = h-a
        hwa[0 if margin > 0 else 1 if margin == 0 else 2] += p
        expected_h += h*p
        expected_a += a*p
        for line in SPREADS:
            # Positive handicap is added to HOME score; no market input.
            difference = margin+line
            spreads[str(line)][0 if difference > 0 else 1 if difference == 0 else 2] += p
    return {"ml": hwa, "expected_home": expected_h, "expected_away": expected_a,
            "spreads": spreads}


def _scoring(p, y):
    p = np.asarray(p, float)
    y = np.asarray(y, int)
    actual = np.eye(p.shape[1])[y]
    return {"n": len(y), "brier_multiclass_sum": float(np.mean(np.sum((p-actual)**2, axis=1))),
            "log_loss": float(-np.mean(np.log(np.clip(p[np.arange(len(y)), y], 1e-12, 1.))))}


def binary_metrics(p, y):
    p, y = np.asarray(p, float), np.asarray(y, float)
    clipped = np.clip(p, 1e-12, 1-1e-12)
    if not len(y):
        return {"n": 0, "brier": None, "log_loss": None}
    return {"n": len(y), "brier": float(np.mean((p-y)**2)),
            "log_loss": float(-np.mean(y*np.log(clipped)+(1-y)*np.log1p(-clipped)))}


def evaluate(features, test_seasons):
    folds, predictions, reliability = [], [], []
    for season in test_seasons:
        train = features[(features.season < season) & features.eligible]
        target = features[(features.season == season) & features.eligible]
        total = int((features.season == season).sum())
        if len(train) < MIN_TRAIN or target.empty:
            folds.append({"season": season, "status": "insufficient", "train": len(train),
                          "eligible_test": len(target), "completed_schedule": total})
            continue
        fold_rows = []
        for r in target.to_dict("records"):
            actual = 0 if r["home_score"] > r["away_score"] else 1 if r["home_score"] == r["away_score"] else 2
            row = {k: r[k] for k in ("game_id", "season", "date", "home", "away", "game_type",
                                      "home_score", "away_score", "elo")}
            row.update(actual=actual, train_n=len(train), training_max_season=int(train.season.max()))
            for name, columns in VARIANTS.items():
                support = score_distribution(train, r, columns)
                summary = distribution_summary(support)
                summary["score_pairs"] = [[h, a, p] for (h, a), p in sorted(support.items())]
                row[name] = summary
            fold_rows.append(row)
        metrics = {}
        for name in VARIANTS:
            p = [row[name]["ml"] for row in fold_rows]
            y = [row["actual"] for row in fold_rows]
            decisive = [(v, o) for v, o in zip(p, y) if o != 1]
            # Conditional-on-no-tie only, comparable to legacy Elo proxy.
            conditional = [v[0]/(v[0]+v[2]) if v[0]+v[2]>0 else .5 for v, _ in decisive]
            scores = _scoring(p, y)
            scores["decisive_binary"] = binary_metrics(conditional, [o == 0 for _, o in decisive])
            scores["margin_mae"] = float(np.mean([abs(r[name]["expected_home"]-r[name]["expected_away"]-
                                                     (r["home_score"]-r["away_score"])) for r in fold_rows]))
            scores["total_mae"] = float(np.mean([abs(r[name]["expected_home"]+r[name]["expected_away"]-
                                                    (r["home_score"]+r["away_score"])) for r in fold_rows]))
            scores["spreads"] = {}
            for line in SPREADS:
                outcomes = [0 if r["home_score"]-r["away_score"]+line > 0 else
                            1 if r["home_score"]-r["away_score"]+line == 0 else 2 for r in fold_rows]
                spread_p = [r[name]["spreads"][str(line)] for r in fold_rows]
                scores["spreads"][str(line)] = _scoring(spread_p, outcomes)
                for outcome in range(3):
                    for bucket in range(10):
                        pairs = [(v[outcome], int(o == outcome)) for v, o in zip(spread_p, outcomes)
                                 if min(9, int(v[outcome]*10)) == bucket]
                        if pairs:
                            reliability.append(dict(season=season, model=name, market="spread",
                                                    home_handicap=line, outcome=outcome, bucket=bucket,
                                                    n=len(pairs), predicted=float(np.mean([v for v, _ in pairs])),
                                                    observed=float(np.mean([o for _, o in pairs]))))
            metrics[name] = scores
            for outcome in range(3):
                for bucket in range(10):
                    pairs = [(v[outcome], int(o == outcome)) for v, o in zip(p, y)
                             if min(9, int(v[outcome]*10)) == bucket]
                    if pairs:
                        reliability.append(dict(season=season, model=name, market="ml", home_handicap=None, outcome=outcome, bucket=bucket,
                                                n=len(pairs), predicted=float(np.mean([v for v, _ in pairs])),
                                                observed=float(np.mean([o for _, o in pairs]))))
        decisive = [r for r in fold_rows if r["actual"] != 1]
        metrics["elo_decisive_only"] = binary_metrics([r["elo"] for r in decisive],
                                                      [r["actual"] == 0 for r in decisive])
        reference = metrics["score_form"]
        delta = {name: {"brier_multiclass_sum": metrics[name]["brier_multiclass_sum"]-reference["brier_multiclass_sum"],
                        "log_loss": metrics[name]["log_loss"]-reference["log_loss"]}
                 for name in VARIANTS if name != "score_form"}
        folds.append({"season": season, "status": "diagnostic", "train": len(train),
                      "eligible_test": len(target), "completed_schedule": total,
                      "coverage": len(target)/total, "metrics": metrics, "delta_vs_score_form": delta})
        predictions.extend(fold_rows)
    return folds, predictions, reliability


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--games", required=True)
    p.add_argument("--pbp-dir", required=True)
    p.add_argument("--start-season", type=int, default=2018)
    p.add_argument("--end-season", type=int, default=2026)
    p.add_argument("--test-seasons", type=int, nargs="+", default=[2024, 2025, 2026])
    p.add_argument("--output", required=True)
    a = p.parse_args()
    raw = pd.read_csv(a.games, low_memory=False)
    raw = raw[pd.to_numeric(raw.season, errors="coerce").between(a.start_season, a.end_season)]
    games = games_frame(raw)
    games_by_year, rejected = {}, {}
    for season in sorted(games.season.unique()):
        path = Path(a.pbp_dir)/f"play_by_play_{season}.parquet"
        if not path.exists():
            raise FileNotFoundError(path)
        pbp = pd.read_parquet(path, columns=PBP_COLUMNS)
        good, bad = aggregate_pbp(pbp, games[games.season == season])
        games_by_year.update(good)
        rejected[str(season)] = {"usable_games": len(good), "rejected": bad}
    features = build_features(games, games_by_year)
    folds, predictions, reliability = evaluate(features, a.test_seasons)
    out = Path(a.output)
    out.mkdir(parents=True, exist_ok=True)
    features.to_csv(out/"features.csv", index=False)
    (out/"predictions.json").write_text(json.dumps(predictions, allow_nan=False))
    pd.DataFrame(reliability).to_csv(out/"reliability.csv", index=False)
    report = dict(version=VERSION, odds_used=False, status="retrospective_diagnostic_only",
                  exact_historical_availability_verified=False, point_in_time_proxy="06:01 ET daily cutoff",
                  coverage=rejected, folds=folds, independent_validation_passed=False)
    (out/"comparison.json").write_text(json.dumps(report, indent=2, allow_nan=False))
    print(json.dumps(report, indent=2, allow_nan=False))
    if not predictions:
        raise ValueError("No eligible out-of-sample predictions; see coverage report")


if __name__ == "__main__":
    main()
