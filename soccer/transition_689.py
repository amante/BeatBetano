"""Chronological alternative priors for English division changes, research only."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

from soccer.history_684 import SEASONS
from soccer.identity_688 import ENGLAND,normalize_history,effects,replace_effects,compare
from soccer.poisson import fit,predict
from soccer.walkforward_686 import season_label

MIN_ARRIVALS=4
PRIOR_STRENGTH=8
METHODS=("neutral","retention_decay","arrival_prior")


def arrival_prior(models,source,target,y):
    values=[]
    for year in SEASONS:
        if year+1>=y:continue
        a=models.get((source,year));b=models.get((target,year+1));old=models.get((target,year))
        if not a or not b or not old:continue
        for team in sorted((set(a["teams"])&set(b["teams"]))-set(old["teams"])):
            values.append((year+1,effects(b,team)))
    if len(values)<MIN_ARRIVALS:return None
    n=len(values)
    return {"n":n,"latest_destination_year":max(x[0] for x in values),
            "attack":sum(x[1][0] for x in values)/(n+PRIOR_STRENGTH),
            "defence":sum(x[1][1] for x in values)/(n+PRIOR_STRENGTH)}


def effects_for(method,baseline,entrants,prior):
    result={}
    for t in entrants:
        a,d=effects(baseline,t) if t in baseline["teams"] else (0.,0.)
        if method=="neutral":result[t]=(0.,0.)
        elif method=="retention_decay":result[t]=(.5*a,.5*d)
        elif method=="arrival_prior":
            if prior is None:raise ValueError("insufficient earlier arrivals")
            if t in baseline["teams"]:result[t]=(.5*a+.5*prior["attack"],.5*d+.5*prior["defence"])
            else:result[t]=(prior["attack"],prior["defence"])
        else:raise ValueError("unknown method")
    return result


def research(rows,fit_model=fit,predict_model=predict):
    groups=defaultdict(list)
    for r in rows:groups[r["competition_id"],r["season"]].append(r)
    models={};folds=[];pooled={k:{"rows":[],"base":[],"candidate":{m:[] for m in METHODS}} for k in ("development","diagnostic_2025_26")}
    for y in SEASONS:
        if y>=2023:
            for slug in ENGLAND:
                other=next(t for t in ENGLAND if t!=slug)
                source=models.get((other,y-1));target=models.get((slug,y-1))
                prior=arrival_prior(models,other,slug,y)
                training=[r for year in SEASONS if year<y for r in groups[slug,season_label(year)]]
                testing=groups[slug,season_label(y)]
                if not source or not target or not prior or not training or not testing:
                    folds.append({"competition_id":slug,"season":season_label(y),"status":"insufficient_prior"});continue
                if max(r["date"] for r in training)>=min(r["date"] for r in testing):
                    raise ValueError("chronological leakage")
                base=fit_model(training)
                entrants=set(source["teams"])-set(target["teams"])
                affected=[r for r in testing if r["home"] in entrants or r["away"] in entrants]
                ps=[predict_model(base,r["home"],r["away"],r["date"])["probabilities"] for r in affected]
                comparisons={}
                pool=pooled["diagnostic_2025_26" if y==2025 else "development"]
                pool["rows"].extend(affected);pool["base"].extend(ps)
                for method in METHODS:
                    candidate=replace_effects(base,effects_for(method,base,entrants,prior))
                    qs=[predict_model(candidate,r["home"],r["away"],r["date"])["probabilities"] for r in affected]
                    comparisons[method]=compare(ps,qs,affected)
                    pool["candidate"][method].extend(qs)
                folds.append({"competition_id":slug,"season":season_label(y),"status":"evaluated",
                              "prior":prior,"comparisons":comparisons,"games":len(affected)})
        # Destination-year model is added only after evaluation.
        for slug in ENGLAND:
            block=groups[slug,season_label(y)]
            if block:models[slug,y]=fit_model(block)
    return {"folds":folds,"pooled":{k:{m:compare(v["base"],v["candidate"].get(m,[]),v["rows"])
                                      for m in METHODS} if v["rows"] else {} for k,v in pooled.items()},
            "verdict":"experiment_only","odds_used":False,"automatic_promotion":False,
            "note":"2025/26 previously inspected in PR688, hence diagnostic not independent for method selection. No cross-league rating transfer or runtime activation."}


def main():
    p=argparse.ArgumentParser();p.add_argument("--history",default="results/soccer-history-685")
    p.add_argument("--output",default="results/soccer-transition-689.json")
    a=p.parse_args();root=Path(a.history)
    manifest=json.loads((root/"manifest.json").read_text())
    rows=[json.loads(line) for line in (root/"candidate_games.jsonl").read_text().splitlines() if line.strip()]
    clean,_=normalize_history(manifest,rows)
    result=research(clean)
    dest=Path(a.output);dest.parent.mkdir(parents=True,exist_ok=True);dest.write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result["pooled"]))


if __name__=="__main__":main()
