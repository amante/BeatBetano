"""Availability 692: prior snap exposure, QB replacement quality and paired ML research.

Historical injury reports are not final inactives. No official prediction or odds.
"""
import argparse
from collections import defaultdict, deque
from pathlib import Path
import json

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from nfl.nfl_hoy import franchise
from validation import nfl_team_strength as ts

VERSION = "nfl-availability-692-v1"
ROLES = ("QB","OL","EDGE","DT","LB","CB","S","DB_OTHER","DL_OTHER","WR","TE","RB")
ROLE_MAP = {
    "QB":"QB", "T":"OL","OT":"OL","LT":"OL","RT":"OL","G":"OL","OG":"OL",
    "LG":"OL","RG":"OL","C":"OL","OL":"OL","DE":"EDGE","EDGE":"EDGE",
    "DT":"DT","NT":"DT","LB":"LB","ILB":"LB","OLB":"LB","MLB":"LB",
    "CB":"CB","LCB":"CB","RCB":"CB","NB":"DB_OTHER","DB":"DB_OTHER",
    "S":"S","SS":"S","FS":"S","SAF":"S","DL":"DL_OTHER",
    "WR":"WR","TE":"TE","RB":"RB","FB":"RB","HB":"RB"}
OFFENSE = {"QB","OL","WR","TE","RB"}
OUT = {"OUT","INACTIVE","IR","SUSPENDED"}
ACTIVE = {"ACTIVE","AVAILABLE","CLEARED"}
UNCERTAIN = {"QUESTIONABLE","DOUBTFUL","PROBABLE"}
SLOTS = {"QB":1,"OL":5,"EDGE":2,"DT":2,"LB":2,"CB":2,"S":2,"DB_OTHER":2,
         "DL_OTHER":2,"WR":3,"TE":1,"RB":1}
SNAP_FIELDS = ["game_id","pfr_player_id","team","position","offense_pct","defense_pct"]
INJURY_FIELDS = ["season","week","team","gsis_id","report_status","date_modified"]
QB_FIELDS = ["passer_player_id","rusher_player_id"]
MIN_TRAIN, MIN_TEST = 150,100


def id_lookup(players):
    if not {"pfr_id","gsis_id"} <= set(players):
        raise ValueError("Missing player ID columns")
    d = players[["pfr_id","gsis_id"]].dropna().astype(str).drop_duplicates()
    d = d[(d.pfr_id.str.len()>0) & (d.gsis_id.str.len()>0)]
    # Never join on a name or choose one of conflicting IDs.
    d = d[~d.pfr_id.duplicated(keep=False) & ~d.gsis_id.duplicated(keep=False)]
    return dict(zip(d.pfr_id,d.gsis_id))


def schedule_week(raw, games):
    w = raw[["game_id","season","week"]].drop_duplicates()
    if w.game_id.duplicated().any():
        raise ValueError("Conflicting schedule weeks")
    return games.merge(w,on=["game_id","season"],how="left",validate="one_to_one")


def report_index(reports, games):
    if not set(INJURY_FIELDS)<=set(reports):
        raise ValueError("Missing injury report columns")
    d=reports[INJURY_FIELDS].copy()
    d["team"]=d.team.map(franchise)
    d["player_id"]=d.gsis_id.astype("string")
    d["status"]=d.report_status.fillna("UNSPECIFIED").astype(str).str.strip().str.upper()
    # Explicit offset required; never assume local or UTC for a naive value.
    stamped=d.date_modified.astype(str).str.contains(r"(?:Z|[+-]\d{2}:?\d{2})$",regex=True,na=False)
    d["stamp"]=pd.to_datetime(d.date_modified.where(stamped),utc=True,format="mixed",errors="coerce")
    team_game=defaultdict(list)
    for g in games.itertuples():
        for t in (g.home_team,g.away_team):
            team_game[(g.season,g.week,t)].append(g)
    records=defaultdict(dict)
    audit=defaultdict(int)
    for r in d.itertuples():
        match=team_game.get((r.season,r.week,r.team),[])
        if len(match)!=1 or pd.isna(r.player_id) or pd.isna(r.stamp):
            audit["unmatched_or_untimed"]+=1
            continue
        g=match[0]
        cutoff=(g.date+pd.Timedelta(hours=6,minutes=1)).tz_localize("America/New_York")
        # Shared cutoff with 691. Even legitimate later pregame reports are not used.
        if not g.pregame_cutoff_valid or r.stamp>=cutoff:
            audit["after_cutoff"]+=1
            continue
        key=(g.game_id,r.team)
        existing=records[key].get(r.player_id)
        if existing is None or r.stamp>existing[0]:
            records[key][r.player_id]=(r.stamp,r.status)
        elif r.stamp==existing[0] and r.status!=existing[1]:
            # Contradictory simultaneous reports are unknown, not a selected claim.
            records[key][r.player_id]=(r.stamp,"CONFLICT")
            audit["conflict"]+=1
    return {key:{p:s for p,(_,s) in vals.items()} for key,vals in records.items()},dict(audit)


def snap_index(snaps, games, ids):
    if not set(SNAP_FIELDS)<=set(snaps):
        raise ValueError("Missing snap count columns")
    s=snaps[SNAP_FIELDS].copy().drop_duplicates()
    s["team"]=s.team.map(franchise)
    s=s[s.game_id.isin(games.game_id)]
    s["id"]=s.pfr_player_id.map(ids)
    s["role"]=s.position.astype(str).str.upper().map(ROLE_MAP)
    for c in ("offense_pct","defense_pct"):
        s[c]=pd.to_numeric(s[c],errors="coerce")
        if ((s[c]<0)|(s[c]>1)).any():
            raise ValueError("Snap shares must be fractions in [0,1]")
    result={};audit=defaultdict(int)
    valid={(g.game_id,t) for g in games.itertuples() for t in (g.home_team,g.away_team)}
    for key,group in s.groupby(["game_id","team"]):
        if key not in valid:
            audit["wrong_team"]+=1
            continue
        if group.pfr_player_id.isna().any() or group.pfr_player_id.duplicated().any():
            audit["duplicate_or_missing_player"]+=1
            continue
        # A football unit normally has roughly eleven player-snap fractions.
        # Conservative coverage gate; does not assert each individual role is known.
        off,defn=group.offense_pct.sum(),group.defense_pct.sum()
        if not (8<=off<=13 and 8<=defn<=13):
            audit["incomplete_unit"]+=1
            continue
        known=group[group.id.notna() & group.role.notna()]
        if known.offense_pct.sum()<.8*off or known.defense_pct.sum()<.8*defn:
            audit["id_or_position_coverage"]+=1
            continue
        players={}
        for r in known.itertuples():
            share=r.offense_pct if r.role in OFFENSE else r.defense_pct
            if np.isfinite(share) and share>0:
                players[r.id]=(r.role,float(share))
        result[key]=players
    audit["missing_or_rejected_team_games"]=len(valid)-len(result)
    return result,dict(audit)


def qb_index(pbp, usable_games):
    if not set(QB_FIELDS)<=set(pbp):
        raise ValueError("Missing quarterback player ID columns")
    p=pbp[pbp.game_id.isin(usable_games) & pbp.play_type.isin(["pass","run"])
          & (pbp.qb_kneel!=1) & (pbp.qb_spike!=1)
          & ((pbp.play_type=="pass")|(pbp.qb_dropback==1)) & np.isfinite(pbp.epa)].copy()
    # Scrambles may have no passer ID; only use rusher on a marked dropback.
    p["id"]=p.passer_player_id.where(p.passer_player_id.notna(),p.rusher_player_id.where(p.qb_dropback==1))
    g=p.dropna(subset=["id"]).groupby(["game_id","id"]).epa.agg(["size","sum"])
    out=defaultdict(dict)
    for (gid,pid),r in g.iterrows():
        out[gid][str(pid)]=(int(r["size"]),float(r["sum"]))
    return out


def roles_before(history):
    known=[x for x in history if x is not None]
    if len(known)<3:
        return {}
    by=defaultdict(list)
    for snapshot in known:
        for pid,(role,share) in snapshot.items():
            by[pid].append((role,share))
    result={}
    for pid,values in by.items():
        # Most recent observed role; do not interpret generic DB as nickel/CB/S.
        role=values[-1][0]
        matching=[s for r,s in values if r==role]
        result[pid]={"role":role,"recent":sum(matching)/len(known),
                     "when_playing":sum(matching)/len(matching),"appearances":len(matching)}
    return result


def qb_quality(history, pid):
    rows=history.get(pid,[])
    count=sum(n for n,_ in rows)
    if count<20:
        return None
    # 40 neutral pseudo-dropbacks. Player EPA remains context-dependent.
    return sum(s for _,s in rows)/(count+40)


def team_delta(history, reports, previous, quality):
    roles=roles_before(history)
    columns={f"{kind}_{role}":0. for role in ROLES for kind in ("out_count","lost","returned","uncertain")}
    columns.update(qb_quality_delta=0.,qb_quality_supported=0.,unmatched_out=0.,unresolved_reports=0.)
    rows=[];reserved=set()
    for pid,status in sorted(reports.items()):
        if status not in OUT|ACTIVE|UNCERTAIN:columns["unresolved_reports"]+=1
        if pid not in roles:
            if status in OUT:columns["unmatched_out"]+=1
            continue
        v=roles[pid];role=v["role"]
        if status in OUT:
            columns["out_count_"+role]+=1
            # Recent participation is the exposure already present in team form.
            # Repeated absence gradually decays towards zero, not a full fresh loss.
            columns["lost_"+role]+=v["recent"]
            cohort=sorted((p for p,r in roles.items() if r["role"]==role),key=lambda p:(-roles[p]["recent"],p))
            reserves=[p for p in (cohort if role=="QB" else cohort[SLOTS[role]:]) if p!=pid and p not in reserved and reports.get(p) not in OUT|UNCERTAIN|{"CONFLICT"}]
            replacement=reserves[0] if reserves else None
            if replacement:reserved.add(replacement)
            gap=None
            if role=="QB" and replacement:
                q1,q2=qb_quality(quality,pid),qb_quality(quality,replacement)
                if q1 is not None and q2 is not None:
                    gap=q1-q2
                    # Sign is not forced: a replacement may have higher prior EPA.
                    columns["qb_quality_delta"]-=v["recent"]*gap
                    columns["qb_quality_supported"]=1.
            rows.append(dict(player_id=pid,role=role,status=status,recent_share=v["recent"],
                             return_share=None,replacement_candidate=replacement,
                             replacement_confirmed=False,quality_gap=gap))
        elif status in ACTIVE and previous.get(pid) in OUT:
            delta=max(0.,v["when_playing"]-v["recent"])
            columns["returned_"+role]+=delta
            cohort=sorted((p for p,r in roles.items() if r["role"]==role and p!=pid),
                          key=lambda p:(-roles[p]["recent"],p))
            replacement=next((p for p in cohort if previous.get(p) not in OUT),None)
            gap=None
            if role=="QB" and replacement:
                q1,q2=qb_quality(quality,pid),qb_quality(quality,replacement)
                if q1 is not None and q2 is not None:
                    gap=q1-q2
                    columns["qb_quality_delta"]+=delta*gap
                    columns["qb_quality_supported"]=1.
            rows.append(dict(player_id=pid,role=role,status=status,recent_share=v["recent"],
                             return_share=delta,replacement_candidate=replacement,
                             replacement_confirmed=False,quality_gap=gap))
        elif status in UNCERTAIN:
            columns["uncertain_"+role]+=v["recent"]
    # Absence from the injury list is NOT proof of active status or a return.
    return columns,rows,bool(roles and reports)


def features(games, snaps, reports, qb, strength):
    hist=defaultdict(lambda:deque(maxlen=8))
    qhist=defaultdict(lambda:deque(maxlen=8))
    previous={};rows=[];audit=[]
    for day,batch in games.groupby("date",sort=True):
        changes=[]
        for g in batch.itertuples():
            rec={"game_id":g.game_id}
            details={}
            for side,team in (("home",g.home_team),("away",g.away_team)):
                # Same-date batches frozen. No current-game snap or EPA usage.
                current=reports.get((g.game_id,team),{})
                # Restrict role estimates to prior franchise games in this season,
                # so trades and roster turnover do not leak current membership.
                prior=[v for s,v in hist[team] if s==g.season]
                vals,detail,ok=team_delta(prior,current,previous.get((team,g.season),{}),qhist)
                rec.update({side+"_"+k:v for k,v in vals.items()})
                rec[side+"_available"]=ok
                details[side]={"report_rows":len(current),"prior_snap_games":sum(v is not None for v in prior),
                               "roles":detail,"explicit_secondary_slots_verified":False,"man_zone_verified":False}
                changes.append((team,g.season,snaps.get((g.game_id,team)),current,g.game_id))
            rec["availability_eligible"]=rec["home_available"] and rec["away_available"]
            for side,other in (("home","away"),("away","home")):
                rec[side+"_ol_x_opp_front_loss"]=rec[side+"_lost_OL"]*(rec[other+"_lost_EDGE"]+rec[other+"_lost_DT"])
                rec[side+"_secondary_joint_loss"]=rec[side+"_lost_CB"]*rec[side+"_lost_S"]
            rows.append(rec);audit.append({"game_id":g.game_id,**details})
        updated_qb=set()
        for team,season,snap,current,gid in changes:
            hist[team].append((season,snap))
            previous[(team,season)]=current
            if gid not in updated_qb:
                for pid,value in qb.get(gid,{}).items():
                    qhist[pid].append(value)
                updated_qb.add(gid)
    return strength.merge(pd.DataFrame(rows),on="game_id",how="left",validate="one_to_one"),audit


EXPOSURE=[f"{side}_{kind}_{role}" for side in ("home","away") for kind in ("lost","returned","uncertain") for role in ROLES]
COUNTS=[f"{side}_out_count_{role}" for side in ("home","away") for role in ROLES]
EXTRA=[f"{side}_{k}" for side in ("home","away") for k in ("qb_quality_delta","qb_quality_supported","unmatched_out","unresolved_reports","ol_x_opp_front_loss","secondary_joint_loss")]


def oos_strength(d):
    rows=[]
    cols=ts.VARIANTS["epa_adjusted"]
    for season in sorted(d.season.unique()):
        train=d[(d.season<season)&d.eligible]
        target=d[(d.season==season)&d.eligible & d.availability_eligible]
        if len(train)<ts.MIN_TRAIN:continue
        for r in target.to_dict("records"):
            p=ts.distribution_summary(ts.score_distribution(train,r,cols))["ml"]
            if p[0]+p[2]<=0:continue
            r["epa_p"]=p[0]/(p[0]+p[2])
            rows.append(r)
    return pd.DataFrame(rows)


def evaluate(d, test_seasons):
    if d.empty:return [],[]
    d=d[d.home_score!=d.away_score].copy()
    d["y"]=(d.home_score>d.away_score).astype(int)
    for k in ("elo","epa_p"):
        p=d[k].clip(1e-6,1-1e-6)
        d[k+"_logit"]=np.log(p/(1-p))
    reports=[];predictions=[]
    for season in test_seasons:
        tr=d[d.season<season];te=d[d.season==season]
        if len(tr)<MIN_TRAIN or len(te)<MIN_TEST or tr.y.nunique()!=2:
            reports.append(dict(season=season,status="insufficient",train=len(tr),test=len(te)))
            continue
        out=te[["game_id","season","date","home","away","y"]].copy()
        metrics={}
        for base in ("elo","epa_p"):
            out[base+"_raw"]=te[base]
            metrics[base+"_raw"]=ts.binary_metrics(te[base],te.y)
            for name,cols in (("calibrated",[]),("counts",COUNTS),("exposure",EXPOSURE),
                              ("exposure_quality_matchup",EXPOSURE+EXTRA)):
                x=[base+"_logit"]+cols
                model=make_pipeline(StandardScaler(),LogisticRegression(C=.1,max_iter=1000))
                model.fit(tr[x],tr.y)
                p=model.predict_proba(te[x])[:,1]
                label=base+"_"+name
                out[label]=p
                metrics[label]=ts.binary_metrics(p,te.y)
        deltas={}
        for base in ("elo","epa_p"):
            reference=metrics[base+"_calibrated"]
            for variant in ("counts","exposure","exposure_quality_matchup"):
                name=base+"_"+variant
                deltas[name]={k:metrics[name][k]-reference[k] for k in ("brier","log_loss")}
        reports.append(dict(season=season,status="diagnostic",train=len(tr),test=len(te),metrics=metrics,
                            delta_vs_calibrated=deltas))
        predictions.extend(out.to_dict("records"))
    return reports,predictions


def main():
    p=argparse.ArgumentParser()
    for x in ("games","pbp-dir","snap-dir","injury-dir","players","output"):p.add_argument("--"+x,required=True)
    p.add_argument("--start-season",type=int,default=2018)
    p.add_argument("--end-season",type=int,default=2024)
    p.add_argument("--test-seasons",nargs="+",type=int,default=[2022,2023,2024])
    a=p.parse_args()
    raw=pd.read_csv(a.games,low_memory=False)
    raw=raw[raw.season.between(a.start_season,a.end_season)]
    games=schedule_week(raw,ts.games_frame(raw))
    ids=id_lookup(pd.read_csv(a.players,low_memory=False))
    all_pbp={};all_qb={};all_snaps=[];all_inj=[];coverage={}
    for season in sorted(games.season.unique()):
        g=games[games.season==season]
        pbp=pd.read_parquet(Path(a.pbp_dir)/f"play_by_play_{season}.parquet",columns=ts.PBP_COLUMNS+QB_FIELDS)
        good,bad=ts.aggregate_pbp(pbp,g);all_pbp.update(good);all_qb.update(qb_index(pbp,good))
        all_snaps.append(pd.read_parquet(Path(a.snap_dir)/f"snap_counts_{season}.parquet"))
        ip=Path(a.injury_dir)/f"injuries_{season}.csv"
        if ip.exists():all_inj.append(pd.read_csv(ip,low_memory=False))
        coverage[str(season)]={"valid_pbp":len(good),"rejected_pbp":bad,"injury_file_present":ip.exists()}
    if not all_inj:raise ValueError("No archived injury data")
    injuries,inj_audit=report_index(pd.concat(all_inj,ignore_index=True),games)
    snaps,snap_audit=snap_index(pd.concat(all_snaps,ignore_index=True),games,ids)
    strengths=ts.build_features(games,all_pbp)
    d,audit=features(games,snaps,injuries,all_qb,strengths)
    oos=oos_strength(d)
    folds,pred=evaluate(oos,a.test_seasons)
    for season in coverage:
        x=d[d.season==int(season)]
        coverage[season].update(completed=len(x),paired_features=int((x.eligible & x.availability_eligible).sum()))
    out=Path(a.output);out.mkdir(parents=True,exist_ok=True)
    d.to_csv(out/"features.csv",index=False)
    (out/"role_evidence.json").write_text(json.dumps(audit,allow_nan=False))
    pd.DataFrame(pred).to_csv(out/"paired_predictions.csv",index=False)
    reliability=[]
    if pred:
        f=pd.DataFrame(pred)
        for season,block in f.groupby("season"):
            for model in [c for c in f.columns if c.startswith(("elo_","epa_p_"))]:
                for bucket,v in block.groupby(np.minimum((block[model]*10).astype(int),9)):
                    reliability.append(dict(season=int(season),model=model,bucket=int(bucket),n=len(v),
                                            predicted=float(v[model].mean()),observed=float(v.y.mean())))
    pd.DataFrame(reliability).to_csv(out/"reliability.csv",index=False)
    report=dict(version=VERSION,status="retrospective_diagnostic_only",odds_used=False,
                exact_availability_verified=False,coverage=coverage,injury_audit=inj_audit,
                snap_audit=snap_audit,folds=folds,independent_validation_passed=False,
                secondary_roles_verified=False,man_zone_verified=False,
                quality_model="QB prior dropback EPA; other positions participation proxy only",
                role_event_counts={role:sum(len([p for p in x[side]["roles"] if p["role"]==role])
                                            for x in audit for side in ("home","away")) for role in ROLES},
                qb_quality_supported_team_games=int(d.home_qb_quality_supported.sum()+d.away_qb_quality_supported.sum()))
    (out/"comparison.json").write_text(json.dumps(report,indent=2,allow_nan=False))
    print(json.dumps(report,indent=2,allow_nan=False))
    # Insufficient sample is an explicit research result, not a failed data fetch.


if __name__=="__main__":main()
