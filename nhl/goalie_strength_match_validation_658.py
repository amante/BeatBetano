"""Score archived prospective 658 joint-model runs against separate final NHL boxscores.

Usage: python -m nhl.goalie_strength_match_validation_658 BOX_DIRECTORY RUN_JSON ...
Only fully weighted pregame scenarios and paired predictions enter scoring.
No retrospective use of realized goalie to select forecast, no refit.
"""
import argparse
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from nhl.pulso_pregame_v7 import parse_utc

VARIANTS = {"v12": "markets", "raw_657": "goalie_strength_state_shadow",
            "shrink_658": "goalie_strength_reliability_658"}


def probabilities(game, include_659=False):
    scenarios = game["scenarios"]
    if not scenarios or any(type(s.get("scenario_weight")) not in (int,float)
                            or not 0 <= s["scenario_weight"] <= 1 for s in scenarios):
        return None
    if not math.isclose(sum(s["scenario_weight"] for s in scenarios),1,abs_tol=1e-8):
        return None
    result = {}
    for variant, key in {**VARIANTS, **({"integrity_659":"goalie_integrity_659"} if include_659 else {})}.items():
        ml = 0.
        rt = dict.fromkeys(("home","draw","away"),0.)
        for s in scenarios:
            w = s["scenario_weight"]
            if not w:
                continue
            if key == "markets":
                markets = s[key]
            else:
                shadow = s.get(key,{})
                if shadow.get("status") != "experimental_conditional" or shadow.get("official") is not False:
                    return None
                markets = shadow["markets"]
            if markets.get("official") is not False:
                return None
            values = markets["regulation"]
            winner = markets["illustrative_ml"]
            if any(not 0 <= x <= 1 for x in (*values.values(),*winner.values())) or not math.isclose(sum(values.values()),1,abs_tol=2e-5) or not math.isclose(sum(winner.values()),1,abs_tol=2e-5):
                return None
            ml += w*winner["home"]
            for outcome in rt:
                rt[outcome] += w*values[outcome]
        result[variant] = {"ML": {"home":ml,"away":1-ml}, "RT":rt}
    return result


def score(batches, box_directory, include_659=False):
    frozen = {}
    counts = Counter()
    for batch in batches:
        if batch.get("kind") != "nhl_joint_match_daily_runs_v322" or batch.get("odds_used") is not False or batch.get("official") is not False:
            counts["rejected_batches"] += 1
            continue
        try:
            created = parse_utc(batch["forecast_completed_at_utc"])
            generated = parse_utc(batch["generated_at_utc"])
        except (KeyError, TypeError, ValueError):
            counts["rejected_missing_completion_stamp"] += 1
            continue
        for game in batch["games"]:
            start = parse_utc(game["start_utc"])
            captured = parse_utc(game["captured_at_utc"])
            if not captured <= generated <= created < start or game.get("odds_used") is not False or game.get("official") is not False:
                counts["rejected_late_or_nonresearch"] += 1
                continue
            # Fixed prospective policy: earliest eligible snapshot for each game.
            gid = str(game["game_id"])
            if gid not in frozen or created < frozen[gid][0]:
                frozen[gid] = (created,game)
    scores = defaultdict(list)
    for gid, (_,game) in frozen.items():
        path = box_directory / (gid+".json")
        if not path.exists():
            counts["pending_outcome"] += 1
            continue
        box = json.loads(path.read_text())
        if box.get("gameState") not in ("FINAL","OFF"):
            counts["pending_outcome"] += 1
            continue
        if str(box["id"]) != gid or parse_utc(box["startTimeUTC"]) != parse_utc(game["start_utc"]) or any(box[s+"Team"]["abbrev"] != game[s] for s in ("home","away")):
            raise ValueError("official boxscore identity mismatch")
        h,a = box["homeTeam"]["score"],box["awayTeam"]["score"]
        period = box.get("gameOutcome",{}).get("lastPeriodType")
        if period not in ("REG","OT","SO") or type(h) is not int or type(a) is not int or h==a:
            counts["outcome_unavailable"] += 1
            continue
        try:
            prediction = probabilities(game, include_659=include_659)
        except (KeyError, TypeError, ValueError, ArithmeticError):
            prediction = None
        if not prediction:
            counts["unpaired_or_incomplete_scenarios"] += 1
            continue
        winner = "home" if h>a else "away"
        actual = {"ML":winner,"RT":"draw" if period!="REG" else winner}
        counts["paired_games"] += 1
        for variant, markets in prediction.items():
            for market, p in markets.items():
                y = actual[market]
                # Binary Brier for ML; multiclass sum Brier for RT.
                brier = (p["home"]-int(y=="home"))**2 if market=="ML" else sum((v-int(k==y))**2 for k,v in p.items())
                loss = -math.log(max(1e-6,p[y]))
                scores[(gid[:4],variant,market)].append((brier,loss,p,y))
    results = {}
    for (season,variant,market), rows in scores.items():
        bins = defaultdict(lambda:[0,0.,0])
        for _,_,p,y in rows:
            for k,v in p.items():
                b = bins[(k,min(9,int(v*10)))]
                b[0]+=1; b[1]+=v; b[2]+=int(k==y)
        results.setdefault(season,{}).setdefault(variant,{})[market] = {
            "games":len(rows),"brier":sum(r[0] for r in rows)/len(rows),
            "log_loss":sum(r[1] for r in rows)/len(rows),
            "reliability":[{"outcome":k,"bin":i,"games":b[0],"mean_prediction":b[1]/b[0],"observed_frequency":b[2]/b[0]} for (k,i),b in sorted(bins.items())]}
    return {"official":False,"calibrated":False,"odds_used":False,"counts":dict(counts),
            "snapshot_policy":"earliest pregame snapshot; paired complete scenario mass only",
            "results_by_season":results,"limitations":"Prospective scoring, not parameter fitting or independent-season certification. Missing scenario weights are never normalized."}


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("box_directory",type=Path)
    parser.add_argument("runs",type=Path,nargs="+")
    parser.add_argument("--include-659",action="store_true",help="Require paired #659 probabilities too")
    args=parser.parse_args()
    print(json.dumps(score([json.loads(p.read_text()) for p in args.runs],args.box_directory,include_659=args.include_659),indent=2))
