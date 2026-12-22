"""Publish NBA baseline plus a separately labeled injury research scenario."""
import argparse,hashlib,json,math
from pathlib import Path
from multisport.module_effects import build_effect
from datetime import datetime

def digest(value):
 return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

MODULE_STAGES = {
 'official_injury_report':'injury', 'injury_source_reconciliation':'injury',
 'rotation_minutes':'injury', 'availability_impact':'injury',
 'starting_lineups':'injury', 'player_matchups':'matchup',
 'travel_time_zones':'travel',
}
def _evidence_records(value):
 rows=[];seen=set()
 def visit(node,depth=0):
  if depth>8:return
  if isinstance(node,dict):
   source=node.get('source_url') or node.get('source') or node.get('url')
   observed=node.get('observed_at_utc') or node.get('captured_at_utc') or node.get('reported_at_utc')
   if source is not None or observed is not None:
    item={}
    if isinstance(source,str) and source.strip():item['source']=source.strip()
    if isinstance(observed,str) and observed.strip():item['observed_at_utc']=observed.strip()
    if item:
     key=json.dumps(item,sort_keys=True,separators=(',',':'))
     if key not in seen:seen.add(key);rows.append(item)
   for child in node.values():
    if isinstance(child,(dict,list)):visit(child,depth+1)
  elif isinstance(node,list):
   for child in node:visit(child,depth+1)
 visit(value)
 return rows[:40]

def build(snapshot,run_id,module_context=None,injury_adjustment=None,travel_adjustment=None,matchup_adjustment=None,player_stat_projections=None,score_audit=None,rotowire_context=None):
 body={k:v for k,v in snapshot.items() if k!='content_sha256'}
 snapshot_digest=digest(body)
 if snapshot.get('content_sha256')!=snapshot_digest:raise ValueError('Snapshot digest mismatch')
 at=datetime.fromisoformat(snapshot['created_at_utc'].replace('Z','+00:00'));seen=set()
 if at.tzinfo is None:raise ValueError('Missing timestamp timezone')
 module_context=module_context or {}
 if module_context and module_context.get('snapshot_sha256')!=snapshot_digest:raise ValueError('Module context / snapshot mismatch')
 if module_context:
  module_body={k:v for k,v in module_context.items() if k!='content_sha256'}
  if module_context.get('content_sha256')!=digest(module_body):raise ValueError('Module context digest mismatch')
 module_games=module_context.get('games',{})
 market_games={}
 if rotowire_context:
  raw_markets=rotowire_context.get('market_contexts',{})
  if not isinstance(raw_markets,dict):raise ValueError('Invalid RotoWire market contexts')
  for gid,market in raw_markets.items():
   fixture=next((r for r in snapshot['predictions'] if str(r['game_id'])==str(gid)),None)
   if not fixture or not isinstance(market,dict):continue
   if market.get('source_provider')!='rotowire' or market.get('display_only') is not True or market.get('model_input') is not False:continue
   if market.get('source_url')!='https://www.rotowire.com/basketball/nba-lineups.php':continue
   try:observed=datetime.fromisoformat(str(market['observed_at_utc']).replace('Z','+00:00'))
   except (KeyError,ValueError,TypeError):continue
   tip=datetime.fromisoformat(str(fixture['tipoff_utc']).replace('Z','+00:00'))
   if observed.tzinfo is None or tip.tzinfo is None or observed>=tip:continue
   safe={'source_provider':'rotowire','source_url':market['source_url'],'observed_at_utc':market['observed_at_utc'],'display_only':True,'model_input':False}
   ml=market.get('moneyline')
   if isinstance(ml,dict) and ml.get('team') in (fixture['home_team'],fixture['away_team']) and type(ml.get('american_odds')) is int and ml['american_odds']!=0:
    safe['moneyline']={'team':ml['team'],'american_odds':ml['american_odds']}
   spread=market.get('spread')
   if isinstance(spread,dict) and spread.get('team') in (fixture['home_team'],fixture['away_team']) and type(spread.get('points')) in (int,float) and math.isfinite(spread['points']):
    safe['spread']={'team':spread['team'],'points':spread['points']}
   total=market.get('total_points')
   if type(total) in (int,float) and math.isfinite(total) and total>0:safe['total_points']=total
   refs=market.get('referees')
   if isinstance(refs,list):safe['referees']=[x.strip() for x in refs[:3] if isinstance(x,str) and x.strip()]
   market_games[str(gid)]=safe
 adjustment_games={}
 if injury_adjustment:
  adjustment_body={k:v for k,v in injury_adjustment.items() if k!='content_sha256'}
  if injury_adjustment.get('content_sha256')!=digest(adjustment_body):raise ValueError('Injury adjustment digest mismatch')
  if injury_adjustment.get('snapshot_sha256')!=snapshot_digest:raise ValueError('Injury adjustment / snapshot mismatch')
  if injury_adjustment.get('calibrated') is not False or injury_adjustment.get('production_approved') is not False:
   raise ValueError('Research injury scenario must stay uncalibrated and unapproved')
  adjustment_games={str(row['game_id']):row for row in injury_adjustment.get('games',[])}
  if len(adjustment_games)!=len(injury_adjustment.get('games',[])) or set(adjustment_games)!={str(row['game_id']) for row in snapshot['predictions']}:
   raise ValueError('Injury adjustment must cover the full slate exactly')
 travel_games={}
 if travel_adjustment:
  travel_body={k:v for k,v in travel_adjustment.items() if k!='content_sha256'}
  if travel_adjustment.get('content_sha256')!=digest(travel_body):raise ValueError('Travel adjustment digest mismatch')
  if travel_adjustment.get('snapshot_sha256')!=snapshot_digest:raise ValueError('Travel adjustment / snapshot mismatch')
  if travel_adjustment.get('calibrated') is not False or travel_adjustment.get('production_approved') is not False:
   raise ValueError('Research travel scenario must stay uncalibrated and unapproved')
  travel_games={str(row['game_id']):row for row in travel_adjustment.get('games',[])}
  if len(travel_games)!=len(travel_adjustment.get('games',[])) or set(travel_games)!={str(row['game_id']) for row in snapshot['predictions']}:
   raise ValueError('Travel adjustment must cover the full slate exactly')
 matchup_games={}
 if matchup_adjustment:
  matchup_body={k:v for k,v in matchup_adjustment.items() if k!='content_sha256'}
  if matchup_adjustment.get('content_sha256')!=digest(matchup_body):raise ValueError('Matchup adjustment digest mismatch')
  if matchup_adjustment.get('snapshot_sha256')!=snapshot_digest:raise ValueError('Matchup adjustment / snapshot mismatch')
  if matchup_adjustment.get('calibrated') is not False or matchup_adjustment.get('production_approved') is not False:
   raise ValueError('Research matchup scenario must stay uncalibrated and unapproved')
  matchup_games={str(row['game_id']):row for row in matchup_adjustment.get('games',[])}
  if len(matchup_games)!=len(matchup_adjustment.get('games',[])) or set(matchup_games)!={str(row['game_id']) for row in snapshot['predictions']}:
   raise ValueError('Matchup adjustment must cover the full slate exactly')
 score_games={};score_audit_status='not_provided';score_audit_warning=None
 if score_audit:
  audit_rows=score_audit.get('games',[])
  audit_games={str(item['game_id']):item for item in audit_rows if isinstance(item,dict) and 'game_id' in item}
  frozen_games={str(row['game_id']):row for row in snapshot['predictions']}
  safe_flags=(score_audit.get('no_odds_input') is True
              and score_audit.get('sporting_adjustment_applied') is False
              and score_audit.get('probability_adjustment_authorized',False) is False
              and all(item.get('probability_adjustment_authorized') is False for item in audit_rows))
  same_slate=(len(audit_games)==len(audit_rows) and set(audit_games)==set(frozen_games))
  same_baseline=same_slate and all(
   audit_games[gid].get('home_team')==row.get('home_team')
   and audit_games[gid].get('away_team')==row.get('away_team')
   and all(type(audit_games[gid].get(key)) in (int,float)
           and math.isclose(audit_games[gid][key],row.get(key,-1),rel_tol=0,abs_tol=1e-12)
           for key in ('elo_p_home','challenger_p_home','hybrid_p_home'))
   for gid,row in frozen_games.items())
  if not safe_flags or not same_slate:
   score_audit_status='skipped_incompatible'
   score_audit_warning='La auditoría de puntos no coincide con la cartelera o no demuestra que sea solo informativa; se publicó el pronóstico sin esa auditoría.'
  elif score_audit.get('snapshot_sha256')==snapshot_digest:
   score_games=audit_games;score_audit_status='accepted_snapshot_match'
  elif same_baseline:
   score_games=audit_games;score_audit_status='accepted_same_baseline'
  else:
   score_audit_status='skipped_incompatible'
   score_audit_warning='La auditoría pertenece a otro snapshot o sus probabilidades base difieren; se publicó el pronóstico sin esa auditoría.'
 player_stat_games={}
 if player_stat_projections:
  projection_body={k:v for k,v in player_stat_projections.items() if k!='content_sha256'}
  if player_stat_projections.get('content_sha256')!=digest(projection_body):raise ValueError('Player stat projections digest mismatch')
  if player_stat_projections.get('snapshot_sha256')!=snapshot_digest:raise ValueError('Player stat projections / snapshot mismatch')
  if player_stat_projections.get('calibrated') is not False or player_stat_projections.get('probabilities_adjusted') is not False:
   raise ValueError('Player stat projections must remain descriptive and not alter win probabilities')
  player_stat_games=player_stat_projections.get('games',{})
  if set(player_stat_games)!={str(row['game_id']) for row in snapshot['predictions']}:
   raise ValueError('Player stat projections must cover the full slate')
 for row in snapshot['predictions']:
  gid=str(row['game_id']);start=datetime.fromisoformat(row['tipoff_utc'].replace('Z','+00:00'))
  if gid in seen or start<=at or row['home_team']==row['away_team']:raise ValueError('Invalid pregame fixture')
  seen.add(gid)
  for key in ('elo_p_home','challenger_p_home','hybrid_p_home'):
   p=row[key]
   if type(p) not in (int,float) or not math.isfinite(p) or not 0<p<1:raise ValueError('Invalid probability')
 predictions=[]
 probability_traces={}
 for row in snapshot['predictions']:
  gid=str(row['game_id']);copy=dict(row)
  baseline=row['hybrid_p_home']
  # The canonical Base is the frozen guardrail-selected hybrid, consistently
  # available even when no sporting research candidate exists.
  copy['statistical_baseline_p_home']=baseline
  copy['statistical_baseline_p_away']=1.0-baseline
  modules=json.loads(json.dumps(module_games.get(gid,{}))) if module_context else {}
  candidate=adjustment_games.get(gid)
  official_candidate=candidate
  selected_secondary=False
  if candidate:
   secondary=candidate.get('multi_source_scenario')
   if (isinstance(secondary,dict) and secondary.get('status') in ('research_scenario','partial_research_scenario')
       and (secondary.get('secondary_provider_out_count',0)>0
            or secondary.get('secondary_consensus_out_count',0)>0)):
    candidate=secondary
    selected_secondary=True
  model_home=baseline
  probability_stages=[]
  injury_applied=False;travel_applied=False;matchup_applied=False
  travel=travel_games.get(gid)
  matchup=matchup_games.get(gid)
  if candidate:
   if not math.isclose(candidate.get('base_home_probability',-1),baseline,rel_tol=0,abs_tol=1e-12):
    raise ValueError('Injury scenario baseline differs from frozen forecast')
   copy['injury_probability_scenario']=candidate
   if selected_secondary:copy['official_only_injury_scenario']=official_candidate
   copy['statistical_baseline_p_home']=baseline
   copy['statistical_baseline_p_away']=1.0-baseline
   if candidate.get('status') in ('research_scenario','partial_research_scenario'):
    home=candidate.get('injury_adjusted_home_probability');away=candidate.get('injury_adjusted_away_probability')
    if (type(home) not in (int,float) or type(away) not in (int,float)
        or not math.isfinite(home) or not math.isfinite(away)
        or not 0<home<1 or not 0<away<1 or not math.isclose(home+away,1,rel_tol=0,abs_tol=1e-10)):
     raise ValueError('Invalid injury research probability')
    prior_model_home=model_home
    model_home=home;injury_applied=True
    probability_stages.append({"stage":"injury","applied":True,"home_probability_before":prior_model_home,"home_probability_after":model_home,"delta_percentage_points":round((model_home-prior_model_home)*100.0,6)})
    official_used=(candidate.get('official_out_count',0)>0 or any(
     team.get('official_out_count',0)>0 for team in candidate.get('teams',{}).values()))
    secondary_used=(candidate.get('secondary_provider_out_count',0)>0 or candidate.get('secondary_consensus_out_count',0)>0)
    for key in ('official_injury_report','injury_source_reconciliation','rotation_minutes','availability_impact'):
     module=modules.get(key)
     if not isinstance(module,dict):continue
     if key=='official_injury_report':
      module['affects_prediction']=official_used;module['entered_prediction']=official_used
      if official_used:
       module['status']='research_scenario'
       module['detail']='Bajas OUT del informe oficial entran en el escenario experimental de minutos y producción.'
     elif key=='injury_source_reconciliation':
      module['affects_prediction']=secondary_used;module['entered_prediction']=secondary_used
      if secondary_used:
       module['status']='research_scenario'
       module['detail']='Bajas OUT con identidad validada de CBS Sports o ESPN, sin desacuerdo entre fuentes, entran en el escenario experimental; se conserva si la evidencia vino de una o ambas fuentes.'
     else:
      module['status']='research_scenario';module['affects_prediction']=True;module['entered_prediction']=True
      module['detail']='La disponibilidad, minutos redistribuidos y producción histórica modifican este candidato; escenario experimental no calibrado.'
    lineup_used=any(type(team.get('lineup_role_weights_applied')) is int and team.get('lineup_role_weights_applied')>0 for team in candidate.get('teams',{}).values())
    if lineup_used:
     module=modules.get('starting_lineups')
     if isinstance(module,dict):
      module['status']='research_scenario';module['affects_prediction']=True;module['entered_prediction']=True
      module['detail']='El quinteto RotoWire, observado antes del partido, cambia el reparto de minutos usando el historial de cada jugador cuando fue titular; efecto experimental.'
  if matchup:
   if not math.isclose(matchup.get('base_home_probability',-1),baseline,rel_tol=0,abs_tol=1e-12):
    raise ValueError('Matchup scenario baseline differs from frozen forecast')
   copy['player_matchup_probability_scenario']=matchup
   if matchup.get('status')=='research_scenario' and matchup.get('applied') is True:
    delta=matchup.get('log_odds_delta')
    expected=matchup.get('adjusted_home_probability')
    standalone=1.0/(1.0+math.exp(-(math.log(baseline/(1.0-baseline))+delta))) if type(delta) in (int,float) and abs(delta)<=0.15 else None
    if (standalone is None or type(expected) not in (int,float) or not math.isfinite(expected)
        or not 0<expected<1 or not math.isclose(standalone,expected,rel_tol=0,abs_tol=1e-8)):
     raise ValueError('Invalid bounded matchup research probability')
    prior_model_home=model_home
    model_home=1.0/(1.0+math.exp(-(math.log(prior_model_home/(1.0-prior_model_home))+delta)))
    probability_stages.append({"stage":"matchup","applied":True,"home_probability_before":prior_model_home,"home_probability_after":model_home,"delta_percentage_points":round((model_home-prior_model_home)*100.0,6)})
    matchup_applied=not math.isclose(model_home,prior_model_home,rel_tol=0,abs_tol=1e-12)
    module=modules.get('player_matchups')
    if isinstance(module,dict):
     module['status']='research_scenario';module['affects_prediction']=matchup_applied;module['entered_prediction']=matchup_applied
     module['detail']='El historial de cruces atacante-defensor y el quinteto por posición modifican este candidato; la asignación futura es estimada, no confirmada, y sigue experimental.'
  if travel:
   copy['travel_probability_scenario']=travel
   if travel.get('status')=='research_scenario' and travel.get('applied') is True:
    delta=travel.get('log_odds_delta')
    if type(delta) not in (int,float) or not math.isfinite(delta) or abs(delta)>0.2:
     raise ValueError('Invalid bounded travel log-odds adjustment')
    prior_model_home=model_home
    model_home=1.0/(1.0+math.exp(-(math.log(prior_model_home/(1.0-prior_model_home))+delta)))
    probability_stages.append({"stage":"travel","applied":True,"home_probability_before":prior_model_home,"home_probability_after":model_home,"delta_percentage_points":round((model_home-prior_model_home)*100.0,6)})
    travel_applied=not math.isclose(model_home,prior_model_home,rel_tol=0,abs_tol=1e-12)
    module=modules.get('travel_time_zones')
    if isinstance(module,dict):
     module['status']='research_scenario';module['affects_prediction']=travel_applied;module['entered_prediction']=travel_applied
     module['detail']='El viaje y el cambio horario modifican este candidato porque el ajuste superó una validación cronológica separada; sigue experimental.'
  if candidate or travel or matchup:
   copy['model_p_home']=model_home
   copy['model_p_away']=1.0-model_home
   applied=[name for name,used in (('injury',injury_applied),('matchup',matchup_applied),('travel',travel_applied)) if used]
   status_by_source={'injury':'injury_adjusted_research_candidate','matchup':'matchup_adjusted_research_candidate','travel':'travel_adjusted_research_candidate'}
   copy['model_probability_status']=status_by_source[applied[0]] if len(applied)==1 else 'combined_research_candidate' if applied else 'baseline_only'
   copy['probability_adjustments_applied']=applied
   copy['model_probability_calibrated']=False
  if player_stat_projections:copy['player_stat_projections']=player_stat_games[gid]
  if gid in market_games:copy['market_context']=market_games[gid]
  if gid in score_games:
   score=score_games[gid];home_points=score.get('projected_home_points');away_points=score.get('projected_away_points')
   if type(home_points) in (int,float) and type(away_points) in (int,float) and math.isfinite(home_points) and math.isfinite(away_points):
    copy['point_projection']={'home_points':home_points,'away_points':away_points,'source':'probability_score_audit_exploratory_matchup_heuristic','created_at_utc':snapshot['created_at_utc'],'experimental':True,'calibrated':False,'model_probability_input':False}
  if module_context:
   joint=modules.get('joint_score_669',{}).get('data')
   if joint:
    if (joint.get('no_odds_input') is not True or joint.get('calibrated') is not False
        or joint.get('production_approved') is not False or joint.get('model_probability_input') is not False
        or str(joint.get('game_id'))!=gid or joint.get('tipoff_utc')!=row['tipoff_utc']
        or joint.get('input_snapshot_at_utc')!=snapshot['created_at_utc']):
     raise ValueError('Joint score research must remain tied to the frozen fixture and unapproved')
    # Dedicated shadow output; never overwrite either selected ML route.
    copy['joint_score_research']=joint
   copy['supporting_modules']=modules
   effect_rows=[]
   stage_by_name={row.get('stage'):row for row in probability_stages}
   entered_by_stage={}
   for module_id,module in modules.items():
    stage_name=MODULE_STAGES.get(module_id)
    if stage_name and isinstance(module,dict) and module.get('entered_prediction') is True:
     entered_by_stage.setdefault(stage_name,[]).append(module_id)
   for module_id,module in modules.items():
    if not isinstance(module,dict):continue
    entered=module.get('entered_prediction') is True
    raw_status=module.get('status')
    effect_status=("applied_baseline" if entered and module_id=="statistical_baseline" else
                   "applied_experimental" if entered else
                   "not_applicable" if raw_status=="not_applicable" else
                   "blocked" if raw_status in ("blocked","failed","error") else
                   "missing" if raw_status in ("pending","missing","unavailable","not_captured") else
                   "captured_not_used")
    stage_name=MODULE_STAGES.get(module_id)
    stage=stage_by_name.get(stage_name)
    stage_delta=stage.get('delta_percentage_points') if stage else None
    stage_members=entered_by_stage.get(stage_name,[]) if stage_name else []
    uniquely_attributable=bool(entered and stage and len(stage_members)==1)
    evidence_rows=_evidence_records(module)
    effect=build_effect(
     module_id,effect_status,entered_prediction=entered,
     target_markets=["moneyline"],
     probability_before=stage.get('home_probability_before') if uniquely_attributable else None,
     probability_after=stage.get('home_probability_after') if uniquely_attributable else None,
     evidence=evidence_rows,
     validation_state="experimental" if effect_status=="applied_experimental" else "not_evaluated",
     reason=module.get("detail") or module.get("reason"))
    effect["candidate_stage"]=stage_name
    effect["effect_attribution"]="module_stage" if uniquely_attributable else ("shared_stage" if entered and stage else "unattributed")
    effect["probability_changed"]=bool(entered and stage and abs(float(stage_delta or 0.0))>1e-12)
    effect["shared_stage_delta_percentage_points"]=stage_delta if entered and stage and len(stage_members)>1 else None
    effect_rows.append(effect)
   copy['module_effects']=effect_rows
  if candidate or travel or matchup:
   copy['probability_adjustment_summary']={
    "baseline_probability":baseline,"candidate_probability":model_home,
    "delta_percentage_points":round((model_home-baseline)*100.0,6),
    "adjustments_applied":[name for name,used in (('injury',injury_applied),('matchup',matchup_applied),('travel',travel_applied)) if used],
    "validation_state":"experimental","calibrated":False}
  # A game-level ledger distinguishes collection, research participation, and the
  # probability that was actually selected for display and prospective scoring.
  trace_modules=[]
  stage_by_name={row.get('stage'):row for row in probability_stages}
  entered_by_stage={}
  for module_id,module in modules.items():
   stage_name=MODULE_STAGES.get(module_id)
   if stage_name and isinstance(module,dict) and module.get('entered_prediction') is True:
    entered_by_stage.setdefault(stage_name,[]).append(module_id)
  for module_id,module in modules.items():
   if not isinstance(module,dict):continue
   stage_name=MODULE_STAGES.get(module_id)
   stage=stage_by_name.get(stage_name)
   stage_members=entered_by_stage.get(stage_name,[]) if stage_name else []
   entered=module.get('entered_prediction') is True
   records=_evidence_records(module)
   stage_delta=stage.get('delta_percentage_points') if stage else None
   if not entered:effect_state="not_entered"
   elif not stage:effect_state="entered_no_probability_stage"
   elif abs(float(stage_delta or 0.0))<=1e-12:effect_state="entered_zero_delta"
   else:effect_state="entered_shared_stage" if len(stage_members)>1 else "entered_stage"
   trace_modules.append({
    "module_id":module_id,"capture_status":module.get('status') or "not_reported",
    "evidence_present":bool(records),"evidence":records,"candidate_stage":stage_name,
    "entered_research_candidate":entered,"effect_state":effect_state,
    "probability_changed":bool(entered and stage and abs(float(stage_delta or 0.0))>1e-12),
    "stage_delta_percentage_points":stage_delta if entered and stage else None,
    "delta_percentage_points":stage_delta if entered and stage and len(stage_members)==1 else None,
    "effect_attribution":"shared_stage" if entered and stage and len(stage_members)>1 else ("module_stage" if entered and stage else "unattributed"),
    "validation_state":"experimental" if entered else "not_evaluated",
    "detail":module.get('detail') or module.get('reason')})
  trace_candidate=model_home
  trace_calibrated=False
  trace_selected=trace_candidate if trace_calibrated else baseline
  probability_traces[gid]={
   "schema":"nba_game_probability_trace_v1",
   "baseline":{"home_probability":baseline,"away_probability":1.0-baseline,"source":"frozen_hybrid_baseline"},
   "statistical_models":{"elo_home_probability":row.get("elo_p_home"),
    "challenger_home_probability":row.get("challenger_p_home"),
    "selected_base_route":row.get("hybrid_route")},
   "research_candidate":{"home_probability":trace_candidate,"away_probability":1.0-trace_candidate,
    "delta_from_baseline_percentage_points":round((trace_candidate-baseline)*100.0,6),
    "calibrated":trace_calibrated,"validation_state":"experimental" if probability_stages else "not_evaluated"},
   "stages":probability_stages,
   "joint_score_research":copy.get("joint_score_research"),
   "inputs":trace_modules,
   "selected_for_display_and_scoring":{"source":"research_candidate" if trace_calibrated else "frozen_hybrid_baseline",
    "home_probability":trace_selected,"away_probability":1.0-trace_selected,
    "delta_from_baseline_percentage_points":round((trace_selected-baseline)*100.0,6),
    "reason":"challenger_not_calibrated_or_approved" if not trace_calibrated else "candidate_validated"},
   "postmortem_ledger":"nba/learning/prediction_traces/run-"+str(run_id)+".json"}
  predictions.append(copy)
 research_count=sum(row.get('model_probability_status') in ('injury_adjusted_research_candidate','matchup_adjusted_research_candidate','travel_adjusted_research_candidate','combined_research_candidate') for row in predictions)
 return dict(kind='nba_pulso_research_publication_v1',run_id=str(run_id),snapshot_sha256=snapshot_digest,created_at_utc=snapshot['created_at_utc'],predictions=predictions,probability_traces=probability_traces,calibrated=False,availability_and_lineups_included=bool(module_context),modules_change_probabilities=research_count>0,research_scenarios_affect_probabilities=research_count,score_audit_status=score_audit_status,score_audit_warning=score_audit_warning,source='frozen_nba_prospective_snapshot')

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--snapshot',required=True);p.add_argument('--run-id',required=True);p.add_argument('--output',required=True);p.add_argument('--module-context');p.add_argument('--injury-adjustment');p.add_argument('--travel-adjustment');p.add_argument('--matchup-adjustment');p.add_argument('--player-stat-projections');p.add_argument('--score-audit');p.add_argument('--rotowire-context');a=p.parse_args();out=Path(a.output);out.parent.mkdir(parents=True,exist_ok=True);context=json.loads(Path(a.module_context).read_text()) if a.module_context else None;adjustment=json.loads(Path(a.injury_adjustment).read_text()) if a.injury_adjustment else None;travel=json.loads(Path(a.travel_adjustment).read_text()) if a.travel_adjustment else None;matchup=json.loads(Path(a.matchup_adjustment).read_text()) if a.matchup_adjustment else None;stats=json.loads(Path(a.player_stat_projections).read_text()) if a.player_stat_projections else None;score=json.loads(Path(a.score_audit).read_text()) if a.score_audit and Path(a.score_audit).is_file() else None;markets=json.loads(Path(a.rotowire_context).read_text()) if a.rotowire_context and Path(a.rotowire_context).is_file() else None;snapshot=json.loads(Path(a.snapshot).read_text());publication=build(snapshot,a.run_id,context,adjustment,travel,matchup,stats,score,markets)
 from prospective_tracking_670 import issue, clock
 publication['tracking_issue_670']=issue(snapshot,publication,clock())
 out.write_text(json.dumps(publication,indent=2,allow_nan=False))

