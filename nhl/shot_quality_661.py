"""Experimental NHL shot-quality model. Unblocked xG and on-target goalie residuals.

Training uses final games from a prior completed season only. Current club
profiles use strictly prior, regulation events. No market or odds inputs.
"""
import math
import re
import time
import threading
import argparse
import json
from pathlib import Path
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from nhl.goalie_strength_state_657 import fetch, ROOT

PHASES = ("EV", "PP", "SH", "EA", "EN")
MIN_TEAM_GAMES = 6
TEAM_WINDOW = 8
TRAIN_GAMES = 48
HOLDOUT_GAMES = 16
MIN_GOALIE_SHOTS = 20
PRIOR_SHOTS = 100


def stamp(s):
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise ValueError("unqualified timestamp")
    return d


def parse(payload, label):
    """Return regulation unblocked attempts with direction and exact manpower."""
    gid = str(label["game_id"])
    if (str(payload.get("id")) != gid or payload.get("gameDate") != label["date"]
        or payload.get("gameState") not in ("OFF", "FINAL") or payload.get("gameType") != 2):
        raise ValueError("game identity/finality mismatch")
    h, a = payload["homeTeam"], payload["awayTeam"]
    if (h["abbrev"], a["abbrev"]) != (label["home"], label["away"]) or h["id"] == a["id"]:
        raise ValueError("team identity mismatch")
    roster = {p["playerId"]:p["teamId"] for p in payload["rosterSpots"] if p.get("positionCode")=="G"}
    events = []
    seen = set()
    actual = {h["abbrev"]:0, a["abbrev"]:0}
    candidates = 0
    for event in payload["plays"]:
        kind = event.get("typeDescKey")
        if kind not in ("goal","shot-on-goal","missed-shot") or event.get("periodDescriptor",{}).get("periodType")!="REG":
            continue
        eid = event.get("eventId")
        if type(eid) is not int or eid in seen:
            raise ValueError("duplicate or missing event")
        seen.add(eid)
        d = event.get("details") or {}
        owner = d.get("eventOwnerTeamId")
        if owner not in (h["id"],a["id"]):
            raise ValueError("invalid shot team")
        home = owner==h["id"]
        attack, defense = (h,a) if home else (a,h)
        goal = int(kind=="goal")
        actual[attack["abbrev"]] += goal
        candidates += 1
        situation = event.get("situationCode")
        direction = event.get("homeTeamDefendingSide")
        x,y = d.get("xCoord"),d.get("yCoord")
        if (not isinstance(situation,str) or not re.fullmatch(r"[01][0-6][0-6][01]",situation)
            or direction not in ("left","right") or type(x) not in (int,float) or type(y) not in (int,float)
            or not (-100<=x<=100 and -43<=y<=43)):
            continue
        ag,ask,hsk,hg = map(int,situation)
        own,opp,net = (hsk,ask,ag) if home else (ask,hsk,hg)
        if not (3<=own<=6 and 3<=opp<=6):
            continue
        phase = "EN" if not net else "PP" if own>opp else "SH" if own<opp else "EV"
        # An extra attacker due to pulling one's goalie is not a power play.
        if net and not (hg if home else ag):
            phase = "EA"
        target = (89 if direction=="left" else -89) * (1 if home else -1)
        dx = abs(target-x)
        distance = math.hypot(dx,y)
        angle = 90. if target*(target-x)<0 else math.degrees(math.atan2(abs(y),max(dx,1e-9)))
        db = 0 if distance<15 else 1 if distance<30 else 2 if distance<50 else 3 if distance<75 else 4
        ab = int(angle>=45)
        on_target = kind!="missed-shot"
        pid = d.get("goalieInNetId")
        if not net or not on_target or type(pid) is not int or roster.get(pid)!=defense["id"]:
            pid = None
        events.append(dict(attack=attack["abbrev"],defense=defense["abbrev"],phase=phase,
                           bin=(phase,db,ab,own,opp),goal=goal,on_target=on_target,goalie_id=pid))
    # A game with missing goals/too many unlocated attempts cannot create rates.
    if (actual[h["abbrev"]]!=int(label["rt_home_goals"]) or actual[a["abbrev"]]!=int(label["rt_away_goals"])
        or not candidates or len(events)/candidates<.90 or sum(e["goal"] for e in events)!=sum(actual.values())):
        raise ValueError("incomplete regulation event/coordinate coverage")
    return events


def fit(events, on_target=False):
    """Empirical conversion by strength, distance and angle, shrunk to strength."""
    cells=defaultdict(lambda:[0,0]); phases=defaultdict(lambda:[0,0])
    rows=[e for e in events if not on_target or e["on_target"]]
    if len(rows)<500:
        raise ValueError("insufficient training attempts")
    for e in rows:
        for c in (cells[e["bin"]],phases[e["phase"]]):
            c[0]+=1;c[1]+=e["goal"]
    global_rate=sum(e["goal"] for e in rows)/len(rows)
    if not 0<global_rate<1:
        raise ValueError("degenerate training")
    def phase_rate(e):
        n,k=phases.get(e["phase"],(0,0))
        return (k+100*global_rate)/(n+100)
    def predict(e):
        n,k=cells.get(e["bin"],(0,0))
        return (k+40*phase_rate(e))/(n+40)
    predict.phase_rate=phase_rate
    predict.parameters={"global_conversion":global_rate,"phase_counts":dict(phases),
                        "cell_counts":{"|".join(map(str,k)):v for k,v in cells.items()},
                        "phase_prior_attempts":100,"cell_prior_attempts":40}
    return predict, global_rate


def score(events,predict,baseline,on_target=False):
    rows=[e for e in events if not on_target or e["on_target"]]
    if not rows:
        return None
    def metrics(fn):
        p=[max(1e-9,min(1-1e-9,fn(e))) for e in rows]
        y=[e["goal"] for e in rows]
        return {"brier":sum((a-b)**2 for a,b in zip(p,y))/len(y),
                "log_loss":-sum(b*math.log(a)+(1-b)*math.log1p(-a) for a,b in zip(p,y))/len(y)}
    bins=defaultdict(lambda:[0,0.,0])
    for e in rows:
        p=predict(e); b=bins[min(9,int(p*10))]
        b[0]+=1;b[1]+=p;b[2]+=e["goal"]
    return {"attempts":len(rows),"model":metrics(predict),"constant_training_conversion":metrics(lambda e:baseline),
            "strength_only_training_conversion":metrics(predict.phase_rate),
            "reliability":[{"bin":i,"n":n,"mean_prediction":p/n,"observed_goal_rate":g/n}
                           for i,(n,p,g) in sorted(bins.items())]}


def sample(rows,n):
    if len(rows)<n:
        return rows
    return [rows[(2*i+1)*len(rows)//(2*n)] for i in range(n)]


def capture(labels, fixtures, cutoff, fetcher=fetch):
    """Bounded prior-season training + holdout and current club game windows."""
    date.fromisoformat(cutoff)
    season_year=int(cutoff[:4])-(int(cutoff[5:7])<7)
    prior_prefix=str(season_year-1)+"02"
    current_prefix=str(season_year)+"02"
    unique={}
    for row in labels:
        gid=str(row.get("game_id"))
        if (re.fullmatch(r"\d{10}",gid) and row.get("date","")<cutoff
            and row.get("data_class")=="POSTGAME_LABELS_NOT_PREGAME_FEATURES"):
            if gid in unique:
                raise ValueError("duplicate game in shot quality history")
            unique[gid]=row
    prior=sorted((r for gid,r in unique.items() if gid.startswith(prior_prefix)),key=lambda r:(r["date"],r["game_id"]))
    split=int(len(prior)*.75)
    # Never split a date between training and holdout.
    split_day=prior[split]["date"] if split and split<len(prior) else cutoff
    train=sample([r for r in prior if r["date"]<split_day],TRAIN_GAMES)
    hold=sample([r for r in prior if r["date"]>=split_day],HOLDOUT_GAMES)
    teams={g[k] for g in fixtures for k in ("home","away")}
    recent={t:sorted((r for gid,r in unique.items() if gid.startswith(current_prefix) and t in (r["home"],r["away"])),
                     key=lambda r:(r["date"],r["game_id"]))[-TEAM_WINDOW:] for t in teams}
    requested={str(r["game_id"]):r for r in train+hold+[r for rows in recent.values() for r in rows]}
    deadline=time.monotonic()+105
    lock=threading.Lock()
    last=[0.]
    def one(item):
        gid,label=item
        try:
            with lock:
                if time.monotonic()>=deadline:
                    raise ValueError("shot_quality_capture_time_budget_exhausted")
                time.sleep(max(0.,.20-(time.monotonic()-last[0])))
                last[0]=time.monotonic()
            payload,source=fetcher(gid)
            if (source.get("url")!=f"{ROOT}/{gid}/play-by-play" or
                not re.fullmatch(r"[a-f0-9]{64}",source.get("sha256",""))):
                raise ValueError("unattested play-by-play")
            stamp(source["retrieved_at_utc"])
            return gid,{"events":parse(payload,label),"source":source}
        except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError) as exc:
            return gid,{"reason":str(exc)[:180]}
    with ThreadPoolExecutor(max_workers=4) as pool:
        observed=dict(pool.map(one,requested.items()))
    def valid(rows):
        return [str(r["game_id"]) for r in rows if "events" in observed[str(r["game_id"])]]
    tr,ho=valid(train),valid(hold)
    evidence={"kind":"nhl_shot_quality_661","official":False,"calibrated":False,"odds_used":False,
              "cutoff_exclusive":cutoff,"training_game_ids":tr,"holdout_game_ids":ho,
              "training_requested":len(train),"holdout_requested":len(hold),
              "training_latest_date":max((requested[g]["date"] for g in tr),default=None),
              "holdout_earliest_date":min((requested[g]["date"] for g in ho),default=None),
              "failures":{g:v["reason"] for g,v in observed.items() if "reason" in v},
              "sources":[dict(v["source"],game_id=g,date=requested[g]["date"]) for g,v in observed.items() if "source" in v],
              "teams":{}}
    if len(tr)<32 or len(ho)<10:
        return dict(evidence,status="insufficient_prior_season_sample")
    train_events=[e for g in tr for e in observed[g]["events"]]
    hold_events=[e for g in ho for e in observed[g]["events"]]
    try:
        xg,base=fit(train_events)
        target,base_t=fit(train_events,True)
    except ValueError as exc:
        return dict(evidence,status="invalid_training_sample",reason=str(exc))
    evidence["parameters"]={"unblocked_xg":xg.parameters,"on_target_xg":target.parameters}
    evidence["holdout"]={"unblocked_xg":score(hold_events,xg,base),"on_target_xg":score(hold_events,target,base_t,True)}
    for team,rows in recent.items():
        gids=valid(rows)
        if len(gids)<MIN_TEAM_GAMES:
            evidence["teams"][team]={"status":"insufficient_recent_games","requested":len(rows),"games":len(gids)}
            continue
        attack={p:0. for p in PHASES}; defense=dict(attack)
        goalies={}; goalie_states={}; unattributed_target=0
        for g in gids:
            for e in observed[g]["events"]:
                p=e["phase"]
                if e["attack"]==team: attack[p]+=xg(e)
                if e["defense"]==team:
                    defense[p]+=xg(e)
                    if p!="EN" and e["on_target"] and e["goalie_id"] is not None:
                        q=goalies.setdefault(str(e["goalie_id"]),{}).setdefault(p,{"shots":0,"goals":0,"on_target_xg":0.})
                        q["shots"]+=1;q["goals"]+=e["goal"];q["on_target_xg"]+=target(e)
                        state=f'{e["bin"][4]}v{e["bin"][3]}'
                        if p=="EA": state="extra_attacker"
                        q2=goalie_states.setdefault(str(e["goalie_id"]),{}).setdefault(state,{"shots":0,"goals":0,"on_target_xg":0.})
                        q2["shots"]+=1;q2["goals"]+=e["goal"];q2["on_target_xg"]+=target(e)
                    elif p!="EN" and e["on_target"]:
                        unattributed_target+=1
        evidence["teams"][team]={"status":"observed","game_ids":gids,"games":len(gids),"requested":len(rows),
            "attack_xg_per_game":{p:v/len(gids) for p,v in attack.items()},
            "defense_xg_per_game":{p:v/len(gids) for p,v in defense.items()},
            "goalies":goalies,"goalie_exact_manpower":goalie_states,"unattributed_on_target_attempts":unattributed_target}
    return dict(evidence,status="observed")


def fixture_eligible(evidence, cutoff, captured, start):
    if not evidence or evidence.get("status")!="observed" or evidence.get("cutoff_exclusive")!=cutoff:
        return False
    try:
        if captured>=start or evidence["training_latest_date"]>=evidence["holdout_earliest_date"]:
            return False
        return bool(evidence["sources"]) and all(s["date"]<cutoff and stamp(s["retrieved_at_utc"])<=captured<start
                                                 for s in evidence["sources"])
    except (KeyError,TypeError,ValueError):
        return False


def matchup(attacking, defending, goalie_id):
    """Independent xG-only candidate. No multiplication by legacy SV or PK."""
    if attacking.get("status")!="observed" or defending.get("status")!="observed":
        return None
    phases={}
    for p in PHASES:
        af=attacking["attack_xg_per_game"][p]; da=defending["defense_xg_per_game"][p]
        if not all(type(v) in (float,int) and math.isfinite(v) and v>=0 for v in (af,da)):
            raise ValueError("invalid xG")
        base=(af+da)/2  # symmetric attack/defense blend; not fitted
        q=defending.get("goalies",{}).get(str(goalie_id),{}).get(p)
        factor=1.; residual=None; n=0
        if p!="EN" and q:
            n=q["shots"]; ga=q["goals"]; x=q["on_target_xg"]
            if type(n) is not int or not 0<=ga<=n or not 0<=x<=n:
                raise ValueError("invalid goalie residual")
            residual=x-ga
            if n>=MIN_GOALIE_SHOTS and x>0:
                # Shrink residual to zero, bound effect; applied exactly once.
                factor=max(.75,min(1.25,1-(residual/x)*n/(n+PRIOR_SHOTS)))
        phases[p]={"attack_xg_per_game":af,"defense_xg_per_game":da,"neutral_xg":base,
                   "goalie_on_target_shots":n,"goalie_gsax_on_target_proxy":residual,
                   "goalie_factor":factor,"goalie_status":"regularized" if p!="EN" and q and n>=MIN_GOALIE_SHOTS and q["on_target_xg"]>0 else "neutral_no_sufficient_evidence",
                   "expected_goals":base*factor}
    return {"phases":phases,"neutral_xg":sum(v["neutral_xg"] for v in phases.values()),
            "expected_goals":sum(v["expected_goals"] for v in phases.values()),
            "pp_pk_treatment":"observed PP/SH xG per game includes opportunity exposure; no additional PP%, PK%, PIM or goalie SV factor",
            "lineup_effect":"not_applied_team_history_candidate"}


def attach(batch, result, fetcher=fetch, now=lambda:datetime.now(timezone.utc)):
    """Append isolated research results; never mutate baseline markets or timestamps."""
    from nhl.goal_process import calculate
    from nhl.joint_validation import check
    from nhl.joint_match_engine_320 import _apply_division_rivalry, _apply_schedule_rest_to_ml
    cutoff=batch["date"]
    if result.get("date")!=cutoff:
        raise ValueError("shot quality batch/day mismatch")
    fixtures={str(g["game_id"]):g for g in batch["games"]}
    history=batch.get("shot_quality_history_661") or {}
    future=[g for g in result["games"] if stamp(g["start_utc"])>now()]
    if history.get("status")!="complete" or not future:
        result["shot_quality_661"]={"status":"no_complete_history_or_future_fixture","official":False,"calibrated":False}
        return result
    evidence=capture(history["rows"],future,cutoff,fetcher)
    captured=now()
    evidence["captured_at_utc"]=captured.isoformat()
    evidence["label_history_source"]=history.get("source")
    result["shot_quality_661"]=evidence
    for game in result["games"]:
        start=stamp(game["start_utc"])
        fixture=fixtures.get(str(game["game_id"]))
        home,away=game["home"],game["away"]
        for scenario in game["scenarios"]:
            out={"status":"unavailable","official":False,"calibrated":False,"public_probability_replaced":False}
            scenario["shot_quality_661"]=out
            if not fixture or not fixture_eligible(evidence,cutoff,captured,start):
                out["reason"]="missing_or_late_shot_quality_evidence"
                continue
            try:
                h=matchup(evidence["teams"].get(home,{}),evidence["teams"].get(away,{}),(scenario.get("away_goalie") or {}).get("id"))
                a=matchup(evidence["teams"].get(away,{}),evidence["teams"].get(home,{}),(scenario.get("home_goalie") or {}).get("id"))
                if h is None or a is None:
                    out["reason"]="incomplete_both_team_shot_quality"
                    continue
                def market(home_rate,away_rate):
                    sh={"expected_goals":home_rate,"components":{}}
                    sa={"expected_goals":away_rate,"components":{}}
                    rivalry=_apply_division_rivalry(sh,sa,fixture.get("division_rivalry"))
                    markets=calculate(sh["expected_goals"],sa["expected_goals"])
                    rest=_apply_schedule_rest_to_ml(markets,fixture,home,away,start,captured)
                    check(markets)
                    return {"expected_goals":{"home":sh["expected_goals"],"away":sa["expected_goals"]},
                            "markets":markets,"rivalry":rivalry,"rest":rest}
                neutral=market(h["neutral_xg"],a["neutral_xg"])
                combined=market(h["expected_goals"],a["expected_goals"])
                out.update(status="experimental_conditional",captured_at_utc=captured.isoformat(),
                           home_components=h,away_components=a,without_goalie=neutral,with_goalie=combined,
                           caveats=["Team history only; no lineup/personnel goal-rate multiplier.",
                                    "GSAx proxy is on-target conditional xG minus goals; not official GSAx.",
                                    "No shot speed, pre-shot passing or rebound sequence model.",
                                    "Shot-level holdout is not game-level probability validation."])
            except (KeyError,ValueError,TypeError,ArithmeticError) as exc:
                out["reason"]=str(exc)[:180]
        scenarios=game["scenarios"]
        weights=[s.get("scenario_weight") for s in scenarios]
        if (scenarios and all(type(w) in (int,float) and 0<=w<=1 for w in weights)
            and math.isclose(sum(weights),1.,abs_tol=1e-8)
            and all(s["shot_quality_661"]["status"]=="experimental_conditional" for s in scenarios)):
            game["shot_quality_weighted_661"]={"status":"experimental_conditional","official":False,"calibrated":False,
                "markets":{k:{side:sum(w*s["shot_quality_661"]["with_goalie"]["markets"][k][side] for w,s in zip(weights,scenarios))
                              for side in scenarios[0]["shot_quality_661"]["with_goalie"]["markets"][k]}
                           for k in ("regulation","illustrative_ml")}}
    return result


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--inputs",required=True);p.add_argument("--runs",required=True)
    a=p.parse_args()
    path=Path(a.runs)
    batch=json.loads(Path(a.inputs).read_text())
    result=json.loads(path.read_text())
    # Supplemental research must never block the established forecast.
    try:
        result=attach(batch,result)
    except (OSError,ValueError,KeyError,TypeError,ArithmeticError) as exc:
        result=json.loads(path.read_text())
        result["shot_quality_661"]={"status":"unavailable","reason":str(exc)[:180],"official":False,"calibrated":False}
    temporary=path.with_suffix(".tmp")
    temporary.write_text(json.dumps(result,indent=2)+"\n")
    temporary.replace(path)
    e=result["shot_quality_661"]
    print(json.dumps({"shot_quality_status":e["status"],"training_games":len(e.get("training_game_ids",[])),
                      "holdout_games":len(e.get("holdout_game_ids",[])), "teams_observed":sum(r["status"]=="observed" for r in e.get("teams",{}).values()),
                      "conditional_scenarios":sum(s.get("shot_quality_661",{}).get("status")=="experimental_conditional" for g in result["games"] for s in g["scenarios"])}))


if __name__=="__main__":
    main()
