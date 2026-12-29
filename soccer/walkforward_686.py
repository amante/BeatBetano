"""Season-block walk-forward soccer 1X2 evaluation (retrospective research only).

All model inputs are previous completed seasons' sporting results; no market data.
2022/23 is a calibration seed; 2023/24 and 2024/25 development evaluation;
2025/26 is a fixed independent-season holdout, never used for its own fitting.
"""
import argparse
from collections import defaultdict
from datetime import date
import json
import math
from pathlib import Path

from soccer.history_684 import SOURCES,SEASONS
from soccer.poisson import fit,predict,frequency,metrics

MODEL_NAMES=("frequency","poisson_raw","poisson_temperature","poisson_temperature_draw")
TEMPERATURES=(0.8,0.9,1.0,1.1,1.25,1.5)
DRAW_BIASES=(-0.30,-0.15,0.0,0.15,0.30)
SEED=2022
HOLDOUT=2025
MIN_CALIBRATION=100


def season_label(y):
    return f"{y}-{(y+1)%100:02d}"


def outcome(row):
    return 0 if row["hg"]>row["ag"] else 2 if row["hg"]<row["ag"] else 1


def calibrate(p,t,b):
    if len(p)!=3 or any(not math.isfinite(x) or x<0 for x in p) or abs(sum(p)-1)>1e-7:
        raise ValueError("invalid 1X2 distribution")
    logits=[math.log(max(x,1e-15))/t+(b if i==1 else 0) for i,x in enumerate(p)]
    z=max(logits)
    w=[math.exp(x-z) for x in logits]
    return [x/sum(w) for x in w]


def fit_calibrator(records,allow_draw):
    if len(records)<MIN_CALIBRATION:
        return {"temperature":1.0,"draw_bias":0.0,"n":len(records),"status":"identity_insufficient_sample"}
    grid=[(t,b) for t in TEMPERATURES for b in (DRAW_BIASES if allow_draw else (0.0,))]
    def objective(pair):
        t,b=pair
        nll=-sum(math.log(max(calibrate(p,t,b)[y],1e-15)) for p,y in records)/len(records)
        return (nll,abs(t-1)+abs(b),t,b)
    t,b=min(grid,key=objective)
    return {"temperature":t,"draw_bias":b,"n":len(records),"status":"fitted_prior_oos"}


def reliability(ps,rows):
    bins=[]
    for cls,label in enumerate(("home","draw","away")):
        for i in range(10):
            indices=[j for j,p in enumerate(ps) if min(9,int(p[cls]*10))==i]
            if indices:
                bins.append({"class":label,"lo":i/10,"hi":(i+1)/10,"n":len(indices),
                             "mean_probability":sum(ps[j][cls] for j in indices)/len(indices),
                             "observed_rate":sum(outcome(rows[j])==cls for j in indices)/len(indices)})
            else:
                bins.append({"class":label,"lo":i/10,"hi":(i+1)/10,"n":0,
                             "mean_probability":None,"observed_rate":None})
    return bins


def summarize(records):
    if not records:
        return {}
    rows=[r["result"] for r in records]
    result={}
    for model in MODEL_NAMES:
        ps=[r["probabilities"][model] for r in records]
        result[model]={**metrics(ps,rows),"reliability":reliability(ps,rows),
                       "mean_draw_probability":sum(p[1] for p in ps)/len(ps),
                       "observed_draw_rate":sum(outcome(r)==1 for r in rows)/len(rows)}
    raw=result["poisson_raw"]
    for model in MODEL_NAMES:
        result[model]["delta_vs_raw"]={k:result[model][k]-raw[k] for k in ("brier_sum","log_loss","accuracy")}
    return result


def validate_block(rows,slug,y):
    expected=SOURCES[slug][2]
    if slug=="fra.1" and y<2023:
        expected=20
    teams={r[t] for r in rows for t in ("home","away")}
    pairs={(r["home"],r["away"]) for r in rows}
    if len(teams)!=expected or len(rows)!=expected*(expected-1) or pairs!={(h,a) for h in teams for a in teams if h!=a}:
        raise ValueError("incomplete or duplicate season block")
    for r in rows:
        if r["competition_id"]!=slug or r["season"]!=season_label(y):
            raise ValueError("cross-competition or season contamination")
        d=date.fromisoformat(r["date"])
        if not date(y,7,1)<=d<date(y+1,7,1) or any(type(r[k]) is not int or r[k]<0 for k in ("hg","ag")):
            raise ValueError("invalid date or score")


def evaluate(history_manifest,rows,fit_model=fit,predict_model=predict):
    if history_manifest.get("odds_used") is not False or history_manifest.get("model_activated") is not False:
        raise ValueError("unexpected historical source flags")
    groups=defaultdict(list)
    for r in rows:
        groups[r["competition_id"],r["season"]].append(r)
    approved={(r["competition_id"],r["season"]) for r in history_manifest["sources"] if r["status"]=="complete_candidate"}
    if set(groups)!=approved:
        raise ValueError("candidate rows and historical manifest disagree")
    if any(slug not in SOURCES or season not in {season_label(y) for y in SEASONS} for slug,season in groups):
        raise ValueError("unapproved evaluation block")
    records=[]; folds=[]
    for slug in SOURCES:
        prior_oos=[]
        training=[]
        earlier_complete=True
        for y in SEASONS:
            season=season_label(y)
            block=sorted(groups.get((slug,season),[]),key=lambda r:(r["date"],r["home"],r["away"]))
            if not block:
                folds.append({"competition_id":slug,"season":season,"status":"missing_complete_season"})
                earlier_complete=False
                continue
            validate_block(block,slug,y)
            if y==SEASONS[0]:
                training.extend(block)
                folds.append({"competition_id":slug,"season":season,"status":"initial_training","games":len(block)})
                continue
            if not earlier_complete or not training:
                folds.append({"competition_id":slug,"season":season,"status":"skipped_noncontiguous_training"})
                continue
            through=max(r["date"] for r in training)
            if through>=min(r["date"] for r in block):
                raise ValueError("chronological leakage")
            role="calibration_seed" if y==SEED else "holdout" if y==HOLDOUT else "development"
            try:
                model=fit_model(training)
                baseline=frequency(training)
                ct=fit_calibrator(prior_oos,False)
                cd=fit_calibrator(prior_oos,True)
                pending=[];new_oos=[]
                for r in block:
                    pred=predict_model(model,r["home"],r["away"],r["date"])
                    p=pred["probabilities"]
                    probs={"frequency":baseline,"poisson_raw":p,
                           "poisson_temperature":calibrate(p,ct["temperature"],ct["draw_bias"]),
                           "poisson_temperature_draw":calibrate(p,cd["temperature"],cd["draw_bias"])}
                    new_oos.append((p,outcome(r)))
                    pending.append({"competition_id":slug,"season":season,"role":role,
                                    "training_through":through,"training_games":len(training),
                                    "probabilities":probs,"unknown_teams":pred.get("unknown_teams",[]),
                                    "result":{k:r[k] for k in ("date","home","away","hg","ag")}})
                folds.append({"competition_id":slug,"season":season,"role":role,"status":"evaluated",
                              "games":len(block),"training_games":len(training),"training_through":through,
                              "calibration_temperature":ct,"calibration_temperature_draw":cd,
                              "unknown_team_games":sum(bool(r["unknown_teams"]) for r in pending),
                              "metrics":summarize(pending)})
                records.extend(pending)
                prior_oos.extend(new_oos)  # after entire season, never mid-fold
            except (ValueError,RuntimeError,OverflowError) as exc:
                folds.append({"competition_id":slug,"season":season,"role":role,
                              "status":"fit_or_prediction_failed","error":str(exc)[:250]})
            training.extend(block)  # known results are available only to later folds
    groups_out={}
    for role in ("development","holdout"):
        selected=[r for r in records if r["role"]==role]
        per_league={slug:summarize([r for r in selected if r["competition_id"]==slug]) for slug in SOURCES}
        groups_out[role]={"games":len(selected),"pooled":summarize(selected),
                          "per_league":{k:v for k,v in per_league.items() if v}}
    return {"kind":"soccer_walkforward_686_v1","odds_used":False,"model_activated":False,
            "evidence_type":"retrospective_not_point_in_time",
            "holdout_season":season_label(HOLDOUT),"brier_definition":"mean over games of sum across H,D,A",
            "training_policy":"expanding complete prior seasons; no within-season refit",
            "calibration_policy":"fixed grid optimized on prior OOS seasons only, seed excluded from aggregate evaluation",
            "folds":folds,"evaluation":groups_out,
            "verdict":"experimentar; no prospective certification or promotion"},records


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--history",default="results/soccer-history-685")
    p.add_argument("--output",default="results/soccer-walkforward-686")
    args=p.parse_args()
    history=Path(args.history)
    manifest=json.loads((history/"manifest.json").read_text())
    rows=[json.loads(line) for line in (history/"candidate_games.jsonl").read_text().splitlines() if line.strip()]
    result,records=evaluate(manifest,rows)
    out=Path(args.output);out.mkdir(parents=True,exist_ok=True)
    (out/"report.json").write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n")
    (out/"forecasts.jsonl").write_text("".join(json.dumps(row,ensure_ascii=False)+"\n" for row in records))
    for r in result["folds"]:
        print(r["competition_id"],r["season"],r["status"],r.get("games",0),r.get("error",""))
    for role,group in result["evaluation"].items():
        print(role,group["games"],json.dumps({k:{m:v[m] for m in ("brier_sum","log_loss","accuracy")} for k,v in group["pooled"].items()}))
    if any(r["status"]=="fit_or_prediction_failed" for r in result["folds"]) or not result["evaluation"]["development"]["games"]:
        raise SystemExit("Backtest incomplete: inspect report artifact")


if __name__=="__main__":
    main()
