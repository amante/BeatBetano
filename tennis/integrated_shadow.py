"""Frozen tennis BASE calibration and integrated experimental shadow (PR 681).

Official BASE and legacy shadow are immutable. No odds, no automatic promotion.
A technical source without separately approved exact-ID evidence is withheld.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
from tennis.player_elo import _ratings, _moment, _tour, MIN_PLAYER_MATCHES
from tennis.challenger import probability
from tennis.redesign import (train_state, predict_features, predict, summarize, fit, FEATURE_SETS,
                             LOGIT_PER_ELO, SPECIAL, FIT_YEAR, DIAGNOSTIC_YEAR)
from tennis.retrospective import week_start, EMBARGO
from tennis.surface_catalog import normalize, resolve
from tennis.technical_level import TASState

ROOT=Path(__file__).parent
CONFIG_PATH=ROOT/"integrated_config_681.json"
VARIANTS=("base_calibrated","hierarchical","tas_only","integrated_available")
VERSION="tennis-681-frozen-shadow-v1"


def read_config():
    raw=CONFIG_PATH.read_bytes()
    c=json.loads(raw)
    if c["version"]!=VERSION or c["fit_year"]!=2025 or c["odds_used"] is not False or c["automatic_promotion"] is not False:
        raise ValueError("invalid frozen configuration")
    for t in ("ATP","WTA"):
        v=c["tours"][t];w=v["hierarchical_weights"]
        if len(w)!=4 or w[2]!=0 or w[3]!=0 or not .5<=w[0]<=1.5 or not 0<=w[1]<=2:
            raise ValueError("unexpected frozen model weights")
        if not .5<=v["base_temperature"]<=1.5:
            raise ValueError("invalid temperature")
    if c["technical_permission_and_identity_gate"]!="not_authorized_for_runtime":
        raise ValueError("technical source has not been approved")
    return c,hashlib.sha256(raw).hexdigest()


def code_digest():
    files=("integrated_shadow.py","redesign.py","technical_level.py","player_elo.py","challenger.py",
           "scoreboard.py","surface_catalog.py","surface_editions.py","technical_evidence.py","retrospective.py")
    return hashlib.sha256(b"".join((ROOT/f).read_bytes() for f in files)).hexdigest()


def state_for(rows,cutoff,metadata_as_of):
    s=train_state(rows,cutoff,metadata_as_of)
    tas=TASState()
    for r in rows:
        tas.add(r,metadata_as_of)
    return s,tas


def predict_one(game,state,cutoff,metadata_as_of,config):
    """Compute mutually comparable variants from one cutoff and one BASE replay.

    The fitted temperature is from the complete surface/CTL cohort in 2025.
    Do not extrapolate calibration to out-of-cohort fixtures. TAS can be
    available without that cohort, but remains a separate uncalibrated variant.
    """
    out={"version":VERSION,"status":"base_unavailable","official":False,"automatic_promotion":False,
         "odds_used":False,"probabilities":{k:None for k in ("base",*VARIANTS,"technical_only","full_integrated")},
         "components":{"technical_ctl":"withheld_permission_identity_or_point_in_time_evidence",
                       "conditional_ctl_weight":0.0,"surface":"unavailable","tas":"unavailable"},
         "calibration":{"fit_year":2025,"scope":"common_surface_ctl_cohort","independent_validated":False}}
    tour=_tour(game)
    a,b=str(game.get("home_player_id") or ""),str(game.get("away_player_id") or "")
    if tour not in ("ATP","WTA") or not a or not b or a==b or _moment(game["start_utc"])<=cutoff:
        return out
    s,tas=state
    if min(s["played"][a],s["played"][b])<MIN_PLAYER_MATCHES:
        return out
    d=s["ratings"][a]-s["ratings"][b]
    p=out["probabilities"]
    p["base"]=probability(d)
    if normalize(game.get("tournament_name")) in SPECIAL:
        out["status"]="special_format_excluded"
        return out
    features=predict_features(game,s,cutoff,metadata_as_of)
    td,delta,ns=tas.predict(game)
    if td is None or abs(td-d)>1e-9:
        raise ValueError("TAS BASE divergence")
    out["tas_prior_matches"]=list(ns)
    out["tas_delta_elo"]=delta
    if delta is not None:
        p["tas_only"]=probability(d+config["tas_scale"]*delta)
        out["components"]["tas"]="available_hypothesis"
    if not features or features["features"] is None:
        out["status"]="outside_frozen_calibration_cohort"
        out["surface"]=features["surface"] if features else "unknown"
        return out
    x=features["features"];w=config["tours"][tour]["hierarchical_weights"]
    t=config["tours"][tour]["base_temperature"]
    p["base_calibrated"]=predict((t,0,0,0),x)
    p["hierarchical"]=predict(w,x)
    out["surface"]=features["surface"];out["level"]=features["level"]
    out["components"]["surface"]="available"
    out["surface_delta_logit"]=x[1]*w[1]
    out["conditional_ctl_delta_logit"]=0.0
    # Add TAS only once to the calibrated hierarchical logit. No technical
    # probability is invented: integrated_available is explicitly partial.
    logit=sum(v*u for v,u in zip(w,x))
    if delta is not None:
        logit+=config["tas_scale"]*LOGIT_PER_ELO*delta
    from tennis.redesign import sigmoid
    p["integrated_available"]=sigmoid(logit)
    out["status"]="partial_integrated_tas_available" if delta is not None else "partial_integrated_core_only"
    out["components_applied"]=["base_temperature","hierarchical_surface"]+(["tas"] if delta is not None else [])
    return out


def attach(source,games,history,as_of_utc):
    """Add a frozen research field, leaving existing BASE and shadow intact."""
    config,csha=read_config()
    cutoff=_moment(as_of_utc)
    by_tour={t:_ratings(history,t,cutoff)[0] for t in ("ATP","WTA")}
    states={t:state_for(r,cutoff,cutoff) for t,r in by_tour.items()}
    fixtures={str(g["id"]):g for g in games}
    codesha=code_digest()
    summary={"version":VERSION,"config_sha256":csha,"code_sha256":codesha,
             "as_of_utc":as_of_utc,"official":False,"automatic_promotion":False,
             "odds_used":False,"technical_status":"not_authorized_for_runtime",
             "base_scope":config["base_calibration_scope"],
             "training_data_sha256":source["model_provenance"]["training_data_sha256"],
             "training_matches":{t:len(r) for t,r in by_tour.items()}}
    coverage=Counter()
    for e in source["events"]:
        game=fixtures[str(e["event_id"])]
        tour=_tour(game)
        if "elo_p_home" not in e or tour not in states:
            out={"version":VERSION,"status":"base_unavailable","probabilities":{}}
        else:
            out=predict_one(game,states[tour],cutoff,cutoff,config)
            if out["probabilities"]["base"] is None or abs(e["elo_p_home"]-out["probabilities"]["base"])>1e-6:
                raise ValueError("frozen shadow BASE divergence")
        out.update(config_sha256=csha,code_sha256=codesha,as_of_utc=as_of_utc,
                   training_data_sha256=summary["training_data_sha256"])
        e["integrated_tennis_shadow"]=out
        coverage[out["status"]]+=1
    summary["coverage"]=dict(coverage)
    source["tennis_integrated_shadow"]=summary
    return source


def retrospective(history,snapshot):
    """Same weekly 48h proxy as PR677. Diagnostic 2026 is NOT independent."""
    config,csha=read_config()
    result={}
    for tour in ("ATP","WTA"):
        rows=_ratings(history,tour,snapshot)[0]
        stamped=[(_moment(r["start_utc"]),r) for r in rows]
        by_week=defaultdict(list)
        for t,r in stamped:
            if t.year==DIAGNOSTIC_YEAR:
                by_week[week_start(t)].append(r)
        groups=defaultdict(list)
        all_base=0;status=Counter()
        for cutoff,games in sorted(by_week.items()):
            training=[r for t,r in stamped if t<cutoff-EMBARGO]
            state=state_for(training,cutoff,snapshot)
            for r in games:
                pred=predict_one(r,state,cutoff,snapshot,config)
                p=pred["probabilities"]
                if p["base"] is None:continue
                all_base+=1;status[pred["status"]]+=1
                rec={"base":p["base"],"week":cutoff.isoformat(),
                     "y":int(str(r["winner_player_id"])==str(r["home_player_id"])),
                     "probabilities":p}
                for variant in VARIANTS:
                    if p[variant] is not None:groups[variant].append(rec)
                if all(p[x] is not None for x in ("base_calibrated","hierarchical","integrated_available","tas_only")):
                    groups["tas_common"].append(rec)
        result[tour]={"base_eligible":all_base,"coverage":dict(status),
                      "paired":{k:summarize(groups[k],[x["probabilities"][k] for x in groups[k]],intervals=True) for k in VARIANTS},
                      "tas_common":{k:summarize(groups["tas_common"],[x["probabilities"][k] for x in groups["tas_common"]],intervals=True) for k in VARIANTS},
                      "technical_full_n":0}
    return {"version":VERSION,"config_sha256":csha,"fit_year":2025,"diagnostic_year":2026,
            "point_in_time_verified":False,"prospective":False,"independent_holdout":False,
            "odds_used":False,"automatic_promotion":False,"results":result,
            "reason":"Backfilled evidence plus 48h start proxy. 2026 previously examined. Weekly cutoff limits TAS coverage.",
            "verdict":"experiment_only"}


def main():
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument("--history",default="frontend/data/history.json")
    p.add_argument("--output",default="results/tennis-integrated-681.json")
    args=p.parse_args()
    raw=Path(args.history).read_bytes()
    report=retrospective(json.loads(raw),datetime.now(timezone.utc))
    report["history_sha256"]=hashlib.sha256(raw).hexdigest()
    destination=Path(args.output);destination.parent.mkdir(parents=True,exist_ok=True)
    destination.write_text(json.dumps(report,indent=2,allow_nan=False)+"\n")
    print(json.dumps({t:{"base_eligible":r["base_eligible"],"coverage":r["coverage"],
                        "paired":{k:{"n":v["n"],"delta_brier":v.get("delta_brier"),"delta_log_loss":v.get("delta_log_loss")} for k,v in r["paired"].items()}}
                      for t,r in report["results"].items()}))

if __name__=="__main__":main()
