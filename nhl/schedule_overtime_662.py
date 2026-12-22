"""Chronological schedule/OT candidate. Date-level travel proxy, not routes.
All coefficients are estimated from prior regular-season outcome labels only.
The existing ML-only rest logit is deliberately not reapplied.
"""
import argparse
import json
import math
import re
from collections import defaultdict
from datetime import date, datetime, timezone
from itertools import groupby
from pathlib import Path
from nhl.goal_process import calculate, poisson
from nhl.joint_validation import check

FEATURES=("home_advantage","rest_days_diff","recent_workload_diff",
          "nominal_host_change_diff","road_sequence_diff")
RIDGE=80.0
GOAL_DIFF_CAP=.6
TEAM_PRIOR=12
OT_PRIOR=25
MIN_FIT=400
CHALLENGER_VERSION="nhl-challenger-2026-27.1-v1"


def utc(s):
    dt=datetime.fromisoformat(s.replace("Z","+00:00"))
    if dt.tzinfo is None: raise ValueError("missing timezone")
    return dt


def labels(rows,cutoff):
    out=[];seen=set()
    limit=date.fromisoformat(cutoff)
    for r in rows:
        gid=str(r.get("game_id",""))
        if len(gid)!=10 or not gid.isdigit() or gid[4:6]!="02" or r.get("data_class")!="POSTGAME_LABELS_NOT_PREGAME_FEATURES":
            continue
        day=date.fromisoformat(r["date"])
        if day>=limit: continue
        if gid in seen: raise ValueError("duplicate historical game")
        seen.add(gid)
        h,a=int(r["rt_home_goals"]),int(r["rt_away_goals"])
        if min(h,a)<0 or r["home"]==r["away"]: raise ValueError("invalid historical goals or fixture")
        rt="home" if h>a else "away" if a>h else "draw"
        winner=r.get("ml_winner")
        if winner not in ("home","away"): winner=rt if rt!="draw" else None
        if rt!="draw" and winner!=rt: raise ValueError("regulation/winner conflict")
        so=r.get("shootout")
        phase=("SO" if so is True or so=="True" else "OT" if so is False or so=="False" else None) if rt=="draw" else None
        out.append(dict(game_id=gid,season=gid[:4],day=day,home=r["home"],away=r["away"],h=h,a=a,
                        rt=rt,winner=winner,phase=phase))
    return sorted(out,key=lambda r:(r["day"],r["game_id"]))


def side(history,team,day,host):
    if not history: return None
    prev=history[-1]
    gap=(day-prev["day"]).days
    if gap<=0: raise ValueError("prior fixture not before cutoff")
    road=0
    for r in reversed(history):
        if r["home"]==team: break
        road+=1
    # Prior games in three calendar days: target makes this the 3-in-4 measure.
    recent=sum(1 for r in history if 0<(day-r["day"]).days<=3)
    return {"previous_game_id":prev["game_id"],"rest_days":max(0,gap-1),"back_to_back":gap==1,
            "games_last_three_days":recent,"three_in_four":recent>=2,
            "nominal_host_change":prev["home"]!=host,"previous_nominal_host":prev["home"],
            "prior_road_games":road,"road_game_number":road+1 if team!=host else 0}


def vector(h,a):
    return [1.,float(max(-4,min(4,h["rest_days"]-a["rest_days"]))),
            float(a["games_last_three_days"]-h["games_last_three_days"]),
            float(a["nominal_host_change"])-float(h["nominal_host_change"]),
            float(min(4,a["road_game_number"])-min(4,h["road_game_number"]))]


def base_rates(history,h,a):
    def rate(team,key):
        n,gf,ga=history.get(team,(0,0,0))
        return ((gf if key=="gf" else ga)+TEAM_PRIOR*3)/(n+TEAM_PRIOR)
    return ((rate(h,"gf")+rate(a,"ga"))/2,(rate(a,"gf")+rate(h,"ga"))/2)


def ot_prior(rows,home,away):
    """Tie only; independent OT and shootout stages, shrink by exposure."""
    phase_rows={p:[r for r in rows if r["rt"]=="draw" and r["phase"]==p and r["winner"]] for p in ("OT","SO")}
    n=sum(len(v) for v in phase_rows.values())
    p_so=(len(phase_rows["SO"])+10*.25)/(n+10)
    out={}
    for phase,rr in phase_rows.items():
        w=sum(r["winner"]=="home" for r in rr)
        q=(w+OT_PRIOR*.5)/(len(rr)+OT_PRIOR)
        def residual(team):
            total=0.;count=0
            for r in rr:
                if team not in (r["home"],r["away"]):continue
                at_home=r["home"]==team
                total+=float(r["winner"]==("home" if at_home else "away"))-(q if at_home else 1-q)
                count+=1
            return total/(count+OT_PRIOR),count
        hr,nh=residual(home);ar,na=residual(away)
        adjusted=max(.20,min(.80,q+max(-.15,min(.15,(hr-ar)/2))))
        out[phase]={"games":len(rr),"home_wins":w,"league_home":q,"team_home_games":nh,
                    "team_away_games":na,"conditional_home":adjusted}
    q=(1-p_so)*out["OT"]["conditional_home"]+p_so*out["SO"]["conditional_home"]
    league=(1-p_so)*out["OT"]["league_home"]+p_so*out["SO"]["league_home"]
    return {"games":n,"shootout_share":p_so,"home_given_tie":q,"league_home_given_tie":league,
            "stages":out,"status":"observed_shrunk" if n else "neutral_no_prior_evidence"}


def chronological(rows):
    histories=defaultdict(list); totals={}; past=[]; samples=[];season=None
    for day,batch in groupby(rows,key=lambda r:r["day"]):
        batch=list(batch)
        if len({r["season"] for r in batch})!=1: raise ValueError("mixed seasons on date")
        new=batch[0]["season"]
        if new!=season:
            histories=defaultdict(list);totals={};season=new
        touched=set()
        for r in batch:
            h,a=r["home"],r["away"]
            if h in touched or a in touched: raise ValueError("same-day team duplicate")
            touched.update((h,a))
            hs,aws=side(histories[h],h,day,h),side(histories[a],a,day,h)
            if hs is not None and aws is not None:
                x,y=base_rates(totals,h,a)
                samples.append(dict(r,x=x,y=y,v=vector(hs,aws),ot=ot_prior(past,h,a)))
        # Freeze all features for the date before updating.
        for r in batch:
            for team,gf,ga in ((r["home"],r["h"],r["a"]),(r["away"],r["a"],r["h"])):
                n,oldgf,oldga=totals.get(team,(0,0,0));totals[team]=(n+1,oldgf+gf,oldga+ga)
                histories[team].append(r)
        past.extend(batch)
    return samples


def fit(rows, indices):
    """Ridge on realized goal differential minus chronological neutral baseline."""
    if len(rows)<MIN_FIT: return None
    n=len(indices)
    A=[[float(i==j)*RIDGE for j in range(n)] for i in range(n)];b=[0.]*n
    for r in rows:
        x=[r["v"][i] for i in indices]
        residual=r["h"]-r["a"]-(r["x"]-r["y"])
        for i in range(n):
            b[i]+=x[i]*residual
            for j in range(n):A[i][j]+=x[i]*x[j]
    for i in range(n):
        pivot=A[i][i]
        if pivot<=0:raise ValueError("singular schedule fit")
        A[i]=[v/pivot for v in A[i]];b[i]/=pivot
        for j in range(n):
            if i==j:continue
            factor=A[j][i];A[j]=[a-factor*v for a,v in zip(A[j],A[i])];b[j]-=factor*b[i]
    out=[0.]*len(FEATURES)
    for i,c in zip(indices,b):out[i]=c
    return out


def adjust(x,y,v,beta):
    if not all(type(z) in (int,float) and math.isfinite(z) and 0<z<10 for z in (x,y)):
        raise ValueError("invalid neutral rates")
    raw=sum(a*b for a,b in zip(v,beta))
    delta=max(-GOAL_DIFF_CAP,min(GOAL_DIFF_CAP,raw))
    # Keep total expected goals fixed; only redistribute differential.
    delta=max(-2*(x-.01),min(2*(y-.01),delta))
    return x+delta/2,y-delta/2,delta


def rt_fast(x,y):
    h,a=poisson(x),poisson(y)
    hs=0.;wins=0.;draw=0.
    for i in range(len(h)):
        draw+=h[i]*a[i]
        wins+=h[i]*hs
        hs+=a[i]
    return (wins,draw,max(0.,1-wins-draw))


def metrics(pairs):
    if not pairs:return None
    n=len(pairs)
    return {"n":n,"brier":sum((p-y)**2 for p,y in pairs)/n,
            "log_loss":-sum(math.log(max(1e-12,p if y else 1-p)) for p,y in pairs)/n,
            "reliability":[{"n":len(b),"mean_prediction":sum(p for p,y in b)/len(b),"observed":sum(y for p,y in b)/len(b)}
                           for _,g in groupby(sorted(pairs),key=lambda r:min(9,int(r[0]*10))) if (b:=list(g))]}


def evaluate(rows,models):
    scores=defaultdict(lambda:defaultdict(list));rt_scores=defaultdict(list)
    for r in rows:
        if r["winner"] is None:continue
        for name,b in models.items():
            x,y,_=adjust(r["x"],r["y"],r["v"],b)
            h,d,a=rt_fast(x,y)
            rt_scores[name].append((h,d,a,("home","draw","away").index(r["rt"])))
            for variant,q in (("even_ot",.5),("league_ot",r["ot"]["league_home_given_tie"]),("team_stage_ot",r["ot"]["home_given_tie"])):
                scores[name][variant].append((h+d*q,r["winner"]=="home"))
    tie=[r for r in rows if r["rt"]=="draw" and r["winner"]]
    return {"ml":{name:{key:metrics(v) for key,v in variants.items()} for name,variants in scores.items()},
            "rt":{name:{"n":len(v),"multiclass_brier":sum(sum((p-(i==y))**2 for i,p in enumerate(ps)) for *ps,y in v)/len(v),
                        "log_loss":-sum(math.log(max(1e-12,ps[y])) for *ps,y in v)/len(v),
                        "by_outcome":{side:metrics([(r[i],r[3]==i) for r in v]) for i,side in enumerate(("home","draw","away"))}} for name,v in rt_scores.items()},
            "ot_conditional":{key:metrics([(q(r),r["winner"]=="home") for r in tie]) for key,q in
                              (("even",lambda r:.5),("league",lambda r:r["ot"]["league_home_given_tie"]),
                               ("team_stage",lambda r:r["ot"]["home_given_tie"]))}}


def research(rows, cutoff):
    parsed=labels(rows,cutoff);samples=chronological(parsed)
    current=int(cutoff[:4])-(int(cutoff[5:7])<7)
    train=[r for r in samples if int(r["season"])<current-1]
    hold=[r for r in samples if int(r["season"])==current-1]
    # Fit one independent season, validate on the next. Final fit only completed seasons.
    sets={"home_only":[0],"home_rest":[0,1],"home_rest_workload":[0,1,2],"all":[0,1,2,3,4]}
    models={"neutral":[0.]*len(FEATURES)}
    final={}
    for name,indices in sets.items():
        b=fit(train,indices);f=fit(train+hold,indices)
        if b is None or f is None:return {"status":"insufficient_training_history"},parsed
        models[name]=b;final[name]=f
    return {"status":"observed","official":False,"calibrated":False,"odds_used":False,
            "features":list(FEATURES),"training_games":len(train),"holdout_games":len(hold),
            "training_seasons":sorted({r["season"] for r in train}),"holdout_seasons":sorted({r["season"] for r in hold}),
            "training_coefficients":models,"refit_completed_seasons_coefficients":final,
            "validation":evaluate(hold,models),"ridge":RIDGE,"goal_differential_cap":GOAL_DIFF_CAP,
            "travel_definition":"nominal prior home-team host changes; not actual distance, route, or jet lag"},parsed


def fixture_features(f,rows,cutoff,captured):
    start=utc(f["start_utc"])
    if captured>=start:return None
    h,a=f["home"],f["away"]
    day=date.fromisoformat(cutoff)
    season=str(int(cutoff[:4])-(int(cutoff[5:7])<7))
    sides={}
    for team in (h,a):
        history=[r for r in rows if r["season"]==season and team in (r["home"],r["away"])]
        s=side(history,team,day,h)
        if s is None:return None
        source=f["teams"][team].get("schedule") or {}
        meta=source.get("source") or {}
        try:
            if (source.get("status")!="observed_schedule_context" or str(source.get("previous_game_id"))!=s["previous_game_id"]
                or source.get("rest_days_before_game")!=s["rest_days"]
                or utc(meta["retrieved_at"])>captured or utc(meta["retrieved_at"])>=start
                or not re.fullmatch(r"[a-f0-9]{64}",str(meta.get("sha256") or ""))
                or not str(meta.get("url") or "").startswith("https://api-web.nhle.com/v1/club-schedule-season/"+team+"/")):
                return None
        except (KeyError,TypeError,ValueError):return None
        s.update(venue_changed=source.get("venue_changed"),timezone_shift_hours=source.get("timezone_shift_hours"),
                 hours_between_starts=source.get("hours_between_starts"),travel_km=None,actual_rest_hours=None,
                 schedule_source=meta)
        sides[team]=s
    return sides,vector(sides[h],sides[a])


def scenario_result(x,y,v,beta,ot,*,even_ot=False):
    x,y,delta=adjust(x,y,v,beta)
    m=calculate(x,y)
    rt=m["regulation"]
    q=.5 if even_ot else ot["home_given_tie"]
    p=rt["home"]+rt["draw"]*q
    m["illustrative_ml"]={"home":p,"away":1-p}
    # Comeback is a different event process and still assumes even OT; omit.
    m.pop("comeback_after_two_goal_deficit",None);m.pop("comeback_definition",None)
    check(m)
    return {"expected_goals":{"home":x,"away":y},"goal_differential_delta":delta,
            "markets":m,"home_given_regulation_draw":q}


def combined_candidate(scenario, v, full, ot, captured):
    """Preregistered equal rate blend; replace, never stack, goalie/rest effects."""
    out={"status":"unavailable","model_version":CHALLENGER_VERSION,
         "official":False,"calibrated":False,"odds_used":False}
    integrity=scenario.get("goalie_integrity_659") or {}
    quality=scenario.get("shot_quality_661") or {}
    try:
        if any(b.get("status")!="experimental_conditional" or b.get("official") is not False
               or b.get("calibrated") is not False for b in (integrity,quality)):
            raise ValueError("incomplete_integrity_or_xg")
        if utc(quality["captured_at_utc"])>captured:
            raise ValueError("late_xg")
        a=integrity["expected_goals"]
        b=quality["with_goalie"]["expected_goals"]
        if any(type(x) not in (int,float) or not math.isfinite(x) or x<=0
               for x in (a["home"],a["away"],b["home"],b["away"])):
            raise ValueError("invalid_goal_rates")
        # Each branch already includes rivalry, and each has its own goalie treatment.
        # Blend goal intensities, not multiply residuals or blend already rest-adjusted ML.
        blended={side:(a[side]+b[side])/2 for side in ("home","away")}
        out.update(scenario_result(blended["home"],blended["away"],v,full,ot),
                   status="experimental_conditional",captured_at_utc=captured.isoformat(),
                   blend_weights={"personnel_goalie_659":0.5,"shot_quality_goalie_661":0.5},
                   goal_rates_before_schedule=blended,goalie_coverage=integrity.get("coverage"),
                   policy="equal_rate_blend_then_once_full_schedule_and_stage_ot")
    except (KeyError,TypeError,ValueError,ArithmeticError) as exc:
        out["reason"]=str(exc)[:180]
    return out


def attach(batch,result,now=lambda:datetime.now(timezone.utc)):
    result["challenger_664"]={"model_version":CHALLENGER_VERSION,"official":False,"calibrated":False,"odds_used":False,
                              "policy":"equal_rate_blend_then_once_full_schedule_and_stage_ot"}
    history=batch.get("shot_quality_history_661") or {}
    captured=now();cutoff=batch["date"]
    if result.get("date")!=cutoff:raise ValueError("date mismatch")
    if history.get("status")!="complete":
        result["schedule_overtime_662"]={"status":"incomplete_historical_schedule"}
        return result
    if not result.get("games") or all(utc(g["start_utc"])<=captured for g in result["games"]):
        result["schedule_overtime_662"]={"status":"no_future_fixtures"};return result
    report,rows=research(history["rows"],cutoff)
    captured=now()
    result["schedule_overtime_662"]=dict(report,captured_at_utc=captured.isoformat(),label_source=history.get("source"))
    if report["status"]!="observed":return result
    fixtures={str(f["game_id"]):f for f in batch["games"]}
    beta=report["refit_completed_seasons_coefficients"]["home_rest_workload"]
    full=report["refit_completed_seasons_coefficients"]["all"]
    result["schedule_overtime_662"]["candidate_policy"]="home_rest_workload_even_ot; full travel and stage OT are separate research ablations, not adopted"
    for g in result["games"]:
        f=fixtures.get(str(g["game_id"]))
        if not f:continue
        # A new historical source captured after puck drop is not pregame evidence.
        sources=(history.get("source") or {}).get("refresh_sources",[])
        if any(utc(m["retrieved_at_utc"])>captured or utc(m["retrieved_at_utc"])>=utc(f["start_utc"]) for m in sources):
            g["schedule_overtime_662"]={"status":"unavailable","reason":"late_history_source"}
            continue
        feat=fixture_features(f,rows,cutoff,captured)
        if feat is None:
            g["schedule_overtime_662"]={"status":"unavailable","reason":"missing_or_conflicting_prior_schedule"};continue
        sides,v=feat
        ot=ot_prior(rows,g["home"],g["away"])
        g["schedule_overtime_662"]={"status":"observed","sides":sides,"feature_vector":dict(zip(FEATURES,v)),
                                  "ot":ot,"official":False,"calibrated":False}
        for s in g["scenarios"]:
            out={"status":"experimental_conditional","official":False,"calibrated":False,"odds_used":False}
            g0=s["expected_goals"]
            out["legacy_goal_rate_base"]=scenario_result(g0["home"],g0["away"],v,beta,ot,even_ot=True)
            out["legacy_with_travel_and_stage_ot_ablation"]=scenario_result(g0["home"],g0["away"],v,full,ot)
            out["legacy_stage_ot_only_ablation"]=scenario_result(g0["home"],g0["away"],v,beta,ot)
            quality=s.get("shot_quality_661") or {}
            if quality.get("status")=="experimental_conditional":
                q=quality["with_goalie"]["expected_goals"]
                out["shot_quality_goal_rate_base"]=scenario_result(q["home"],q["away"],v,beta,ot,even_ot=True)
                out["shot_quality_with_travel_and_stage_ot_ablation"]=scenario_result(q["home"],q["away"],v,full,ot)
                out["shot_quality_stage_ot_only_ablation"]=scenario_result(q["home"],q["away"],v,beta,ot)
            s["schedule_overtime_662"]=out
            s["challenger_664"]=combined_candidate(s,v,full,ot,captured)
        if now()>=utc(f["start_utc"]):
            g["schedule_overtime_662"]={"status":"unavailable","reason":"candidate_completed_after_puck_drop"}
            for s in g["scenarios"]:
                s.pop("schedule_overtime_662",None)
                s.pop("challenger_664",None)
            continue
        weights=[s.get("scenario_weight") for s in g["scenarios"]]
        if weights and all(type(w) in (int,float) and 0<=w<=1 for w in weights) and math.isclose(sum(weights),1.,abs_tol=1e-8):
            g["schedule_overtime_weighted_662"]={}
            for name in ("legacy_goal_rate_base","shot_quality_goal_rate_base"):
                if all(name in s["schedule_overtime_662"] for s in g["scenarios"]):
                    g["schedule_overtime_weighted_662"][name]={k:{side:sum(w*s["schedule_overtime_662"][name]["markets"][k][side] for w,s in zip(weights,g["scenarios"]))
                                                                      for side in g["scenarios"][0]["schedule_overtime_662"][name]["markets"][k]}
                                                                  for k in ("regulation","illustrative_ml")}
    return result


def main():
    p=argparse.ArgumentParser();p.add_argument("--inputs",required=True);p.add_argument("--runs",required=True);a=p.parse_args()
    path=Path(a.runs);batch=json.loads(Path(a.inputs).read_text());result=json.loads(path.read_text())
    try:result=attach(batch,result)
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as exc:
        result=json.loads(path.read_text());result["schedule_overtime_662"]={"status":"unavailable","reason":str(exc)[:180]}
    tmp=path.with_suffix(".tmp");tmp.write_text(json.dumps(result,indent=2)+"\n");tmp.replace(path)
    r=result["schedule_overtime_662"]
    print(json.dumps({"schedule_overtime_status":r["status"],"training_games":r.get("training_games"),"holdout_games":r.get("holdout_games"),
                      "fixtures_observed":sum(g.get("schedule_overtime_662",{}).get("status")=="observed" for g in result["games"])}))


if __name__=="__main__":main()
