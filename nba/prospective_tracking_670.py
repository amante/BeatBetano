"""Immutable paired NBA evaluation, separate from operational predictions.

First eligible issue per fixture; no odds; independently collected final outcomes.
The experimental intercept recalibrator is an out-of-sample replay, never a
production forecast. No legacy forecast is re-stamped or retroactively filled.
"""
import argparse
import hashlib
import json
import math
import re
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from prospective import utc
from calibration_validation import wilson, paired_bootstrap

VERSION = "nba_forward_tracking_670_v1"
MIN_TRAIN = 100
MIN_EVENT_PRIOR = 30
EPS = 1e-6
EVENTS = ("home_plus20","away_plus20","either_plus20","both_plus20",
          "home_ml_and_home_plus20","away_ml_and_away_plus20")
NY = ZoneInfo("America/New_York")
CHILE = ZoneInfo("America/Santiago")


def digest(body):
    return hashlib.sha256(json.dumps(body,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()


def seal(body):
    return {**body,"content_sha256":digest(body)}


def verify(document):
    if document.get("content_sha256") != digest({k:v for k,v in document.items() if k!="content_sha256"}):
        raise ValueError("Archive digest mismatch")


def probability(p):
    if type(p) not in (int,float) or not math.isfinite(p) or not 0<=p<=1:
        raise ValueError("Invalid probability")
    return p


def clock():
    return datetime.now(timezone.utc).isoformat()


def fixture_identity(row):
    return (str(row["game_id"]),row["home_team"],row["away_team"],utc(row["tipoff_utc"]))


def joint_probabilities(joint, row, issued_at):
    if not joint or joint.get("status")!="synthetic_research_only":
        return None
    if (joint.get("method")!="synthetic_max_entropy_joint_score_path_669_v1"
        or joint.get("calibrated") is not False or joint.get("production_approved") is not False
        or joint.get("no_odds_input") is not True or joint.get("model_probability_input") is not False
        or joint.get("includes_overtime") is not True or str(joint.get("game_id"))!=str(row["game_id"])
        or utc(joint["tipoff_utc"])!=utc(row["tipoff_utc"])
        or not utc(joint["input_snapshot_at_utc"])<=utc(joint["computed_at_utc"])<=utc(issued_at)):
        raise ValueError("Invalid joint-score provenance")
    p={k:probability(joint["probabilities"][k]) for k in ("home_ml","away_ml",*EVENTS)}
    if (not math.isclose(p["home_ml"]+p["away_ml"],1,abs_tol=1e-10)
        or not math.isclose(p["home_plus20"]+p["away_plus20"]-p["both_plus20"],p["either_plus20"],abs_tol=1e-10)
        or p["both_plus20"]>min(p["home_plus20"],p["away_plus20"])+1e-10
        or any(p[f"{s}_ml_and_{s}_plus20"]>min(p[f"{s}_ml"],p[f"{s}_plus20"])+1e-10 for s in ("home","away"))):
        raise ValueError("Incoherent joint score probabilities")
    return p


def issue(snapshot, publication, issued_at):
    """Create a sealed issue record only for games still pretip at assembly."""
    verify(snapshot)
    if publication["snapshot_sha256"]!=snapshot["content_sha256"]:
        raise ValueError("Publication snapshot mismatch")
    if utc(issued_at)<utc(snapshot["created_at_utc"]):
        raise ValueError("Publication predates freeze")
    frozen={str(r["game_id"]):r for r in snapshot["predictions"]}
    visible={str(r["game_id"]):r for r in publication["predictions"]}
    if len(visible)!=len(publication["predictions"]) or set(frozen)!=set(visible):
        raise ValueError("Publication slate mismatch")
    rows=[]
    for gid, row in frozen.items():
        if utc(issued_at)>=utc(row["tipoff_utc"]):
            continue
        actual=visible[gid]
        trace=publication["probability_traces"][gid]
        if fixture_identity(actual)!=fixture_identity(row):
            raise ValueError("Publication fixture mismatch")
        base=probability(row["hybrid_p_home"])
        if actual["statistical_baseline_p_home"]!=base or trace["baseline"]["home_probability"]!=base:
            raise ValueError("Publication BASE mismatch")
        candidate=probability(trace["research_candidate"]["home_probability"])
        applied=[s["stage"] for s in trace["stages"] if s.get("applied") is True]
        joint=actual.get("joint_score_research")
        if joint and joint.get("input_snapshot_at_utc")!=snapshot["created_at_utc"]:
            raise ValueError("Joint-score freeze mismatch")
        if joint!=trace.get("joint_score_research"):
            raise ValueError("Joint-score trace mismatch")
        rows.append({**{k:row[k] for k in ("game_id","home_team","away_team","tipoff_utc")},
                     "base":base,"sporting":candidate,"sporting_stages":applied,
                     "joint":joint_probabilities(joint,row,issued_at),
                     "joint_status":joint.get("status") if joint else "not_available",
                     "issue_at_utc":issued_at})
    return seal({"kind":VERSION,"run_id":str(publication["run_id"]),
                 "snapshot_sha256":snapshot["content_sha256"],"issued_at_utc":issued_at,
                 "no_odds_input":True,"production_approved":False,"games":rows})


def load_cohort(predictions, traces, as_of):
    """Use earliest eligible *issued* record, regardless of outcomes/coverage."""
    choices=defaultdict(list)
    rejected=[]
    legacy=0
    for path in sorted(traces.glob("run-*.json")):
        try:
            publication=json.loads(path.read_text())
            rec=publication.get("tracking_issue_670")
            if rec is None:
                legacy+=1
                continue
            verify(rec)
            if rec["kind"]!=VERSION or utc(rec["issued_at_utc"])>utc(as_of):
                raise ValueError("Wrong version or future issue")
            snapshot=json.loads((predictions/path.name).read_text())
            if rec!=issue(snapshot,publication,rec["issued_at_utc"]):
                raise ValueError("Issue record does not replay")
            for row in rec["games"]:
                choices[str(row["game_id"])].append({**row,"run_id":rec["run_id"],"snapshot_sha256":rec["snapshot_sha256"]})
        except (ValueError,KeyError,TypeError,OSError) as exc:
            rejected.append({"file":path.name,"reason":str(exc)[:180]})
    cohort={}
    for gid, rows in choices.items():
        if len({fixture_identity(r) for r in rows})!=1:
            rejected.append({"game_id":gid,"reason":"conflicting_fixture_identity"})
            continue
        ordered=sorted(rows,key=lambda r:(utc(r["issue_at_utc"]),r["run_id"]))
        cohort[gid]=ordered[0]
    return cohort,{"legacy_archives_excluded":legacy,"rejected":rejected,
                   "repeat_issues_excluded":sum(max(0,len(r)-1) for r in choices.values())}


def load_outcomes(directory, as_of):
    results={}
    paths={}
    conflicts=set()
    for f in sorted(directory.glob("run-*.json")):
        packet=json.loads(f.read_text())
        verify(packet)
        if packet["kind"]!=VERSION or utc(packet["observed_at_utc"])>utc(as_of):
            continue
        conflicts.update(str(gid) for gid in packet.get("conflicting_result_ids",[]))
        for row in packet["outcomes"]:
            gid=str(row["game_id"])
            old=results.get(gid)
            if old:
                keys=("game_id","home_team","away_team","tipoff_utc","home_points","away_points","season")
                if any(old[k]!=row[k] for k in keys):
                    conflicts.add(gid)
            if old is None or utc(row["observed_at_utc"])<utc(old["observed_at_utc"]):
                results[gid]=row
        for row in packet["paths"]:
            gid=str(row["game_id"])
            old=paths.get(gid)
            if old and any(old[k]!=row[k] for k in ("home_team","away_team","tipoff_utc","home_points","away_points","home_plus20","away_plus20")):
                conflicts.add(gid)
            paths.setdefault(gid,row)
    for gid in conflicts:
        results.pop(gid,None)
        paths.pop(gid,None)
    return results,paths,conflicts


def collect(cohort, results, paths, conflicts, as_of, fetch=None, capture_path=None):
    from current_feed import fetch_day
    if fetch is None:
        import requests
        session=requests.Session()
        fetch=lambda day,now:fetch_day(day,now,session=session)
    if capture_path is None:
        from plus20_trajectory import collect as collect_path
        def capture_path(row, final):
            snapshot={"predictions":[row]}
            settled={"games":[{"game_id":row["game_id"],"outcome_home":int(final["home_points"]>final["away_points"])}]}
            return collect_path(snapshot,settled,strict=True)["games"]
    pending=[r for gid,r in cohort.items() if gid not in results and gid not in conflicts and utc(r["tipoff_utc"])<utc(as_of)]
    dates=sorted({(utc(r["tipoff_utc"]).astimezone(NY).date()+timedelta(days=d)).isoformat()
                  for r in pending for d in (-1,0,1)},reverse=True)
    new={};new_paths=[];errors=[]
    for day in dates[:10]:
        try:
            payload=fetch(day,as_of)
            observed=clock()
            for row in payload["completed_games"]:
                gid=str(row["game_id"])
                if gid not in cohort or gid in results or gid in conflicts or utc(row["tipoff_utc"])>=utc(observed):
                    continue
                if fixture_identity(row)!=fixture_identity(cohort[gid]):
                    errors.append({"game_id":gid,"reason":"scoreboard_identity_mismatch"})
                    continue
                if (type(row["home_points"]) is not int or type(row["away_points"]) is not int
                    or min(row["home_points"],row["away_points"])<0 or row["home_points"]==row["away_points"]):
                    continue
                if gid in new and any(new[gid][k]!=row[k] for k in ("home_points","away_points","season")):
                    conflicts.add(gid);new.pop(gid)
                    errors.append({"game_id":gid,"reason":"conflicting_scoreboard_results"})
                    continue
                new.setdefault(gid,{**row,"observed_at_utc":observed})
        except Exception as exc:
            errors.append({"league_date":day,"reason":str(exc)[:180]})
    finals={**results,**new}
    # Bound work and retry unavailable paths on subsequent days, not settled ML.
    requested=sorted((r for gid,r in cohort.items() if gid in finals and gid not in paths and gid not in conflicts and r["joint"] is not None),
                     key=lambda r:(utc(r["tipoff_utc"]),str(r["game_id"])),reverse=True)
    for row in requested[:24]:
        gid=str(row["game_id"]);final=finals[gid]
        try:
            verified=capture_path(row,final)
            if len(verified)!=1:raise ValueError("PBP unavailable")
            v=verified[0]
            if (v["play_by_play_status"]!="verified_against_settled_score" or fixture_identity(v)!=fixture_identity(row)
                or v["final_score"]!={"home":final["home_points"],"away":final["away_points"]}):
                raise ValueError("Score-path identity or final score mismatch")
            if not re.fullmatch(r"[0-9a-f]{64}", str(v.get("source_sha256",""))):
                raise ValueError("Invalid score path source digest")
            new_paths.append({**{k:final[k] for k in ("game_id","home_team","away_team","tipoff_utc","home_points","away_points")},
                              "home_plus20":v["max_home_lead"]["points"]>=20,
                              "away_plus20":v["max_away_lead"]["points"]>=20,
                              "source_sha256":v["source_sha256"],"observed_at_utc":clock()})
        except Exception as exc:
            errors.append({"game_id":gid,"reason":str(exc)[:180]})
    return seal({"kind":VERSION,"observed_at_utc":clock(),"outcomes":list(new.values()),"paths":new_paths,
                 "errors":errors,"conflicting_result_ids":sorted(conflicts),"deferred_scoreboard_dates":max(0,len(dates)-10),
                 "deferred_paths":max(0,len(requested)-24)})


def clip(p):
    return min(1-EPS,max(EPS,p))


def metrics(pairs):
    if not pairs:return {"n":0,"brier":None,"log_loss":None,"reliability_bins":[]}
    for p,y in pairs:
        probability(p)
        if type(y) is not int or y not in (0,1):raise ValueError("Binary target required")
    n=len(pairs);bins=[]
    for i in range(10):
        group=[(p,y) for p,y in pairs if min(int(10*p),9)==i]
        k=len(group);wins=sum(y for _,y in group)
        bins.append({"lower":i/10,"upper":(i+1)/10,"n":k,
                     "mean_forecast":sum(p for p,_ in group)/k if k else None,
                     "observed_rate":wins/k if k else None,"observed_rate_wilson95":wilson(wins,k)})
    return {"n":n,"brier":sum((p-y)**2 for p,y in pairs)/n,
            "log_loss":-sum(y*math.log(clip(p))+(1-y)*math.log1p(-clip(p)) for p,y in pairs)/n,
            "accuracy":sum(int(p>=.5)==y for p,y in pairs)/n,
            "mean_forecast":sum(p for p,_ in pairs)/n,"observed_rate":sum(y for _,y in pairs)/n,
            "reliability_bins":bins}


def compare(rows, field):
    pairs=[r for r in rows if r[field] is not None]
    a=metrics([(r["base"],r["y"]) for r in pairs])
    b=metrics([(r[field],r["y"]) for r in pairs])
    uncertainty=None
    weeks={(r["season"],datetime.fromisoformat(r["league_date"]).date().isocalendar()[:2]) for r in pairs}
    if len(weeks)>=4:
        uncertainty=paired_bootstrap([{"season":r["season"],"league_date":r["league_date"],
                                       "elo":clip(r["base"]),"challenger":clip(r[field]),"y":r["y"]} for r in pairs],repetitions=1000)
        for metric in ("brier","log_loss"):
            uncertainty[metric]["gain_base_minus_candidate"]=uncertainty[metric].pop("gain_elo_minus_challenger")
    return {"paired_games":len(pairs),"base":a,"candidate":b,
            "candidate_minus_base_brier":b["brier"]-a["brier"] if pairs else None,
            "candidate_minus_base_log_loss":b["log_loss"]-a["log_loss"] if pairs else None,
            "weekly_cluster_uncertainty":uncertainty}


def logistic(x):
    return 1/(1+math.exp(-x))


def logit(p):
    return math.log(clip(p)/(1-clip(p)))


def intercept(prior):
    """Fixed ridge shrinkage; intercept only, no adaptive model selection."""
    delta=0.
    for _ in range(30):
        ps=[(logistic(logit(p)+delta),y) for p,y in prior]
        step=(sum(y-p for p,y in ps)-20*delta)/(20+sum(p*(1-p) for p,_ in ps))
        delta+=step
        if abs(step)<1e-10:break
    return delta


def summarize(cohort,results,paths,conflicts,as_of,diagnostic):
    scored=[];path_rows=[]
    for gid,r in cohort.items():
        final=results.get(gid)
        if not final or gid in conflicts or fixture_identity(final)!=fixture_identity(r):continue
        if not utc(r["issue_at_utc"])<utc(r["tipoff_utc"])<utc(final["observed_at_utc"])<=utc(as_of):continue
        y=int(final["home_points"]>final["away_points"])
        row={**r,"y":y,"season":int(final["season"]),"observed_at_utc":final["observed_at_utc"],
             "league_date":utc(r["tipoff_utc"]).astimezone(NY).date().isoformat(),
             "chile_date":utc(r["tipoff_utc"]).astimezone(CHILE).date().isoformat(),
             "joint_ml":r["joint"]["home_ml"] if r["joint"] is not None else None}
        scored.append(row)
        path=paths.get(gid)
        if (r["joint"] is not None and path and fixture_identity(path)==fixture_identity(r)
            and path["home_points"]==final["home_points"] and path["away_points"]==final["away_points"]
            and utc(final["observed_at_utc"])<=utc(path["observed_at_utc"])<=utc(as_of)):
            h,a=path["home_plus20"],path["away_plus20"]
            if type(h) is not bool or type(a) is not bool:continue
            targets=dict(zip(EVENTS,map(int,(h,a,h or a,h and a,y and h,not y and a))))
            path_rows.append((row,targets,path["observed_at_utc"]))
    scored.sort(key=lambda r:(utc(r["issue_at_utc"]),str(r["game_id"])))
    # Each replay prediction uses only outcomes actually captured by its issue
    # timestamp, not merely games with earlier tipoff. Fit only on same season.
    for row in scored:
        for name in ("base","sporting","joint_ml"):
            previous=[(v[name],v["y"]) for v in scored if v[name] is not None and v["season"]==row["season"]
                      and utc(v["observed_at_utc"])<utc(row["issue_at_utc"])]
            row[name+"_calibrated_replay"]=logistic(logit(row[name])+intercept(previous)) if row[name] is not None and len(previous)>=MIN_TRAIN else None
    def group(rows):
        return {"base_ml":metrics([(r["base"],r["y"]) for r in rows]),
                "sporting_vs_base":compare(rows,"sporting"),
                "sporting_active_vs_base":compare([r for r in rows if r["sporting_stages"]],"sporting"),
                "joint_vs_base":compare(rows,"joint_ml"),
                "dual_shadow_ml":metrics([(r["joint_ml"],r["y"]) for r in rows if r["joint_ml"] is not None and abs(2*r["joint_ml"]-1)<=.06+1e-12]),
                "calibration_replay":{name:{"raw":metrics([(r[name],r["y"]) for r in rows if r[name+"_calibrated_replay"] is not None]),
                                            "recalibrated":metrics([(r[name+"_calibrated_replay"],r["y"]) for r in rows if r[name+"_calibrated_replay"] is not None])}
                                      for name in ("base","sporting","joint_ml")}}
    plus20={}
    for event in EVENTS:
        paired=[]
        for r,targets,_ in path_rows:
            history=[t[event] for other,t,observed in path_rows
                     if other["season"]==r["season"] and utc(observed)<utc(r["issue_at_utc"])]
            if len(history)>=MIN_EVENT_PRIOR:
                paired.append(((sum(history)+1)/(len(history)+2),r["joint"][event],targets[event]))
        plus20[event]={**metrics([(r["joint"][event],targets[event]) for r,targets,_ in path_rows]),
                       "past_frequency_baseline":metrics([(p,y) for p,_,y in paired]),
                       "candidate_on_baseline_pairs":metrics([(p,y) for _,p,y in paired])}
    return {"kind":VERSION,"as_of_utc":as_of,"cohort_games":len(cohort),"settled_games":len(scored),
            "pending_games":len(cohort)-len(scored),"verified_plus20_games":len(path_rows),
            "future_games":sum(utc(r["tipoff_utc"])>=utc(as_of) for r in cohort.values()),
            "joint_issued_games":sum(r["joint"] is not None for r in cohort.values()),
            "sporting_active_issued_games":sum(bool(r["sporting_stages"]) for r in cohort.values()),
            "joint_scored_games":sum(r["joint_ml"] is not None for r in scored),
            "conflicting_result_ids":sorted(conflicts),"archive_diagnostics":diagnostic,
            "overall":group(scored),
            "same_three_model_cohort":group([r for r in scored if r["joint_ml"] is not None]),
            "sporting_stage_segments":{name:compare([r for r in scored if ("+".join(r["sporting_stages"]) or "none")==name],"sporting")
                                      for name in sorted({"+".join(r["sporting_stages"]) or "none" for r in scored})},
            "by_season":{str(s):group([r for r in scored if r["season"]==s]) for s in sorted({r["season"] for r in scored})},
            "by_chile_date":{d:group([r for r in scored if r["chile_date"]==d]) for d in sorted({r["chile_date"] for r in scored})},
            "plus20":plus20,"plus20_min_prior_games":MIN_EVENT_PRIOR,
            "calibration_min_training_games":MIN_TRAIN,"log_loss_clip":EPS,
            "calibration_is_replay":True,"production_approved":False,"probabilities_modified":False,
            "verdict":"experimentar","evidence_level":"prospective_descriptive_not_independent_certification",
            "games":scored}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--predictions",type=Path,default=Path("nba/learning/predictions"))
    p.add_argument("--traces",type=Path,default=Path("nba/learning/prediction_traces"))
    p.add_argument("--observations",type=Path,default=Path("nba/learning/tracking_670/observations"))
    p.add_argument("--run-id",required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if not re.fullmatch(r"[0-9]+(?:-[0-9]+)?",a.run_id):raise ValueError("Numeric run ID and optional attempt required")
    as_of=clock();cohort,diag=load_cohort(a.predictions,a.traces,as_of)
    results,paths,conflicts=load_outcomes(a.observations,as_of)
    packet=collect(cohort,results,paths,conflicts,as_of)
    a.observations.mkdir(parents=True,exist_ok=True)
    with (a.observations/f"run-{a.run_id}.json").open("x") as f:json.dump(packet,f,indent=2,allow_nan=False)
    now=clock();results,paths,conflicts=load_outcomes(a.observations,now)
    result=summarize(cohort,results,paths,conflicts,now,diag)
    result["capture_errors"]=packet["errors"]
    result["deferred_scoreboard_dates"]=packet["deferred_scoreboard_dates"]
    result["deferred_paths"]=packet["deferred_paths"]
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(result,indent=2,allow_nan=False))
    print(json.dumps({k:result[k] for k in ("cohort_games","settled_games","pending_games","joint_scored_games","verified_plus20_games","verdict")},indent=2))


if __name__=="__main__":main()
