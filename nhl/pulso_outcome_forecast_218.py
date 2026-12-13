"""PULSO #218: prospective fixed-parameter NHL outcome-only baseline.

This is NOT fitted CRS/player/goalie model and never consumes betting odds.
Historical training labels must be available and dated STRICTLY before fixture.
"""
import argparse,csv,hashlib,json,math,re
from collections import defaultdict
from datetime import date,datetime,timezone
from pathlib import Path
from nhl.historical_target_walkforward import CATEGORIES,outcomes,prediction
from nhl.pulso_collective_audit_208 import freeze_prediction
from nhl.pulso_pregame_v7 import parse_utc
from nhl.minute_adjusted_ml import adjust as adjust_lineup_ml

PARAMS={"ml":(80,.5),"rt":(80,.5),"first3":(40,.5),"home3":(8,.5),"away3":(80,.5)}
SOURCE="https://github.com/amante/BeatBetano/releases/tag/nhl-historical-2811-2026"
VERSION="outcome-only-206-frozen-params"
REST_VERSION="outcome-only-206-rest-context-v1"
LINEUP_VERSION="outcome-only-206-lineup-scenario-v1"
REST_LINEUP_VERSION="outcome-only-206-rest-lineup-scenario-v1"
LINEUP_MODULE="crs_lineup_availability"
REST_LOGIT_COEFFICIENT=0.06
REST_MODULE="schedule_rest"
def _schedule_index(schedule_context,issued):
 if schedule_context is None:return {},None
 if schedule_context.get("kind")!="nhl_official_schedule_context_v1":raise ValueError("Official schedule context required")
 context_asof=parse_utc(schedule_context["as_of_utc"])
 if context_asof>parse_utc(issued):raise ValueError("Schedule context is newer than forecast")
 rows=schedule_context.get("games")
 if not isinstance(rows,list):raise ValueError("Invalid schedule context")
 index={str(r["game_id"]):r for r in rows}
 if len(index)!=len(rows):raise ValueError("Duplicate schedule-context fixture")
 return index,context_asof

def _rest_effect(fixture,context_row,context_asof,issued):
 if context_row is None:return {"module":REST_MODULE,"status":"unavailable","reason":"schedule_context_not_found"}
 if any(str(context_row.get(k))!=str(fixture.get(k)) for k in ("home","away","start_utc")):
  raise ValueError("Schedule context fixture identity mismatch")
 start=parse_utc(fixture["start_utc"])
 sides=context_row.get("teams",{})
 values={}
 for side,team in (("home",fixture["home"]),("away",fixture["away"])):
  item=sides.get(team,{})
  if item.get("status")!="observed_schedule_context":
   return {"module":REST_MODULE,"status":"unavailable","reason":side+"_previous_game_not_confirmed_complete"}
  rest=item.get("rest_days_before_game")
  source=item.get("source") or {}
  try:retrieved=parse_utc(source["retrieved_at"])
  except (KeyError,TypeError,ValueError):return {"module":REST_MODULE,"status":"unavailable","reason":side+"_source_timestamp_missing"}
  if retrieved>parse_utc(issued) or retrieved>=start or context_asof is None or context_asof>=start:
   return {"module":REST_MODULE,"status":"unavailable","reason":side+"_context_not_pregame"}
  if type(rest) is not int or rest<0:
   return {"module":REST_MODULE,"status":"unavailable","reason":side+"_rest_days_missing"}
  values[side]=rest
 delta_days=max(-4,min(4,values["home"]-values["away"]))
 return {"module":REST_MODULE,"status":"applied","feature":"home_rest_days_minus_away_rest_days",
  "home_rest_days":values["home"],"away_rest_days":values["away"],
  "rest_differential_days":delta_days,"coefficient_logit_per_day":REST_LOGIT_COEFFICIENT,
  "logit_adjustment":round(REST_LOGIT_COEFFICIENT*delta_days,6),
  "source_as_of_utc":context_asof.isoformat()}

def _lineup_index(exposure,issued):
 if exposure is None:return {},None
 if exposure.get("kind")!="nhl_absence_exposure_v1":raise ValueError("Verified lineup exposure required")
 asof=parse_utc(exposure["as_of_utc"])
 if asof>parse_utc(issued):raise ValueError("Lineup exposure is newer than forecast")
 rows=exposure.get("games")
 if not isinstance(rows,list):raise ValueError("Invalid lineup exposure")
 index={str(r["game_id"]):r for r in rows}
 if len(index)!=len(rows):raise ValueError("Duplicate lineup-exposure fixture")
 return index,asof

def _lineup_effect(fixture,row,asof,issued,baseline_home):
 if row is None:return {"module":LINEUP_MODULE,"status":"unavailable","reason":"lineup_exposure_not_found"}
 if any(str(row.get(k))!=str(fixture.get(k)) for k in ("home","away","start_utc")):
  raise ValueError("Lineup exposure fixture identity mismatch")
 start=parse_utc(fixture["start_utc"])
 if asof is None or asof>parse_utc(issued) or asof>=start:
  return {"module":LINEUP_MODULE,"status":"unavailable","reason":"lineup_exposure_not_pregame"}
 teams=row.get("teams")
 if not isinstance(teams,dict) or fixture["home"] not in teams or fixture["away"] not in teams:
  return {"module":LINEUP_MODULE,"status":"unavailable","reason":"both_team_scenarios_required"}
 for team in (fixture["home"],fixture["away"]):
  side=teams[team]
  if not isinstance(side,dict) or side.get("status") not in ("conditional_replacement_scenario","no_observed_changes"):
   return {"module":LINEUP_MODULE,"status":"unavailable","reason":"lineup_scenario_not_source_attested:"+team}
  evidence=side.get("source_evidence") or {}
  if side.get("team_code")!=team or str(evidence.get("game_id"))!=str(fixture["game_id"]):
   return {"module":LINEUP_MODULE,"status":"unavailable","reason":"lineup_team_or_game_identity_mismatch:"+team}
  for source_name in ("current_lineup","previous_game_participation"):
   source=evidence.get(source_name) or {};digest=source.get("sha256")
   if not isinstance(source.get("url"),str) or not source["url"].startswith("https://") or not isinstance(digest,str) or not re.fullmatch(r"[a-f0-9]{64}",digest):
    return {"module":LINEUP_MODULE,"status":"unavailable","reason":"lineup_source_url_or_digest_missing:"+team+":"+source_name}
   try:captured=parse_utc(source.get("captured_at_utc"))
   except (TypeError,ValueError):return {"module":LINEUP_MODULE,"status":"unavailable","reason":"lineup_source_capture_time_missing:"+team+":"+source_name}
   if captured>parse_utc(issued) or captured>=start:
    return {"module":LINEUP_MODULE,"status":"unavailable","reason":"lineup_source_capture_not_pregame:"+team+":"+source_name}
  ids=side.get("projected_player_ids");out=side.get("out_of_projection_players");incoming=side.get("replacement_players")
  if not isinstance(ids,list) or len(ids)!=18 or any(type(pid) is not int or pid<=0 for pid in ids) or len(ids)!=len(set(ids)):
   return {"module":LINEUP_MODULE,"status":"unavailable","reason":"projected_player_identity_set_incomplete:"+team}
  if not isinstance(out,list) or not isinstance(incoming,list):
   return {"module":LINEUP_MODULE,"status":"unavailable","reason":"lineup_delta_players_missing:"+team}
  for player in out+incoming:
   if not isinstance(player,dict) or type(player.get("player_id")) is not int or player["player_id"]<=0 or not isinstance(player.get("name"),str) or not player["name"].strip():
    return {"module":LINEUP_MODULE,"status":"unavailable","reason":"lineup_delta_player_identity_missing:"+team}
  out_ids={player["player_id"] for player in out};incoming_ids={player["player_id"] for player in incoming};projected_ids=set(ids)
  if out_ids&projected_ids or not incoming_ids<=projected_ids or out_ids&incoming_ids:
   return {"module":LINEUP_MODULE,"status":"unavailable","reason":"lineup_delta_player_identity_mismatch:"+team}
  if side["status"]=="no_observed_changes" and (out or incoming):
   return {"module":LINEUP_MODULE,"status":"unavailable","reason":"no_change_status_conflicts_with_player_delta:"+team}
  if side["status"]=="conditional_replacement_scenario" and not (out or incoming):
   return {"module":LINEUP_MODULE,"status":"unavailable","reason":"empty_player_delta_cannot_adjust:"+team}
 if all(teams[team].get("status")=="no_observed_changes" for team in (fixture["home"],fixture["away"])):
  return {"module":LINEUP_MODULE,"status":"unavailable","reason":"no_observed_lineup_changes"}
 try:
  result=adjust_lineup_ml({"ml":{"home":baseline_home}},teams[fixture["home"]],teams[fixture["away"]],fixture["home"],fixture["away"])
 except (ValueError,KeyError,TypeError) as exc:
  return {"module":LINEUP_MODULE,"status":"unavailable","reason":"scenario_incomplete:"+str(exc)}
 return {"module":LINEUP_MODULE,"status":"applied_experimental","source_as_of_utc":asof.isoformat(),
  "baseline_probability_home":round(result["baseline_ml_home"],8),"scenario_probability_home":round(result["scenario_ml_home"],8),
  "scenario_probability_away":round(result["scenario_ml_away"],8),"probability_delta_home_percentage_points":round(result["delta_home_pp"],4),
  "adjusted_goal_expectations":result["adjusted_goals"],
  "evidence_teams":{team:teams[team]["source_evidence"] for team in (fixture["home"],fixture["away"])},
  "lineup_delta_players":{team:{"out_of_projection":teams[team]["out_of_projection_players"],"replacements":teams[team]["replacement_players"]} for team in (fixture["home"],fixture["away"])},
  "validated":False,"assumptions":["Historical goals/minute held constant under redistributed minutes.","Independent Poisson goals; home rate anchored to preceding model probability.","Out of projection is not treated as confirmed injury."]}
def _canonical_sha256(value):
 return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def _model_code_sha256():
 root=Path(__file__).resolve().parents[1]
 h=hashlib.sha256()
 for name in ("nhl/pulso_outcome_forecast_218.py","nhl/historical_target_walkforward.py","nhl/minute_adjusted_ml.py"):
  h.update(name.encode());h.update(b"\0");h.update((root/name).read_bytes());h.update(b"\0")
 return h.hexdigest()

def generate(fixtures,history,issued,source_sha256,schedule_context=None,lineup_exposure=None,
             code_revision=None,model_code_sha256=None,source_report_sha256=None,
             schedule_context_sha256=None,lineup_exposure_sha256=None):
 now=parse_utc(issued)
 schedule_index,context_asof=_schedule_index(schedule_context,issued)
 lineup_index,lineup_asof=_lineup_index(lineup_exposure,issued)
 code_digest=model_code_sha256 or _model_code_sha256()
 if len(source_sha256)!=64 or any(c not in "0123456789abcdef" for c in source_sha256):raise ValueError("Invalid verified digest")
 output=[];seen=set()
 for fixture in fixtures:
  gid=str(fixture["game_id"]);start=parse_utc(fixture["start_utc"])
  if gid in seen:raise ValueError("Duplicate fixture")
  seen.add(gid)
  if not now<start:continue
  context_row=schedule_index.get(gid)
  day=(context_row or {}).get("game_date") or fixture.get("game_date") or start.date().isoformat()
  date.fromisoformat(day)
  eligible=[r for r in history if r["date"]<day]
  if len(eligible)<200:continue
  training_data_sha256=_canonical_sha256(eligible)
  latest_training_event_date=max(r["date"] for r in eligible)
  globals_={k:defaultdict(int) for k in CATEGORIES}
  teams=defaultdict(lambda:{k:defaultdict(int) for k in CATEGORIES})
  for row in eligible:
   y=outcomes(row)
   for target,value in y.items():
    globals_[target][value]+=1
    teams["home:"+row["home"]][target][value]+=1
    teams["away:"+row["away"]][target][value]+=1
  rest=_rest_effect(fixture,context_row,context_asof,issued)
  lineup_row=lineup_index.get(gid)
  for market,cats in CATEGORIES.items():
   shrink,weight=PARAMS[market]
   probs=prediction(globals_,teams,fixture["home"],fixture["away"],market,shrink,weight)
   effect={"rest":{"module":REST_MODULE,"status":"not_used_for_market"},"lineup_availability":{"module":LINEUP_MODULE,"status":"not_used_for_market"}}
   model_version=VERSION
   if market=="ml":
    p_before=probs[cats.index("home")]
    if rest["status"]=="applied":
     z=math.log(max(1e-12,p_before)/max(1e-12,1-p_before))+rest["logit_adjustment"]
     p_after=1/(1+math.exp(-max(-30,min(30,z))))
     probs=[p_after,1-p_after]
     effect["rest"]={**rest,"probability_before":round(p_before,8),"probability_after":round(p_after,8),
      "probability_delta_percentage_points":round((p_after-p_before)*100,4)}
     model_version=REST_VERSION
    else:effect["rest"]=rest
    lineup=_lineup_effect(fixture,lineup_row,lineup_asof,issued,probs[cats.index("home")])
    if lineup.get("status")=="applied_experimental":
     p_after=lineup["scenario_probability_home"]
     probs=[p_after,1-p_after]
     model_version=REST_LINEUP_VERSION if effect["rest"].get("status")=="applied" else LINEUP_VERSION
    effect["lineup_availability"]=lineup
   record={"game_id":gid,"home":fixture["home"],"away":fixture["away"],
    "start_utc":fixture["start_utc"],"game_date":day,"prediction_as_of_utc":issued,"source_asof_utc":issued,
    "source_url":SOURCE,"model_version":model_version if market=="ml" else VERSION,"market":market,
    "probabilities":dict(zip(cats,probs)),"module_effects":effect,"odds_used_in_model":False,
    "point_in_time_sources_verified":True,"historical_labels_sha256":source_sha256,
    "historical_prior_date_games":len(eligible),"official":False,
    "model_provenance":{
     "model_code_revision":code_revision,
     "model_code_sha256":code_digest,
     "training_data_sha256":training_data_sha256,
     "historical_labels_sha256":source_sha256,
     "latest_training_event_date":latest_training_event_date,
     "training_cutoff_game_date_exclusive":day,
     "predictor_input_sha256":_canonical_sha256({
      "fixture":fixture,"schedule_context":context_row,
      "lineup_exposure":lineup_index.get(gid)
     }),
     "source_report_sha256":source_report_sha256,
     "schedule_context_sha256":schedule_context_sha256,
     "lineup_exposure_sha256":lineup_exposure_sha256,
     "odds_used_in_model":False
    }}
   output.append(freeze_prediction(record))
 return output
def main():
 p=argparse.ArgumentParser()
 for key in ("report","labels","manifest","out-dir"):p.add_argument("--"+key,required=True)
 p.add_argument("--schedule-context")
 p.add_argument("--lineup-exposure")
 p.add_argument("--code-revision")
 a=p.parse_args()
 report_path=Path(a.report);report=json.loads(report_path.read_text())
 schedule_path=Path(a.schedule_context) if a.schedule_context else None
 lineup_path=Path(a.lineup_exposure) if a.lineup_exposure else None
 if report.get("data_kind")!="source_readiness_only" or report.get("official_predictions")!=0:raise ValueError("Unverified fixture report")
 path=Path(a.labels);sha=hashlib.sha256(path.read_bytes()).hexdigest()
 manifest=json.loads(Path(a.manifest).read_text())
 if manifest.get("games")!=2811 or manifest.get("sha256")!=sha:raise ValueError("Source digest mismatch")
 with path.open(newline="") as file:rows=list(csv.DictReader(file))
 if len(rows)!=2811:raise ValueError("Incorrect label collection")
 issued=datetime.now(timezone.utc).isoformat()
 schedule_context=json.loads(schedule_path.read_text()) if schedule_path else None
 lineup_exposure=json.loads(lineup_path.read_text()) if lineup_path else None
 frozen=generate(
  report["games"],rows,issued,sha,schedule_context,lineup_exposure,
  code_revision=a.code_revision,
  source_report_sha256=hashlib.sha256(report_path.read_bytes()).hexdigest(),
  schedule_context_sha256=hashlib.sha256(schedule_path.read_bytes()).hexdigest() if schedule_path else None,
  lineup_exposure_sha256=hashlib.sha256(lineup_path.read_bytes()).hexdigest() if lineup_path else None
 )
 dest=Path(a.out_dir);dest.mkdir(parents=True,exist_ok=True)
 for f in frozen:
  record=f["record"];name=f'{record["game_id"]}-{record["market"]}.json'
  path=dest/name
  if path.exists():raise FileExistsError(name)
  path.write_text(json.dumps(f,indent=2))
 print(json.dumps({"model_versions":sorted({x["record"]["model_version"] for x in frozen}),"fixtures":len({x["record"]["game_id"] for x in frozen}),"frozen_market_forecasts":len(frozen),"official":False}))
if __name__=="__main__":main()
