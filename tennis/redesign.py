"""Research-only tennis hierarchy/CTL redesign. No production promotion."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import random

from tennis.challenger import _train_rows, forecast, paired_metrics, probability
from tennis.player_elo import _moment, _ratings, INITIAL_RATING, K_FACTOR, MIN_PLAYER_MATCHES
from tennis.retrospective import EMBARGO, week_start
from tennis.surface_catalog import normalize, resolve
from tennis.surface_editions import ROWS, WTA24, WTA27

VERSION = "tennis-hierarchical-ctl-research-v1"
LOGIT_PER_ELO = math.log(10)/400
SURFACE_K = 12
SURFACE_PRIOR = 12
SURFACE_CAP = 160
MIN_SURFACE = 5
CTL_PRIOR = 8
CTL_WINDOW = 180
CTL_HALF_LIFE = 60
CTL_SCALE = 160
MIN_CTL = 5
FIT_YEAR = 2025
DIAGNOSTIC_YEAR = 2026
MIN_FIT = 500
MIN_WTA125 = 250
RIDGE = .02
FEATURES = ("base_logit","surface_delta_logit","ctl_delta_logit","wta125_base_interaction")
FEATURE_SETS = {"base_temperature":(0,),"hierarchical_surface":(0,1),
                "conditional_ctl":(0,2),"joint":(0,1,2),"joint_wta125":(0,1,2,3)}
PRIORS = (1.,0.,0.,0.)
BOUNDS = ((.5,1.5),(0.,2.),(0.,3.),(-.35,.35))

# Derive level evidence only from explicit, year-specific tournament lists.
# The mixed WTA 2026 PDF is not level evidence by itself. No fuzzy matching.
LEVEL_INDEX=defaultdict(set)
for tour,year,name,_,_,src,_ in ROWS:
    if tour=="WTA":
        if "_WTA_125_" in src:
            LEVEL_INDEX[(year,normalize(name))].add("WTA125")
        elif src.endswith("_WTA_Tour") or src in (WTA24,WTA27):
            LEVEL_INDEX[(year,normalize(name))].add("WTA_main")
for year,name in ((2025,"Reto Win Tennis Cali Open"),(2026,"DIRECTV Open Presentado por Compesar")):
    LEVEL_INDEX[(year,normalize(name))].add("WTA125")
# Same event name can appear at two levels: do not guess which edition.
AMBIGUOUS_WTA={(2026,normalize("Jiangxi Open"))}
MAJORS={normalize(x) for x in ("Australian Open","US Open","Roland Garros","French Open","Wimbledon","The Championships, Wimbledon")}
MASTERS={normalize(x) for x in ("BNP Paribas Open","Miami Open presented by Itau","Miami Open",
    "Rolex Monte-Carlo Masters","Mutua Madrid Open","Internazionali BNL d'Italia",
    "Omnium Banque Nationale présenté par Rogers","National Bank Open presented by Rogers",
    "Cincinnati Open","Rolex Shanghai Masters","Rolex Paris Masters")}
SPECIAL={normalize(x) for x in ("Next Gen ATP Finals",)}
# Sources are in the frozen surface registry; unknown remains unknown.
def tournament_level(row, meta):
    if not meta:
        return "unknown"
    name=normalize(row.get("tournament_name"))
    if name in SPECIAL:
        return "special_format"
    if name in MAJORS:
        return "major"
    tour=str(row.get("league") or row.get("competition") or "").upper()
    if tour=="ATP":
        return "ATP_masters1000" if name in MASTERS else "ATP_other_verified"
    if tour=="WTA":
        key=(int(meta["edition"].split("-")[-1]),name)
        levels=LEVEL_INDEX.get(key,set())
        if key not in AMBIGUOUS_WTA and len(levels)==1:
            return next(iter(levels))
    return "unknown"


def bounded(value,limit):
    return max(-limit,min(limit,value))


def sigmoid(z):
    # Coefficients constrained, but stable even with extreme input.
    if z>=0:
        return 1/(1+math.exp(-z))
    ez=math.exp(z)
    return ez/(1+ez)


def train_state(rows, cutoff, metadata_as_of):
    """Replay only preselected eligible rows in the original BASE ordering.

    Surface offset learns the residual against overall Elo plus previous
    surface offsets (not a parallel absolute rating). CTL uses the remaining
    conditional residual, time-decayed, with no current-match outcome.
    """
    ratings={}
    played=Counter()
    offsets=defaultdict(float)
    surface_n=Counter()
    residual=defaultdict(float)
    recent_weight=defaultdict(float)
    recent_n=Counter()

    def adjustment(player,s):
        n=surface_n[(player,s)]
        return offsets[(player,s)]*n/(n+SURFACE_PRIOR)

    for row in rows:
        t=_moment(row["start_utc"])
        if t>=cutoff:
            raise ValueError("training event at or after cutoff")
        a,b=str(row["home_player_id"]),str(row["away_player_id"])
        y=float(str(row["winner_player_id"])==a)
        ra,rb=ratings.get(a,INITIAL_RATING),ratings.get(b,INITIAL_RATING)
        d=ra-rb
        base_error=y-probability(d)
        meta=resolve(row,metadata_as_of)
        if meta and tournament_level(row,meta)!="special_format":
            s=meta["surface"]
            conditional_error=y-probability(d+adjustment(a,s)-adjustment(b,s))
            age=(cutoff-t).total_seconds()/86400
            if 0<=age<=CTL_WINDOW:
                w=2**(-age/CTL_HALF_LIFE)
                for p,sign in ((a,1),(b,-1)):
                    residual[p]+=sign*w*conditional_error
                    recent_weight[p]+=w
                    recent_n[p]+=1
            for p,sign in ((a,1),(b,-1)):
                k=(p,s)
                offsets[k]=bounded(offsets[k]+sign*SURFACE_K*conditional_error,SURFACE_CAP)
                surface_n[k]+=1
        # Immutable BASE replay: all eligible results, original K and ordering.
        ratings[a],ratings[b]=ra+K_FACTOR*base_error,rb-K_FACTOR*base_error
        played[a]+=1
        played[b]+=1
    return {"ratings":ratings,"played":played,"offsets":offsets,"surface_n":surface_n,
            "residual":residual,"recent_weight":recent_weight,"recent_n":recent_n}


def predict_features(game,state,cutoff,metadata_as_of):
    if _moment(game["start_utc"])<=cutoff:
        return None
    a,b=str(game.get("home_player_id") or ""),str(game.get("away_player_id") or "")
    if not a or not b or a==b or min(state["played"][a],state["played"][b])<MIN_PLAYER_MATCHES:
        return None
    d=state["ratings"][a]-state["ratings"][b]
    meta=resolve(game,metadata_as_of)
    level=tournament_level(game,meta)
    base=probability(d)
    out={"base":base,"surface":meta["surface"] if meta else "unknown","level":level,
         "features":None,"status":"insufficient_surface_or_ctl"}
    if level=="special_format":
        out["status"]="special_format_excluded"
        return out
    if not meta:
        out["status"]="unknown_surface"
        return out
    s=meta["surface"]
    sn=state["surface_n"]
    rn=state["recent_n"]
    if min(sn[(a,s)],sn[(b,s)])<MIN_SURFACE or min(rn[a],rn[b])<MIN_CTL:
        return out
    def adj(p):
        n=sn[(p,s)]
        return state["offsets"][(p,s)]*n/(n+SURFACE_PRIOR)
    def ctl(p):
        return bounded(state["residual"][p]/(state["recent_weight"][p]+CTL_PRIOR),.25)
    x=(d*LOGIT_PER_ELO,(adj(a)-adj(b))*LOGIT_PER_ELO,
       CTL_SCALE*(ctl(a)-ctl(b))*LOGIT_PER_ELO,d*LOGIT_PER_ELO if level=="WTA125" else 0.)
    out.update(features=x,status="available")
    return out


def predict(weights,x):
    return sigmoid(sum(w*v for w,v in zip(weights,x)))


def logloss(p,y):
    return -math.log(max(1e-15,p if y else 1-p))


def fit(samples,active):
    """Deterministic constrained ridge logistic fit on 2025 only.

    Symmetry: no free intercept; interaction only alters strength, not side.
    Prior weights are BASE=1, other components=0. No hyperparameter search
    on 2026. Refuse deficient fit cohorts and mislabeled years.
    """
    if any(s["year"]!=FIT_YEAR for s in samples):
        raise ValueError("fit must not receive diagnostic-year outcomes")
    if len(samples)<MIN_FIT:
        return None
    if 3 in active and (sum(s["level"]=="WTA125" for s in samples)<MIN_WTA125
                       or sum(s["level"] in ("WTA_main","major") for s in samples)<MIN_WTA125):
        return None
    w=list(PRIORS)
    def loss(weights):
        data=sum(logloss(predict(weights,s["features"]),s["y"]) for s in samples)/len(samples)
        return data+RIDGE*sum((weights[i]-PRIORS[i])**2 for i in active)
    best=loss(w)
    for step in (.25,.125,.0625,.03125):
        for _ in range(16):
            changed=False
            for i in active:
                options=[]
                for sign in (-1,1):
                    new=w.copy()
                    lo,hi=BOUNDS[i]
                    new[i]=max(lo,min(hi,w[i]+sign*step))
                    val=loss(new)
                    options.append((val,new))
                val,new=min(options,key=lambda item:item[0])
                if val<best-1e-12:
                    w,best=new,val
                    changed=True
            if not changed:
                break
    return {"weights":w,"fit_n":len(samples),"fit_year":FIT_YEAR,
            "penalized_training_log_loss":best,"ridge":RIDGE,"active_features":[FEATURES[i] for i in active]}


def favorite_bins(items):
    result=[]
    for lo,hi in ((.5,.6),(.6,.7),(.7,.8),(.8,.9),(.9,1.000001)):
        group=[(max(p,1-p),y if p>=.5 else 1-y) for p,y in items
               if lo<=max(p,1-p)<hi]
        if group:
            mean=sum(p for p,_ in group)/len(group)
            actual=sum(y for _,y in group)/len(group)
            result.append({"range":[lo,min(hi,1.)],"n":len(group),"mean_probability":mean,
                           "observed_win_rate":actual,"overconfidence_gap":mean-actual})
    return result


def paired_interval(samples, predictions, repetitions=500):
    """Weekly block bootstrap: diagnostic uncertainty, not independent test."""
    by_week=defaultdict(lambda:[0.,0.,0])
    for s,p in zip(samples,predictions):
        b,y=s["base"],s["y"]
        block=by_week[s["week"]]
        block[0]+=(p-y)**2-(b-y)**2
        block[1]+=logloss(p,y)-logloss(b,y)
        block[2]+=1
    blocks=list(by_week.values())
    if len(blocks)<10:
        return None
    rng=random.Random(677)
    draws=[[],[]]
    for _ in range(repetitions):
        selected=[rng.choice(blocks) for _ in blocks]
        n=sum(x[2] for x in selected)
        for i in (0,1):
            draws[i].append(sum(x[i] for x in selected)/n)
    def bounds(seq):
        seq.sort()
        return [seq[int(.025*len(seq))],seq[min(len(seq)-1,int(.975*len(seq)))]]
    return {"weeks":len(blocks),"replicates":repetitions,
            "delta_brier_95":bounds(draws[0]),"delta_log_loss_95":bounds(draws[1])}


def summarize(samples, predictions, *, intervals=False):
    pair=paired_metrics([(s["base"],p,s["y"]) for s,p in zip(samples,predictions)])
    if not samples:
        return pair
    pair.update(delta_brier=pair["candidate"]["brier"]-pair["base"]["brier"],
                delta_log_loss=pair["candidate"]["log_loss"]-pair["base"]["log_loss"],
                favorite_bins={"base":favorite_bins([(s["base"],s["y"]) for s in samples]),
                               "candidate":favorite_bins([(p,s["y"]) for s,p in zip(samples,predictions)])})
    if intervals:
        pair["weekly_bootstrap"]=paired_interval(samples,predictions)
    return pair


def collect(history,tour,snapshot_at):
    """The same weekly cutoff and 48h embargo as PR 676, fixed by period."""
    rows=_ratings(history,tour,snapshot_at)[0]
    stamped=[(_moment(r["start_utc"]),r) for r in rows]
    by_week=defaultdict(list)
    for t,r in stamped:
        if t.year in (FIT_YEAR,DIAGNOSTIC_YEAR):
            by_week[week_start(t)].append((t,r))
    records=[]
    coverage=defaultdict(Counter)
    for cutoff,games in sorted(by_week.items()):
        training=[r for t,r in stamped if t<cutoff-EMBARGO]
        state=train_state(training,cutoff,snapshot_at)
        legacy=_train_rows(training,cutoff,snapshot_at)
        for t,r in games:
            p=predict_features(r,state,cutoff,snapshot_at)
            old=forecast(r,legacy,cutoff,metadata_as_of=snapshot_at)["probabilities"]
            if p is None:
                if old["base"] is not None:
                    raise ValueError("BASE eligibility mismatch")
                continue
            if old["base"] is None or abs(p["base"]-old["base"])>1e-12:
                raise ValueError("BASE probability mismatch")
            coverage[t.year]["eligible_base"]+=1
            coverage[t.year][p["status"]]+=1
            if p["features"] is None or old["combined"] is None:
                continue
            coverage[t.year]["common"]+=1
            records.append({**p,"legacy":old["combined"],"year":t.year,"week":cutoff.isoformat(),
                            "y":int(str(r["winner_player_id"])==str(r["home_player_id"]))})
    return records,{str(k):dict(v) for k,v in coverage.items()}


def feature_correlations(samples):
    """Expose redundant feature signal, not causal or independent evidence."""
    if len(samples)<2:
        return None
    columns=list(zip(*(s["features"][:3] for s in samples)))
    means=[sum(c)/len(c) for c in columns]
    centered=[[x-mean for x in c] for c,mean in zip(columns,means)]
    result={}
    for i,first in enumerate(centered):
        for j in range(i+1,len(centered)):
            second=centered[j]
            den=math.sqrt(sum(x*x for x in first)*sum(x*x for x in second))
            result[f"{FEATURES[i]}__{FEATURES[j]}"]=sum(x*y for x,y in zip(first,second))/den if den else None
    return result


def report(history,snapshot_at):
    tours={}
    for tour in ("ATP","WTA"):
        records,coverage=collect(history,tour,snapshot_at)
        fit_rows=[s for s in records if s["year"]==FIT_YEAR]
        diagnostic=[s for s in records if s["year"]==DIAGNOSTIC_YEAR]
        configs={name:fit(fit_rows,cols) for name,cols in FEATURE_SETS.items()
                 if name!="joint_wta125" or tour=="WTA"}
        candidates={"legacy_v2":[s["legacy"] for s in diagnostic]}
        for name,config in configs.items():
            if config is not None:
                candidates[name]=[predict(config["weights"],s["features"]) for s in diagnostic]
        metrics={name:summarize(diagnostic,p,intervals=True) for name,p in candidates.items()}
        segments={}
        for kind in ("level","surface"):
            segment={}
            for value in sorted({s[kind] for s in diagnostic}):
                indices=[i for i,s in enumerate(diagnostic) if s[kind]==value]
                segment[value]={name:summarize([diagnostic[i] for i in indices],[p[i] for i in indices])
                                for name,p in candidates.items()}
            segments[kind]=segment
        tours[tour]={"coverage":coverage,"fit_count":len(fit_rows),"diagnostic_count":len(diagnostic),
                     "fit_configs":configs,"common_2026":metrics,"segments_2026":segments,
                     "feature_correlations_2025":feature_correlations(fit_rows),
                     "feature_correlations_2026":feature_correlations(diagnostic)}
    root=Path(__file__).parent
    digest=hashlib.sha256(b"".join((root/f).read_bytes() for f in
        ("redesign.py","player_elo.py","challenger.py","surface_catalog.py","surface_editions.py","retrospective.py"))).hexdigest()
    return {"model_version":VERSION,"code_sha256":digest,"snapshot_at_utc":snapshot_at.isoformat(),
            "evaluation_type":"retrospective_model_development_diagnostic",
            "warmup_year":2024,"fit_year":FIT_YEAR,"diagnostic_year":DIAGNOSTIC_YEAR,
            "diagnostic_independent_holdout":False,"point_in_time_verified":False,
            "prospective":False,"automatic_promotion":False,"odds_used":False,
            "selection":None,"prospective_config_status":"not_frozen_not_deployed",
            "limitations":"2026 previously examined in PR676; historical availability not verified; 48h proxy; weekly frozen; common complete-data cohort; WTA125 identification partial; no parameter tuning on 2026 by this job",
            "tours":tours}


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history",required=True,type=Path)
    parser.add_argument("--output",required=True,type=Path)
    args=parser.parse_args()
    raw=args.history.read_bytes()
    result=report(json.loads(raw),datetime.now(timezone.utc))
    result["history_sha256"]=hashlib.sha256(raw).hexdigest()
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    print(json.dumps({t:{"coverage":x["coverage"],"fit_count":x["fit_count"],"diagnostic_count":x["diagnostic_count"],
                        "delta_brier":{k:v.get("delta_brier") for k,v in x["common_2026"].items()}}
                      for t,x in result["tours"].items()}))


if __name__=="__main__":
    main()
