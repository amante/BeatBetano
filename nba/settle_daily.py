"""Settle a frozen NBA prospective snapshot against verified ESPN final scores.

Never changes the original snapshot. Partial results are explicitly reported.
"""
import argparse,hashlib,json
from pathlib import Path
from datetime import datetime,timezone,timedelta
from current_feed import fetch_day
from prospective import settle

def verify_snapshot(snapshot):
    digest=snapshot.get("content_sha256")
    if not isinstance(digest,str):raise ValueError("Missing snapshot digest")
    body={k:v for k,v in snapshot.items() if k!="content_sha256"}
    actual=hashlib.sha256(json.dumps(body,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    if actual!=digest:raise ValueError("Snapshot digest mismatch")
    if not snapshot.get("predictions"):raise ValueError("Empty prediction snapshot")
    return True

def _validated_trace_index(snapshot,publication):
    if publication is None:
        return "missing",{},None
    if not isinstance(publication,dict) or publication.get("kind")!="nba_pulso_research_publication_v1":
        return "invalid_publication",{},None
    if publication.get("snapshot_sha256")!=snapshot.get("content_sha256"):
        return "snapshot_mismatch",{},publication.get("run_id")
    frozen={str(row["game_id"]):row for row in snapshot["predictions"]}
    published={str(row["game_id"]):row for row in publication.get("predictions",[]) if isinstance(row,dict) and "game_id" in row}
    if len(published)!=len(publication.get("predictions",[])) or set(published)!=set(frozen):
        return "slate_mismatch",{},publication.get("run_id")
    for gid,row in frozen.items():
        visible=published[gid]
        if (visible.get("home_team")!=row.get("home_team")
                or visible.get("away_team")!=row.get("away_team")
                or visible.get("tipoff_utc")!=row.get("tipoff_utc")
                or not isinstance(visible.get("hybrid_p_home"),(int,float))
                or abs(visible["hybrid_p_home"]-row.get("hybrid_p_home",-1))>1e-12):
            return "forecast_mismatch",{},publication.get("run_id")
    traces=publication.get("probability_traces")
    if not isinstance(traces,dict):
        return "missing",{},publication.get("run_id")
    valid={}
    for gid,trace in traces.items():
        if gid not in frozen or not isinstance(trace,dict) or trace.get("schema")!="nba_game_probability_trace_v1":
            continue
        baseline=trace.get("baseline") or {}
        candidate=trace.get("research_candidate") or {}
        selected=trace.get("selected_for_display_and_scoring") or {}
        base_home=frozen[gid].get("hybrid_p_home")
        if (not isinstance(base_home,(int,float))
                or not isinstance(baseline.get("home_probability"),(int,float))
                or abs(baseline["home_probability"]-base_home)>1e-12
                or not isinstance(candidate.get("home_probability"),(int,float))
                or not 0<candidate["home_probability"]<1
                or not isinstance(selected.get("home_probability"),(int,float))
                or abs(selected["home_probability"]-base_home)>1e-12
                or selected.get("source")!="frozen_hybrid_baseline"):
            continue
        valid[gid]=trace
    status="matched" if len(valid)==len(frozen) else "partial" if valid else "missing"
    return status,valid,publication.get("run_id")

def report(snapshot,results,prediction_trace=None):
    verify_snapshot(snapshot)
    settled=settle(snapshot,results)
    settled["unsettled_games"]=settled["total_predictions"]-settled["settled_games"]
    settled["complete"]=settled["unsettled_games"]==0
    settled["models_are_calibrated"]=False
    settled["interpretation"]="Prospective diagnostic only; no betting approval"
    trace_status,traces,trace_run_id=_validated_trace_index(snapshot,prediction_trace)
    predictions={str(row["game_id"]):row for row in snapshot["predictions"]}
    final_results={str(row["game_id"]):row for row in results}
    module_counts={}
    paired_base_brier=[]
    paired_candidate_brier=[]
    with_trace=0
    for game in settled["games"]:
        gid=str(game["game_id"])
        prediction=predictions[gid]
        final=final_results[gid]
        game["home_team"]=prediction.get("home_team")
        game["away_team"]=prediction.get("away_team")
        game["final_score"]={"home_points":final.get("home_points"),"away_points":final.get("away_points")}
        y=game["outcome_home"]
        base_home=prediction["hybrid_p_home"]
        base_brier=(base_home-y)**2
        trace=traces.get(gid)
        if trace is None:
            game["input_diagnostic"]={
                "trace_status":trace_status,"trace_run_id":trace_run_id,
                "official_home_probability":base_home,"research_candidate_home_probability":None,
                "candidate_brier":None,"candidate_minus_official_brier":None,
                "modules":[],"stages":[],"missing_or_unverified_modules":[]}
            continue
        with_trace+=1
        candidate=trace["research_candidate"]
        candidate_home=candidate["home_probability"]
        candidate_brier=(candidate_home-y)**2
        paired_base_brier.append(base_brier)
        paired_candidate_brier.append(candidate_brier)
        inputs=[]
        missing=[]
        for item in trace.get("inputs",[]):
            if not isinstance(item,dict) or not isinstance(item.get("module_id"),str):
                continue
            safe={key:item.get(key) for key in (
                "module_id","capture_status","evidence_present","entered_research_candidate",
                "validation_state","source","observed_at_utc","detail")}
            inputs.append(safe)
            status=str(item.get("capture_status") or "").lower()
            if item.get("evidence_present") is not True or status in {
                "pending","missing","unavailable","not_captured","failed","error","blocked"
            }:
                missing.append(item["module_id"])
            counter=module_counts.setdefault(item["module_id"],{
                "games_with_record":0,"evidence_present":0,"entered_research_candidate":0,
                "validated":0,"capture_status_counts":{}})
            counter["games_with_record"]+=1
            if item.get("evidence_present") is True:counter["evidence_present"]+=1
            if item.get("entered_research_candidate") is True:counter["entered_research_candidate"]+=1
            if item.get("validation_state") in {"validated","certified","approved"}:counter["validated"]+=1
            status_key=str(item.get("capture_status") or "not_reported")
            counts=counter["capture_status_counts"]
            counts[status_key]=counts.get(status_key,0)+1
        game["input_diagnostic"]={
            "trace_status":"matched","trace_run_id":trace_run_id,
            "official_home_probability":base_home,
            "official_source":trace.get("selected_for_display_and_scoring",{}).get("source"),
            "research_candidate_home_probability":candidate_home,
            "research_candidate_delta_from_official_percentage_points":candidate.get("delta_from_baseline_percentage_points"),
            "research_candidate_calibrated":candidate.get("calibrated") is True,
            "official_brier":base_brier,"candidate_brier":candidate_brier,
            "candidate_minus_official_brier":candidate_brier-base_brier,
            "base_side_correct":(base_home>=0.5)==bool(y),
            "candidate_side_correct":(candidate_home>=0.5)==bool(y),
            "modules":inputs,"stages":trace.get("stages",[]),
            "missing_or_unverified_modules":sorted(set(missing))}
    n=len(paired_base_brier)
    settled["input_diagnostics"]={
        "trace_status":trace_status,"trace_run_id":trace_run_id,
        "settled_games_with_trace":with_trace,
        "settled_games_without_trace":settled["settled_games"]-with_trace,
        "candidate_comparison":{
            "paired_games":n,
            "official_hybrid_brier":sum(paired_base_brier)/n if n else None,
            "research_candidate_brier":sum(paired_candidate_brier)/n if n else None,
            "candidate_minus_official_brier":(sum(paired_candidate_brier)-sum(paired_base_brier))/n if n else None,
            "interpretation":"Comparación descriptiva en los partidos emparejados de esta corrida; no certifica mejora ni autoriza cambiar el modelo."
        },
        "modules":[{"module_id":module_id,**values} for module_id,values in sorted(module_counts.items())],
        "limitations":[
            "La participación en el candidato no demuestra que un módulo mejore el pronóstico.",
            "Los módulos con efectos acoplados se informan juntos; no se inventa una atribución individual.",
            "El porcentaje oficial evaluado sigue siendo el modelo base congelado."
        ]}
    return settled

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--snapshot",required=True)
    ap.add_argument("--output",required=True)
    ap.add_argument("--as-of",required=True)
    ap.add_argument("--trace")
    args=ap.parse_args()
    snap=json.loads(Path(args.snapshot).read_text())
    verify_snapshot(snap)
    now=datetime.fromisoformat(args.as_of.replace("Z","+00:00"))
    if now.tzinfo is None or now.utcoffset()!=timedelta(0):raise ValueError("UTC as-of required")
    # ESPN scoreboard day is a US calendar date. Query all days of the
    # predictions (UTC days) and their immediate neighboring dates to cover
    # games starting around midnight and league-date boundaries.
    days=set()
    for pred in snap["predictions"]:
        dt=datetime.fromisoformat(pred["tipoff_utc"].replace("Z","+00:00")).date()
        for shift in (-1,0,1):
            days.add((dt+timedelta(days=shift)).isoformat())
    by_id={}
    for day in sorted(days):
        payload=fetch_day(day,now.isoformat())
        for g in payload["completed_games"]:
            key=str(g["game_id"])
            if key in by_id and by_id[key]!=g:raise ValueError("Conflicting final scores")
            by_id[key]=g
    trace=json.loads(Path(args.trace).read_text()) if args.trace and Path(args.trace).is_file() else None
    result=report(snap,list(by_id.values()),trace)
    output=Path(args.output);output.parent.mkdir(parents=True,exist_ok=True)
    with output.open("x") as f:json.dump(result,f,indent=2)
    print(json.dumps(result,indent=2))

if __name__=="__main__":main()
