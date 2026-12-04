"""Dated, repeatable NHL final-outcome audit. Never trains or promotes models."""
import argparse,gzip,hashlib,html,json,math,re,urllib.request
from collections import defaultdict
from datetime import datetime,timedelta,timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from nhl.historical_target_walkforward import CATEGORIES
from nhl.historical_postgame_labels import labels as reconstruct_sorted
from nhl.pulso_official_outcome_audit_219 import label_from_pbp
from nhl.pulso_collective_audit_208 import freeze_prediction,brier
from nhl.pulso_pregame_v7 import parse_utc
from nhl.pulso_prospective_compare_242 import collect_challenger,final_scores,evaluate as paired_evaluate

TZ=ZoneInfo('America/Santiago')
BASE='https://api-web.nhle.com/v1/'
GAMECENTER_REPORT_CODES=(
 ('game_summary','GS'),('event_summary','ES'),('full_play_by_play','PL'),
 ('faceoff_comparison','FC'),('faceoff_summary','FS'),
 ('time_on_ice_away','TV'),('time_on_ice_home','TH'),
 ('shot_report','SS'),('roster_report','RO'))
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
def read(path):return json.loads(Path(path).read_text())
def write(path,value):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value,indent=2,ensure_ascii=False)+'\n')
def fetch_json(url):
 with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'PULSO-NHL-Postmortem/1.0'}),timeout=25) as response:return json.load(response)
def local_day(value):return parse_utc(value).astimezone(TZ).date().isoformat()
def original_forecasts(repo,day):
 selected={};paths={};count=0
 legacy=[]
 for path in sorted((Path(repo)/'frontend/data/nhl-forecasts').glob('run-*/*.json')):
  envelope=read(path);row=envelope.get('record',{})
  if local_day(row['start_utc'])!=day:continue
  if envelope.get('frozen') is not True or freeze_prediction(row)['sha256']!=envelope.get('sha256'):raise ValueError('Invalid frozen forecast: '+str(path))
  if row.get('official') is not False or row.get('odds_used_in_model') is not False:raise ValueError('Not an experimental odds-free forecast')
  legacy.append((envelope,str(path.relative_to(repo))))
 archive_root=Path(repo)/'frontend/data/forecast_archive/nhl'
 archived=[]
 for path in sorted(archive_root.rglob('*.json')) if archive_root.exists() else []:
  snapshot=read(path)
  if snapshot.get('sport')!='nhl' or snapshot.get('emission_kind')!='pregame':continue
  events=snapshot.get('events')
  if not isinstance(events,list):continue
  matching=[event for event in events if event.get('start_utc') and local_day(event['start_utc'])==day]
  if not matching:continue
  content_sha=snapshot.get('content_sha256')
  content={k:v for k,v in snapshot.items() if k!='content_sha256'}
  if not content_sha or digest(content)!=content_sha:raise ValueError('Invalid NHL forecast archive content hash: '+str(path))
  if snapshot.get('source_input_declares_no_odds') is not True or snapshot.get('odds_used_in_sport_model') is not False:
   continue
  model_output=snapshot.get('source_model_output')
  if not isinstance(model_output,dict):continue
  output_sha=snapshot.get('source_output_sha256')
  output_core={k:v for k,v in model_output.items() if k!='source_output_sha256'}
  if snapshot.get('source_output_sha256_scope')=='event' and (not output_sha or digest(output_core)!=output_sha):
   raise ValueError('Invalid NHL archived model-output hash: '+str(path))
  provenance=snapshot.get('model_provenance') or {}
  source_asof=provenance.get('predictor_input_as_of_utc') or snapshot.get('as_of_utc')
  issued=snapshot.get('emitted_at_utc') or snapshot.get('as_of_utc')
  if not source_asof or not issued or parse_utc(source_asof)>parse_utc(issued):
   raise ValueError('Invalid NHL archive forecast timing: '+str(path))
  for event in matching:
   forecast=event.get('forecast')
   if not isinstance(forecast,dict) or not isinstance(forecast.get('probabilities'),dict):continue
   event_id=str(event.get('event_id') or '')
   if str(model_output.get('event_id') or '')!=event_id:continue
   start=event['start_utc']
   if model_output.get('start_utc') and parse_utc(model_output['start_utc'])!=parse_utc(start):
    raise ValueError('NHL archive forecast start mismatch: '+event_id)
   home=model_output.get('home_team');away=model_output.get('away_team')
   participants=event.get('participants')
   if not home or not away or (participants and [str(home),str(away)]!=[str(x) for x in participants]):
    raise ValueError('NHL archive forecast teams mismatch: '+event_id)
   probabilities=forecast['probabilities']
   if set(probabilities)!={'home','away'} or any(type(probabilities[k]) not in (int,float) or not math.isfinite(probabilities[k]) or probabilities[k]<0 or probabilities[k]>1 for k in ('home','away')) or abs(sum(probabilities.values())-1)>1e-6:
    raise ValueError('Invalid NHL archived ML probabilities: '+event_id)
   if parse_utc(issued)>=parse_utc(start):raise ValueError('Postgame NHL archived forecast: '+event_id)
   team_stats=model_output.get('official_team_stats') or {}
   source_url=next((team_stats.get(side,{}).get('source_url') for side in ('home','away') if team_stats.get(side,{}).get('source_url')), 'https://api-web.nhle.com/v1/')
   model=forecast.get('model_version') or snapshot.get('source_revision') or 'unknown'
   verified=snapshot.get('verified_point_in_time_source') is True
   market_evidence=archived_market_evidence(model_output,event_id,str(home),str(away),start,issued)
   market_odds_evidence=archived_two_way_odds(model_output,event_id,str(home),str(away),start,issued)
   record={'game_id':event_id,'home':str(home),'away':str(away),'start_utc':start,
    'prediction_as_of_utc':issued,'source_asof_utc':source_asof,'source_url':source_url,
    'model_version':model,'market':'ml','probabilities':probabilities,
    'odds_used_in_model':False,'official':False,'point_in_time_sources_verified':verified,
    'forecast_source_classification':forecast.get('source_classification') or 'archived_model_output',
    'source_archive_content_sha256':content_sha,'source_output_sha256':output_sha,
    'market_evidence':market_evidence,'market_odds_evidence':market_odds_evidence}
   envelope={'record':record,'sha256':digest({'archive_content_sha256':content_sha,'source_output_sha256':output_sha,'event_id':event_id}),
    'frozen':True,'source_kind':'forecast_archive','archive_content_sha256':content_sha,
    'source_output_sha256':output_sha,'point_in_time_sources_verified':verified}
   archived.append((envelope,str(path.relative_to(repo))))
 for envelope,path in legacy+archived:
  row=envelope['record']
  if row.get('official') is not False or row.get('odds_used_in_model') is not False:raise ValueError('Not an experimental odds-free forecast')
  key=(str(row['game_id']),row['model_version'],row['market'])
  if key not in selected or parse_utc(row['prediction_as_of_utc'])<parse_utc(selected[key]['record']['prediction_as_of_utc']):
   selected[key]=envelope;paths[key]=path
 count=len(legacy)+len(archived)
 return selected,paths,count


def archived_market_evidence(model_output,event_id,home,away,start,issued):
 evidence=model_output.get('rotowire_pregame_evidence') if isinstance(model_output,dict) else None
 base={'provider':'RotoWire','favorite_team':None,'quoted_team':None,'american_odds':None,
       'captured_at_utc':None,'source_url':None,'status':'not_captured'}
 if not isinstance(evidence,dict):return base
 base['source_url']=(evidence.get('source') or {}).get('url')
 base['captured_at_utc']=(evidence.get('source') or {}).get('captured_at_utc')
 if str(evidence.get('game_id') or '')!=str(event_id):return {**base,'status':'event_id_mismatch'}
 if (evidence.get('home'),evidence.get('away'))!=(home,away):return {**base,'status':'team_identity_mismatch'}
 try:
  if parse_utc(evidence.get('start_utc'))!=parse_utc(start):return {**base,'status':'start_time_mismatch'}
  captured=parse_utc(base['captured_at_utc'])
  if captured>=parse_utc(start):return {**base,'status':'not_pregame'}
  if captured>parse_utc(issued):return {**base,'status':'captured_after_forecast'}
 except (TypeError,ValueError):
  return {**base,'status':'invalid_or_missing_timestamp'}
 observation=evidence.get('market_observation') or {}
 moneyline=observation.get('moneyline') if isinstance(observation,dict) else None
 if not isinstance(moneyline,dict):return {**base,'status':'moneyline_missing'}
 team=str(moneyline.get('team') or '').upper()
 odds=str(moneyline.get('american_odds') or '').strip()
 if team not in {str(home).upper(),str(away).upper()} or not odds:
  return {**base,'status':'moneyline_incomplete','quoted_team':team or None,'american_odds':odds or None}
 try:
  price=int(odds)
 except ValueError:
  return {**base,'status':'invalid_american_odds','quoted_team':team,'american_odds':odds}
 if price>=0:return {**base,'status':'one_sided_price_cannot_identify_favorite','quoted_team':team,'american_odds':price}
 return {**base,'favorite_team':team,'quoted_team':team,'american_odds':price,'status':'favorite_direction_available'}


def archived_two_way_odds(model_output,event_id,home,away,start,issued):
 evidence=model_output.get('market_odds_evidence') if isinstance(model_output,dict) else None
 base={'provider':'the-odds-api','status':'not_captured','home_probability_no_vig':None,
       'away_probability_no_vig':None,'captured_at_utc':None,'source_url':None,'bookmaker_count':0}
 if not isinstance(evidence,dict):return base
 base.update({key:evidence.get(key) for key in
  ('provider','status','captured_at_utc','source_url','bookmaker_count','aggregation','response_sha256')
  if key in evidence})
 if evidence.get('status')!='two_way_no_vig_available':return base
 if str(evidence.get('event_id') or '')!=str(event_id):return {**base,'status':'event_id_mismatch'}
 if (evidence.get('home'),evidence.get('away'))!=(home,away):return {**base,'status':'team_identity_mismatch'}
 try:
  if parse_utc(evidence.get('start_utc'))!=parse_utc(start):return {**base,'status':'start_time_mismatch'}
  captured=parse_utc(evidence.get('captured_at_utc'))
  if captured>=parse_utc(start):return {**base,'status':'not_pregame'}
  if captured>parse_utc(issued):return {**base,'status':'captured_after_forecast'}
  p_home=float(evidence.get('home_probability_no_vig'))
  p_away=float(evidence.get('away_probability_no_vig'))
 except (TypeError,ValueError):
  return {**base,'status':'invalid_or_missing_timestamp_or_probability'}
 if not all(math.isfinite(p) and 0<=p<=1 for p in (p_home,p_away)) or abs(p_home+p_away-1)>1e-6:
  return {**base,'status':'invalid_probability_pair'}
 books=evidence.get('bookmakers')
 if not isinstance(books,list) or not books:return {**base,'status':'no_bookmaker_quotes'}
 for book in books:
  try:
   updated=parse_utc(book.get('market_updated_at_utc'))
   if updated>captured or updated>parse_utc(issued) or updated>=parse_utc(start):
    return {**base,'status':'book_quote_outside_prediction_window'}
  except (TypeError,ValueError):
   return {**base,'status':'invalid_bookmaker_timestamp'}
 return {**base,'home_probability_no_vig':p_home,'away_probability_no_vig':p_away}


def market_probability_benchmark(rows):
 eligible=[];counts=defaultdict(int)
 for row in rows:
  if row.get('market')!='ml':continue
  evidence=row.get('market_odds_evidence') or {}
  counts[str(evidence.get('status') or 'not_captured')]+=1
  if evidence.get('status')!='two_way_no_vig_available':continue
  p=[evidence['home_probability_no_vig'],evidence['away_probability_no_vig']]
  target=row['actual'];cats=CATEGORIES['ml']
  market_brier=brier(p,target,cats)
  market_logloss=-math.log(max(1e-12,p[cats.index(target)]))
  market_pick=cats[max(range(2),key=lambda i:p[i])]
  eligible.append({'game_id':row['game_id'],'model_version':row['model_version'],
   'home':row['home'],'away':row['away'],'actual':target,
   'market_probabilities':{'home':p[0],'away':p[1]},
   'model_probabilities':row['probabilities'],
   'market_pick':market_pick,'model_pick':row['modal_class'],
   'market_model_agree':market_pick==row['modal_class'],
   'market_correct':market_pick==target,'model_correct':row['modal_correct'],
   'market_brier':market_brier,'model_brier':row['brier'],
   'market_log_loss':market_logloss,'model_log_loss':row['log_loss'],
   'captured_at_utc':evidence.get('captured_at_utc'),
   'bookmaker_count':evidence.get('bookmaker_count')})
 n=len(eligible)
 mean=lambda key:round(sum(float(item[key]) for item in eligible)/n,6) if n else None
 return {'provider':'the-odds-api','scope':'two_way_multibook_no_vig_h2h',
  'status':'available' if n else 'no_comparable_two_way_quotes','scored_forecasts':n,
  'bookmaker_quotes_total':sum(item['bookmaker_count'] for item in eligible),
  'market_accuracy':round(sum(item['market_correct'] for item in eligible)/n,6) if n else None,
  'market_brier':mean('market_brier'),'model_brier_on_market_sample':mean('model_brier'),
  'delta_brier_model_minus_market':round(mean('model_brier')-mean('market_brier'),6) if n else None,
  'market_log_loss':mean('market_log_loss'),'model_log_loss_on_market_sample':mean('model_log_loss'),
  'delta_log_loss_model_minus_market':round(mean('model_log_loss')-mean('market_log_loss'),6) if n else None,
  'model_market_agreement':sum(item['market_model_agree'] for item in eligible),
  'evidence_status_counts':dict(sorted(counts.items())),'games':eligible,
  'probabilities_modified':False,
  'limitation':'Las métricas usan solo partidos con cuotas bilaterales, multicasa y capturadas antes de emitir el pronóstico y del inicio. No se usa este mercado para cambiar el modelo.'}


def market_favorite_benchmark(rows):
 eligible=[];counts=defaultdict(int)
 for row in rows:
  if row.get('market')!='ml':continue
  evidence=row.get('market_evidence') or {}
  counts[str(evidence.get('status') or 'not_captured')]+=1
  if evidence.get('status')!='favorite_direction_available':continue
  if row.get('actual') not in ('home','away') or not row.get('home') or not row.get('away'):
   counts['invalid_forecast_identity']+=1;continue
  favorite=evidence.get('favorite_team')
  if not favorite:
   counts['favorite_team_missing']+=1;continue
  actual_team=row['home'] if row.get('actual')=='home' else row['away']
  model_team=row['home'] if row.get('modal_class')=='home' else row['away']
  eligible.append({'game_id':row['game_id'],'model_version':row['model_version'],
   'favorite_team':favorite,'quoted_team':evidence.get('quoted_team'),
   'american_odds':evidence.get('american_odds'),'captured_at_utc':evidence.get('captured_at_utc'),
   'prediction_as_of_utc':row.get('prediction_as_of_utc'),
   'model_pick':model_team,'actual_winner':actual_team,
   'market_favorite_correct':favorite==actual_team,'model_favorite_agrees':favorite==model_team,
   'model_correct':model_team==actual_team})
 disagreement=[item for item in eligible if not item['model_favorite_agrees']]
 n=len(eligible)
 return {'provider':'RotoWire','scope':'favorite_direction_only',
  'status':'available' if n else 'no_comparable_market_favorites',
  'scored_games':n,'favorite_correct':sum(item['market_favorite_correct'] for item in eligible),
  'favorite_accuracy':round(sum(item['market_favorite_correct'] for item in eligible)/n,6) if n else None,
  'model_agreement_games':n-len(disagreement),'model_disagreement_games':len(disagreement),
  'model_correct_on_disagreements':sum(item['model_correct'] for item in disagreement),
  'market_favorite_correct_on_disagreements':sum(item['market_favorite_correct'] for item in disagreement),
  'evidence_status_counts':dict(sorted(counts.items())),'games':eligible,
  'probability_metrics':None,
  'limitation':'RotoWire lineup capture provides a single quoted moneyline side, not a complete two-way market. No market probability, no-vig estimate, Brier score, or log loss is inferred.'}


def official_player_boxscore(payload, game_id, scoreboard):
 if str(payload.get('id'))!=str(game_id):raise ValueError('Player boxscore game ID mismatch')
 if scoreboard.get('gameDate') and payload.get('gameDate')!=scoreboard.get('gameDate'):raise ValueError('Player boxscore date mismatch')
 for side in ('home','away'):
  expected=scoreboard.get(side+'Team',{}).get('abbrev')
  observed=payload.get(side+'Team',{}).get('abbrev')
  if expected and observed and expected!=observed:raise ValueError('Player boxscore team mismatch')
 by_game=payload.get('playerByGameStats')
 if not isinstance(by_game,dict):raise ValueError('Official player statistics missing')
 teams={};starters={}
 for side in ('home','away'):
  entry=by_game.get(side+'Team')
  if not isinstance(entry,dict):raise ValueError('Official player team missing')
  players={}
  for section in ('forwards','defense'):
   rows=entry.get(section)
   if not isinstance(rows,list):raise ValueError('Official skater rows missing')
   for raw in rows:
    pid=raw.get('playerId')
    if type(pid) is not int or pid<=0:raise ValueError('Invalid official skater ID')
    if str(pid) in players:raise ValueError('Duplicate official skater ID')
    values={}
    for key in ('goals','assists','points'):
     value=raw.get(key)
     if type(value) is not int or value<0:raise ValueError('Invalid official player '+key)
     values[key]=value
    if values['points']!=values['goals']+values['assists']:
     raise ValueError('Official player points identity mismatch')
    toi=raw.get('toi')
    played=None
    if isinstance(toi,str) and ':' in toi:
     parts=toi.split(':')
     if len(parts)!=2 or not all(part.isdigit() for part in parts) or int(parts[1])>=60:
      raise ValueError('Invalid official player TOI')
     played=(int(parts[0])*60+int(parts[1]))>0
    name=raw.get('name')
    if isinstance(name,dict):name=name.get('default') or ' '.join(x for x in (name.get('first'),name.get('last')) if x)
    players[str(pid)]={'player_id':pid,'name':str(name or ''),'position':raw.get('position') or raw.get('positionCode'),
                       **values,'toi':toi,'played':played}
  teams[side]=players
  goalie_rows=entry.get('goalies',[])
  if not isinstance(goalie_rows,list):raise ValueError('Official goalie rows missing')
  confirmed=[g.get('playerId') for g in goalie_rows if g.get('starter') is True and type(g.get('playerId')) is int]
  starters[side]=confirmed[0] if len(confirmed)==1 else None
 return {'teams':teams,'starters':starters}


def load_player_prop_forecasts(repo, day):
 root=Path(repo)/'frontend/data/nhl-player-props-forecasts'
 selected={};errors={}
 for path in sorted(root.glob('*.json')) if root.exists() else []:
  try:
   envelope=read(path);stored=envelope.get('sha256')
   body={k:v for k,v in envelope.items() if k!='sha256'}
   if local_day(envelope['start_utc'])!=day:continue
   if not stored or digest(body)!=stored:raise ValueError('Frozen player forecast hash mismatch')
   if envelope.get('kind')!='nhl_player_props_forecast_v1':raise ValueError('Unsupported player forecast kind')
   if str(envelope.get('game_id'))!=path.stem:raise ValueError('Forecast filename/game mismatch')
   if _utc(envelope['captured_at_utc'])>=_utc(envelope['start_utc']):raise ValueError('Player forecast captured at or after puck drop')
   if envelope.get('official') is not False or envelope.get('calibrated') is not False:raise ValueError('Player forecast marked official/calibrated')
   selected[str(envelope['game_id'])]=envelope
  except Exception as exc:
   errors[path.name]=type(exc).__name__+': '+str(exc)[:160]
 return selected,errors


def _utc(value):
 parsed=datetime.fromisoformat(str(value).replace('Z','+00:00'))
 if parsed.tzinfo is None:raise ValueError('Timestamp must include timezone')
 return parsed.astimezone(timezone.utc)


def player_props_postmortem(forecasts, actual_by_game, source_errors):
 rows=[]
 metrics_by_stat=defaultdict(list);metrics_by_event=defaultdict(list)
 for gid,envelope in sorted(forecasts.items()):
  actual_game=actual_by_game.get(gid)
  actual_teams=(actual_game or {}).get('teams',{})
  starter_ids=(actual_game or {}).get('starters',{})
  scenarios=envelope.get('scenarios',[])
  matched=None
  if all(starter_ids.get(side) is not None for side in ('home','away')):
   for scenario in scenarios:
    hg=scenario.get('home_goalie') or {};ag=scenario.get('away_goalie') or {}
    if str(hg.get('id'))==str(starter_ids['home']) and str(ag.get('id'))==str(starter_ids['away']):
     matched=scenario;break
  for team,players in sorted(envelope.get('players',{}).items()):
   side='home' if team==envelope.get('home') else 'away' if team==envelope.get('away') else None
   if side is None:raise ValueError('Player forecast team is outside game')
   actuals=actual_teams.get(side,{})
   selected_probabilities={}
   probability_scenarios=[]
   for scenario in scenarios:
    by_team=(scenario.get('player_probabilities') or {}).get(team,[])
    if not isinstance(by_team,list):continue
    goalies={'home':scenario.get('home_goalie'),'away':scenario.get('away_goalie')}
    for item in by_team:
     selected_probabilities.setdefault(str(item.get('player_id')),[]).append({
      'home_goalie':goalies['home'],'away_goalie':goalies['away'],
      'weight':scenario.get('scenario_weight'),'expected':item.get('expected'),
      'probability':item.get('probability')})
   chosen_players={}
   if matched:
    chosen_players={str(item.get('player_id')):item for item in
     ((matched.get('player_probabilities') or {}).get(team,[]) or [])}
   for player in players:
    pid=str(player.get('player_id'))
    observed=actuals.get(pid)
    actual=None if observed is None else {k:observed[k] for k in ('goals','assists','points')}
    participation='boxscore_unavailable' if actual_game is None else (
     'not_in_boxscore' if observed is None else 'played' if observed.get('played') is True else
     'did_not_play' if observed.get('played') is False else 'participation_unconfirmed')
    probability_item=chosen_players.get(pid)
    probabilities=(probability_item or {}).get('probability')
    projected=(probability_item or {}).get('expected') or player.get('projected')
    projection_basis='matched_goalie_scenario' if probability_item else 'player_deployment_baseline'
    row={'game_id':gid,'home':envelope['home'],'away':envelope['away'],'start_utc':envelope['start_utc'],
     'forecast_run_id':envelope.get('run_id'),'forecast_as_of_utc':envelope['captured_at_utc'],
     'model_version':envelope.get('model_version'),'team':team,'player_id':player.get('player_id'),
     'player':player.get('name'),'position':player.get('position'),'line':player.get('line'),
     'participation':participation,'projection_basis':projection_basis,'projected':projected,'actual':actual,
     'probabilities':(probability_item or {}).get('probability'),'scenario_probabilities':selected_probabilities.get(pid,[]),
     'scenario_status':'matched_to_official_starters' if matched else 'official_starter_scenario_unresolved',
     'forecast_sha256':envelope['sha256']}
    rows.append(row)
    if participation=='played' and projected and actual:
     for stat in ('goals','assists','points'):
      if type(projected.get(stat)) in (int,float) and math.isfinite(projected[stat]):
       metrics_by_stat[(projection_basis,stat)].append((float(projected[stat]),actual[stat]))
     if probabilities:
      for event,stat in (('goal_at_least_one','goals'),('assist_at_least_one','assists'),('point_at_least_one','points')):
       probability=probabilities.get(event)
       if type(probability) in (int,float) and math.isfinite(probability) and 0<=probability<=1:
        metrics_by_event[event].append((float(probability),int(actual[stat]>=1)))
 metrics=[]
 for (basis,stat),values in sorted(metrics_by_stat.items()):
  metrics.append({'type':'count','stat':stat,'projection_basis':basis,'n':len(values),
   'mae':round(sum(abs(pred-actual) for pred,actual in values)/len(values),6),
   'bias_predicted_minus_actual':round(sum(pred-actual for pred,actual in values)/len(values),6),
   'predicted_total':round(sum(pred for pred,_ in values),6),'actual_total':sum(actual for _,actual in values)})
 for event,values in sorted(metrics_by_event.items()):
  metrics.append({'type':'probability_ge1','event':event,'n':len(values),
   'brier':round(sum((pred-actual)**2 for pred,actual in values)/len(values),6)})
 graded_games=sorted({r['game_id'] for r in rows if r['participation']=='played'})
 return {'kind':'nhl_player_props_postmortem_v1',
  'status':'complete' if forecasts and not source_errors and len(graded_games)==len(forecasts) else
   'partial' if forecasts else 'no_frozen_player_forecasts',
  'forecast_games':len(forecasts),'graded_games':len(graded_games),
  'forecast_players':len(rows),'graded_players':sum(r['participation']=='played' for r in rows),
  'selection_policy':'latest valid pregame player forecast captured before puck drop; postgame revisions are rejected',
  'scenario_policy':'grade scenario probabilities only when both official starters match a recorded goalie scenario; otherwise retain alternatives without blending them',
  'metrics':metrics,'players':rows,'source_errors':source_errors,
  'automatic_parameter_updates':False,'calibration_status':'observations_only_pending_independent_validation',
  'limitations':['Players absent from the official boxscore are not assigned zero statistics.',
   'DNP rows are excluded from accuracy metrics.','Unmatched goalie scenarios are retained but not averaged.']}


def scoreboard_ml_label(score):
 if score.get('gameState') not in ('OFF','FINAL'):return None
 home=score.get('homeTeam') or {};away=score.get('awayTeam') or {}
 hs=home.get('score');ascore=away.get('score')
 if not home.get('abbrev') or not away.get('abbrev') or type(hs) is not int or type(ascore) is not int or hs==ascore:
  return None
 return {'game_id':str(score['id']),'date':local_day(score['startTimeUTC']),
  'home':home['abbrev'],'away':away['abbrev'],
  'result_final':{'home_goals':hs,'away_goals':ascore},
  'ml_winner':'home' if hs>ascore else 'away',
  'outcome_scope':'ml_only_official_final_score'}

def checked_label(payload,score):
 if payload.get('gameState') not in ('OFF','FINAL'):return None
 if str(payload.get('id'))!=str(score['id']):raise ValueError('Result ID mismatch')
 for side in ('homeTeam','awayTeam'):
  if any(payload[side].get(k)!=score[side].get(k) for k in ('abbrev','score')):raise ValueError('Scoreboard and PBP disagree')
 label=label_from_pbp(payload)
 game={'game_id':str(payload['id']),'date':local_day(payload['startTimeUTC']),'home':payload['homeTeam']['abbrev'],'away':payload['awayTeam']['abbrev'],
  'result_final':{'home_goals':payload['homeTeam']['score'],'away_goals':payload['awayTeam']['score']},
  'boxscore':{'home_team':{'id':payload['homeTeam']['id']},'away_team':{'id':payload['awayTeam']['id']}},
  'goal_events':[{'event_id':e.get('eventId'),'period':e['periodDescriptor']['number'],'period_type':e['periodDescriptor']['periodType'],'time_in_period':e.get('timeInPeriod'),'owner_team_id':e.get('details',{}).get('eventOwnerTeamId'),'home_score':e.get('details',{}).get('homeScore'),'away_score':e.get('details',{}).get('awayScore')} for e in payload.get('plays',[]) if e.get('typeDescKey')=='goal']}
 other=reconstruct_sorted(game)
 for k in ('ml_winner','rt_result'):
  if label[k]!=other[k]:raise ValueError('Outcome reconstructors disagree')
 if label['first_to_plus3']!=(other['first_to_plus3'] or 'None'):raise ValueError('First +3 reconstructors disagree')
 for k in ('home_reached_plus3','away_reached_plus3'):
  if (label[k]=='True')!=other[k]:raise ValueError('+3 reconstructors disagree')
 other['outcome_scope']='full_pbp'
 return other


def gamecenter_report_url(game_id,code):
 gid=str(game_id)
 if len(gid)!=10 or not gid.isdigit():raise ValueError('Invalid NHL game ID for official report')
 season_start=int(gid[:4]);season=f'{season_start}{season_start+1}'
 return f'https://www.nhl.com/scores/htmlreports/{season}/{code}{gid[4:]}.HTM'

def report_plain_text(report_html):
 return re.sub(r'\s+',' ',html.unescape(re.sub(r'<[^>]*>',' ',report_html or ''))).strip()

def official_game_stats(payload,game_id,game,game_summary,faceoff_summary):
 if str(payload.get('id'))!=str(game_id):raise ValueError('Boxscore game ID mismatch')
 player_stats=payload.get('playerByGameStats') or {}
 result={}
 fields={'hits':'hits','blockedShots':'blocked_shots','giveaways':'giveaways','takeaways':'takeaways','pim':'penalty_minutes'}
 for side in ('away','home'):
  key=side+'Team';team_box=payload.get(key) or {};players=player_stats.get(key) or {}
  result.setdefault('shots_on_goal',{})[side]=team_box.get('sog')
  members=[player for group in ('forwards','defense','goalies') for player in players.get(group,[]) if isinstance(player,dict)]
  for source,target in fields.items():
   values=[player.get(source) for player in members if isinstance(player.get(source),(int,float))]
   result.setdefault(target,{})[side]=sum(values) if values else None
 summary_text=report_plain_text(game_summary)
 pp_match=re.search(r'Power Plays \(Goals-Opp\./PPTime\)(.*?)(?=BY PERIOD)',summary_text,re.I)
 pp_values=re.findall(r'(\d+)\s*-\s*(\d+)\s*/\s*\d{2}:\d{2}',pp_match.group(1)) if pp_match else []
 for index,side in enumerate(('away','home')):
  if index<len(pp_values):
   goals,opportunities=map(int,pp_values[index])
   result.setdefault('power_play',{})[side]=f'{100*goals/opportunities:.0f}% ({goals}/{opportunities})' if opportunities else '— (0/0)'
  else:result.setdefault('power_play',{})[side]=None
 faceoff_text=report_plain_text(faceoff_summary)
 marker='TEAM SUMMARY / BREAKDOWN'
 section_start=faceoff_text.upper().find(marker)
 faceoff_section=faceoff_text[section_start:] if section_start>=0 else ''
 player_summary_start=faceoff_section.upper().find('PLAYER SUMMARY')
 if player_summary_start>=0:faceoff_section=faceoff_section[:player_summary_start]
 totals=re.findall(r'(\d+)\s*-\s*(\d+)\s*/\s*\d+%',faceoff_section,re.I)
 # Every face-off has one winner, so both teams have the same maximum total
 # attempts. In the official report those two all-strength totals are listed
 # in away/home order. Zone subtotals have fewer attempts and are ignored.
 max_attempts=max((int(attempts) for _,attempts in totals),default=0)
 team_totals=[]
 for wins,attempts in totals:
  pair=(int(wins),int(attempts))
  if pair[1]==max_attempts and pair not in team_totals:team_totals.append(pair)
 for index,side in enumerate(('away','home')):
  if max_attempts and index<len(team_totals):
   wins,attempts=team_totals[index];result.setdefault('faceoff_pct',{})[side]=round(100*wins/attempts,1)
  else:result.setdefault('faceoff_pct',{})[side]=None
 return result

def fetch_gamecenter_report(url):
 request=urllib.request.Request(url,headers={'User-Agent':'PULSO-NHL-Gamecenter-Research/1.0'})
 with urllib.request.urlopen(request,timeout=15) as response:
  body=response.read()
  charset=response.headers.get_content_charset() or 'utf-8'
  html=body.decode(charset,errors='replace')
 if not html.strip() or '<html' not in html.lower():raise ValueError('Official report is empty or not HTML')
 return html

def gamecenter_report_cache_path(repo,game_id,slug):
 return Path(repo)/'reports/nhl/gamecenter'/str(game_id)/(slug+'.html.gz')

def read_cached_gamecenter_report(repo,game_id,slug):
 path=gamecenter_report_cache_path(repo,game_id,slug)
 if not path.exists():return None
 try:return gzip.decompress(path.read_bytes()).decode('utf-8')
 except (OSError,EOFError,UnicodeDecodeError):return None

def persist_gamecenter_report_cache(repo,core,sources):
 for game in core.get('games',[]):
  gid=str(game.get('game_id') or '')
  for slug,item in (game.get('official_reports') or {}).items():
   url=item.get('url');html=sources.get(url)
   if item.get('status')!='captured' or not isinstance(html,str):continue
   path=gamecenter_report_cache_path(repo,gid,slug);raw=html.encode('utf-8')
   if path.exists():
    try:
     if gzip.decompress(path.read_bytes())==raw:continue
    except (OSError,EOFError):pass
   path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(gzip.compress(raw,mtime=0))

def analyze(repo,day,get=fetch_json,now=None,get_report=None):
 now=now or datetime.now(timezone.utc);datetime.strptime(day,'%Y-%m-%d')
 if day>now.astimezone(TZ).date().isoformat():raise ValueError('Cannot postmortem a future date')
 chosen,paths,total=original_forecasts(repo,day);player_forecasts,player_forecast_errors=load_player_prop_forecasts(repo,day);sources={};errors={};report_errors={};player_errors=dict(player_forecast_errors);player_boxscores={};score_games={}
 def capture(url):
  payload=get(url);sources[url]=payload;return payload
 # Adjacent official schedule days cover calendar boundaries in Chile.
 for delta in (-1,0,1):
  date=(datetime.strptime(day,'%Y-%m-%d')+timedelta(days=delta)).date().isoformat();url=BASE+'score/'+date
  try:
   data=capture(url)
   if not isinstance(data.get('games'),list):raise ValueError('Missing official games array')
   for game in data['games']:
    if local_day(game['startTimeUTC'])!=day:continue
    gid=str(game['id'])
    if gid in score_games and score_games[gid]!=game:raise ValueError('Conflicting official scoreboard')
    score_games[gid]=game
  except Exception as exc:errors[url]=type(exc).__name__+': '+str(exc)[:160]
 expected={str(k[0]) for k in chosen};missing=sorted(expected-set(score_games))
 if missing:errors['missing_forecast_games']='Forecasts absent from official calendar: '+','.join(missing)
 labels={};pending=[]
 report_games={gid for gid,g in score_games.items() if g.get('gameState') in ('OFF','FINAL') and (gid in expected or gid in player_forecasts)}
 report_evidence={};boxscore_stats={};boxscore_payloads={}
 if get_report is not None:
  for gid in sorted(report_games):
   entries={}
   for slug,code in GAMECENTER_REPORT_CODES:
    url=gamecenter_report_url(gid,code)
    try:
     html=read_cached_gamecenter_report(repo,gid,slug)
     if html is None:
      html=get_report(url)
      if not isinstance(html,str) or not html.strip():raise ValueError('Official report body missing')
     sources[url]=html
     entries[slug]={'status':'captured','url':url,'sha256':hashlib.sha256(html.encode('utf-8')).hexdigest(),'bytes':len(html.encode('utf-8'))}
    except Exception as exc:
     report_errors.setdefault(gid,{})[slug]=type(exc).__name__+': '+str(exc)[:160]
     entries[slug]={'status':'unavailable','url':url}
   # Shift-level rows are included in each team's official Time On Ice report.
   entries['shift_chart']={'status':'covered_by_time_on_ice_reports'}
   report_evidence[gid]=entries
 for gid in sorted(report_games):
  box_url=BASE+'gamecenter/'+gid+'/boxscore'
  try:
   payload=capture(box_url);boxscore_payloads[gid]=payload
   boxscore_stats[gid]=official_game_stats(payload,gid,score_games[gid],sources.get(report_evidence.get(gid,{}).get('game_summary',{}).get('url')),sources.get(report_evidence.get(gid,{}).get('faceoff_summary',{}).get('url')))
  except Exception as stats_exc:
   report_errors.setdefault(gid,{})['official_game_stats']=type(stats_exc).__name__+': '+str(stats_exc)[:160]
 for gid,game in sorted(score_games.items()):
  if game.get('gameState') not in ('OFF','FINAL'):
   pending.append(gid);continue
  if gid not in expected and gid not in player_forecasts:continue
  url=BASE+'gamecenter/'+gid+'/play-by-play'
  fallback_eligible=False
  try:
   if parse_utc(game['startTimeUTC'])>=now:raise ValueError('Final reported before game start')
   fallback_eligible=True
   value=checked_label(capture(url),game)
   if value is None:pending.append(gid)
   else:
    labels[gid]=value
    if gid in player_forecasts:
     box_url=BASE+'gamecenter/'+gid+'/boxscore'
     try:player_boxscores[gid]=official_player_boxscore(boxscore_payloads.get(gid) or capture(box_url),gid,game)
     except Exception as player_exc:player_errors[gid]=type(player_exc).__name__+': '+str(player_exc)[:160]
  except Exception as exc:
   errors[url]=type(exc).__name__+': '+str(exc)[:160]
   # The NHL scoreboard is sufficient to grade ML even if chronological PBP labels fail.
   fallback=scoreboard_ml_label(game) if fallback_eligible and not isinstance(exc,ValueError) else None
   if fallback:
    labels[gid]=fallback
    if gid in player_forecasts:
     box_url=BASE+'gamecenter/'+gid+'/boxscore'
     try:player_boxscores[gid]=official_player_boxscore(boxscore_payloads.get(gid) or capture(box_url),gid,game)
     except Exception as player_exc:player_errors[gid]=type(player_exc).__name__+': '+str(player_exc)[:160]
 rows=[];grouped=defaultdict(list)
 for key,envelope in sorted(chosen.items()):
  gid,model,market=key;r=envelope['record'];label=labels.get(gid)
  if not label:continue
  if any(r[k]!=label[k] for k in ('home','away')) or r['start_utc']!=score_games[gid]['startTimeUTC']:raise ValueError('Forecast/result identity mismatch')
  target={'ml':label.get('ml_winner'),'rt':label.get('rt_result'),
   'first3':(label.get('first_to_plus3') or 'none') if 'first_to_plus3' in label else None,
   'home3':('yes' if label['home_reached_plus3'] else 'no') if 'home_reached_plus3' in label else None,
   'away3':('yes' if label['away_reached_plus3'] else 'no') if 'away_reached_plus3' in label else None}.get(market)
  if target is None:continue
  probabilities=r['probabilities'];modal=max(probabilities,key=probabilities.get)
  source_classification=r.get('forecast_source_classification') or 'verified_legacy_frozen_ledger'
  source_verified=r.get('point_in_time_sources_verified') is True
  row={'game_id':gid,'home':r['home'],'away':r['away'],'model_version':model,'market':market,'probabilities':probabilities,'actual':target,'modal_class':modal,'modal_correct':modal==target,
   'brier':brier([probabilities[c] for c in CATEGORIES[market]],target,CATEGORIES[market]),'log_loss':-math.log(max(1e-12,probabilities[target])),
   'prediction_as_of_utc':r['prediction_as_of_utc'],'source_path':paths[key],'forecast_sha256':envelope['sha256'],
   'source_classification':source_classification,'point_in_time_sources_verified':source_verified,
   'source_archive_content_sha256':envelope.get('archive_content_sha256'),'source_output_sha256':envelope.get('source_output_sha256'),
   'market_evidence':r.get('market_evidence') or {'provider':'RotoWire','status':'not_captured','favorite_team':None,'quoted_team':None,'american_odds':None,'captured_at_utc':None,'source_url':None},
   'market_odds_evidence':r.get('market_odds_evidence') or {'provider':'the-odds-api','status':'not_captured','home_probability_no_vig':None,'away_probability_no_vig':None,'captured_at_utc':None,'source_url':None,'bookmaker_count':0}}
  rows.append(row);grouped[(model,market,source_classification,source_verified)].append(row)
 metrics=[{'model_version':model,'market':market,'source_classification':source_classification,'point_in_time_sources_verified':source_verified,
   'n':len(v),'modal_correct':sum(r['modal_correct'] for r in v),'brier':round(sum(r['brier'] for r in v)/len(v),6),
   'log_loss':round(sum(r['log_loss'] for r in v)/len(v),6)}
   for (model,market,source_classification,source_verified),v in sorted(grouped.items())]
 market_benchmark=market_favorite_benchmark(rows)
 market_probability_comparison=market_probability_benchmark(rows)
 player_props=player_props_postmortem(player_forecasts,player_boxscores,player_errors)
 games=[{'game_id':gid,'home':g['homeTeam']['abbrev'],'away':g['awayTeam']['abbrev'],'start_utc':g['startTimeUTC'],'state':g['gameState'],
  'home_score':g['homeTeam'].get('score') if g['gameState'] in ('OFF','FINAL') else None,'away_score':g['awayTeam'].get('score') if g['gameState'] in ('OFF','FINAL') else None,
  'prediction_available':gid in expected,'outcomes':labels.get(gid),'official_reports':report_evidence.get(gid,{}),'official_stats':boxscore_stats.get(gid)} for gid,g in sorted(score_games.items())]
 verified_expected={str(k[0]) for k,envelope in chosen.items() if envelope['record'].get('point_in_time_sources_verified') is True}
 baseline={gid:{'model':r['record']['model_version'],'home':r['record']['home'],'away':r['record']['away'],'start_utc':r['record']['start_utc'],'as_of':r['record']['prediction_as_of_utc'],'p_home':r['record']['probabilities']['home']} for (gid,model,market),r in chosen.items() if market=='ml' and r['record'].get('point_in_time_sources_verified') is True}
 paired=None
 if baseline and len({k[1] for k in chosen if k[2]=='ml' and str(k[0]) in verified_expected})==1:
  challenger={gid:r for gid,r in collect_challenger((Path(repo)/'frontend/data/nhl-shadow').glob('run-*/shadow.json')).items() if gid in verified_expected}
  paired=paired_evaluate(baseline,challenger,final_scores({'games':[g for gid,g in score_games.items() if gid in labels]}))
 unverified_count=sum(1 for envelope in chosen.values() if envelope['record'].get('point_in_time_sources_verified') is not True)
 source_warnings=['One or more immutable archived forecasts have no independent point-in-time source verification; their scores are descriptive and excluded from paired model comparison.'] if unverified_count else []
 status='needs_review' if errors or source_warnings else 'pending_results' if pending else 'complete' if chosen else 'no_forecasts'
 core={'kind':'nhl_daily_postmortem','date':day,'timezone':'America/Santiago','pipeline_code_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'status':status,'complete':not errors and not pending and not source_warnings,
  'official_games':len(games),'forecast_games':len(expected),'graded_games':len(labels),'market_forecasts_scored':len(rows),'player_props':player_props,'unpredicted_games':sorted(set(score_games)-expected),
  'source_forecast_files':total,'unique_forecast_issuances':len(chosen),'unverified_forecast_count':unverified_count,'source_warnings':source_warnings,
  'selection_policy':'earliest valid pregame issuance per game/model/market',
  'pending_game_ids':pending,'source_errors':errors,'gamecenter_report_errors':report_errors,'games':games,'market_scores':rows,'metrics':metrics,'paired_ml_comparison':paired,
  'market_benchmark':market_benchmark,'market_probability_comparison':market_probability_comparison,
  'source_hashes':{url:digest(payload) for url,payload in sorted(sources.items())},'official_report_capture':{'data_class':'POSTGAME_EVIDENCE_NOT_PREGAME_FEATURES','games_attempted':len(report_games) if get_report is not None else 0,'reports_expected_per_game':len(GAMECENTER_REPORT_CODES),'reports_captured':sum(item.get('status')=='captured' for game in report_evidence.values() for item in game.values()),'games_with_complete_reports':sum(sum(item.get('status')=='captured' for slug,item in game.items() if slug!='shift_chart')==len(GAMECENTER_REPORT_CODES) for game in report_evidence.values()),'state':'complete' if get_report is not None and not report_errors else 'partial' if get_report is not None else 'not_requested','shift_chart_note':'Player shift rows are retained in the away and home Time On Ice reports.'},'automatic_promotion':False,'parameters_changed':False,
  'learning_state':'observations_only_pending_independent_validation','limitations':['Markets from the same game are correlated.','No parameter changes or promotion from daily results.','Archive hashes verify stored forecast content; they do not independently validate captured pregame input provenance.','Descriptive scores from unverified archived forecasts are excluded from certification and paired comparison.']}
 return core,sources,[{'source_path':paths[k],'envelope':v} for k,v in sorted(chosen.items())]

def save(repo,core,sources,forecasts,now=None):
 repo=Path(repo);now=now or datetime.now(timezone.utc);day=core['date'];public=repo/'frontend/data/nhl-postmortems'/(day+'.json');revision=digest(core)
 previous=read(public) if public.exists() else None
 # Preserve prior finals and scored markets only when the refreshed inputs lose them.
 # A provenance warning alone must still be published alongside descriptive scores.
 if previous:
  previous_outcomes={g['game_id'] for g in previous['games'] if g.get('outcomes')}
  current_outcomes={g['game_id'] for g in core['games'] if g.get('outcomes')}
  previous_scores={(str(r.get('game_id')),r.get('model_version'),r.get('market')) for r in previous.get('market_scores',[])}
  current_scores={(str(r.get('game_id')),r.get('model_version'),r.get('market')) for r in core.get('market_scores',[])}
  if not previous_outcomes.issubset(current_outcomes) or not previous_scores.issubset(current_scores):
   return {'date':day,'status':'preserved_previous_result','upstream_status':core['status'],'source_errors':core['source_errors']}
 persist_gamecenter_report_cache(repo,core,sources)
 archive=repo/'reports/nhl/daily'/day/'revisions'/revision
 if archive.exists():
  stored=read(archive/'report.json')
  if digest({k:v for k,v in stored.items() if k not in ('revision_sha256','generated_at_utc','archive_path')})!=revision:raise ValueError('Immutable report revision changed')
  report=stored
 else:
  report={**core,'revision_sha256':revision,'generated_at_utc':now.isoformat(),'archive_path':str(archive.relative_to(repo))}
  write(archive/'report.json',report);write(archive/'selected-forecasts.json',forecasts);write(archive/'selected-player-props.json',core.get('player_props',{}))
  for url,payload in sources.items():
   name=digest(url)+'.json.gz';data=json.dumps(payload,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode();path=archive/'evidence'/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(gzip.compress(data,mtime=0))
  observations=[g['outcomes'] for g in core['games'] if g.get('outcomes') and g['outcomes'].get('outcome_scope')=='full_pbp']
  learning={'kind':'nhl_postgame_learning','date':day,'available_at_utc':now.isoformat(),'report_revision':revision,'data_class':'POSTGAME_LABELS_NOT_PREGAME_FEATURES','observations':observations,'player_prop_observation_count':core.get('player_props',{}).get('graded_players',0),
   'player_prop_metrics':core.get('player_props',{}).get('metrics',[]),
   'signals':[{'type':'both_sides_reached_plus3','game_id':g['game_id']} for g in observations if g['home_reached_plus3'] and g['away_reached_plus3']],
   'state':'quarantined_for_future_chronological_training','applied_to_live_parameters':False,'automatic_promotion':False,'next_step':'Validate hypotheses on untouched future data; daily outcomes alone never authorize parameter updates.'}
  write(archive/'learning.json',learning)
 write(public,report);write(repo/'nhl/learning/postmortems'/(day+'.json'),read(archive/'learning.json'))
 return {'date':day,'status':report['status'],'revision':revision,'graded_games':report['graded_games'],'source_errors':report['source_errors']}

def retrospective_audit(reports):
 official_games=forecast_games=graded_games=0
 verified_scored=unverified_scored=0
 gaps=[];partial_results=[];verified_by_game=defaultdict(dict);market_by_model=defaultdict(dict)
 for report in reports:
  date=report.get('date')
  games=report.get('games',[])
  official_games+=len(games)
  forecast_games+=sum(g.get('prediction_available') is True for g in games)
  graded_games+=sum(g.get('prediction_available') is True and isinstance(g.get('outcomes'),dict) for g in games)
  errors=report.get('source_errors') or {}
  error_summary='; '.join(str(v) for v in errors.values())[:240]
  for game in games:
   predicted=game.get('prediction_available') is True
   outcome=game.get('outcomes')
   graded=isinstance(outcome,dict) and 'ml_winner' in outcome
   if predicted and graded and outcome.get('outcome_scope')=='ml_only_official_final_score':
    partial_results.append({'date':date,'game_id':str(game.get('game_id')),
     'matchup':str(game.get('away'))+' @ '+str(game.get('home')),
     'status':'event_markets_pending','reason':'ML se calificó con el marcador final oficial; mercados que requieren secuencia de goles siguen pendientes por error de PBP.'})
   if not predicted:
    gaps.append({'date':date,'game_id':str(game.get('game_id')),'matchup':str(game.get('away'))+' @ '+str(game.get('home')),
     'status':'no_frozen_pregame_forecast','reason':'No se encontró un pronóstico pregame congelado para el partido.'})
   elif not graded:
    gaps.append({'date':date,'game_id':str(game.get('game_id')),'matchup':str(game.get('away'))+' @ '+str(game.get('home')),
     'status':'official_result_unavailable','reason':error_summary or 'El partido tiene pronóstico, pero no hay resultado oficial calificado en el post mortem.'})
  for row in report.get('market_scores',[]):
   if row.get('market')!='ml':continue
   verified=row.get('point_in_time_sources_verified') is True
   if verified:
    verified_scored+=1
    verified_by_game[str(row.get('game_id'))][str(row.get('model_version'))]=row
   else:unverified_scored+=1
  for row in (report.get('market_probability_comparison') or {}).get('games',[]):
   key=(str(row.get('game_id')),str(row.get('model_version')))
   prior=market_by_model[str(row.get('model_version'))].get(key[0])
   if prior and prior.get('actual')!=row.get('actual'):
    raise ValueError('Market and model comparisons disagree on official NHL result')
   market_by_model[str(row.get('model_version'))][key[0]]=row
 models=sorted({model for by_model in verified_by_game.values() for model in by_model})
 paired=[]
 for i,model_a in enumerate(models):
  for model_b in models[i+1:]:
   shared=sorted(gid for gid,by_model in verified_by_game.items() if model_a in by_model and model_b in by_model)
   if not shared:continue
   rows_a=[verified_by_game[gid][model_a] for gid in shared]
   rows_b=[verified_by_game[gid][model_b] for gid in shared]
   if any(a.get('actual')!=b.get('actual') for a,b in zip(rows_a,rows_b)):
    raise ValueError('Paired NHL forecasts have conflicting official outcomes')
   n=len(shared)
   acc_a=sum(r.get('modal_correct') is True for r in rows_a)/n
   acc_b=sum(r.get('modal_correct') is True for r in rows_b)/n
   brier_a=sum(float(r['brier']) for r in rows_a)/n
   brier_b=sum(float(r['brier']) for r in rows_b)/n
   log_a=sum(float(r['log_loss']) for r in rows_a)/n
   log_b=sum(float(r['log_loss']) for r in rows_b)/n
   paired.append({'model_a':model_a,'model_b':model_b,'n':n,
    'model_a_accuracy':round(acc_a,6),'model_b_accuracy':round(acc_b,6),
    'model_a_brier':round(brier_a,6),'model_b_brier':round(brier_b,6),
    'delta_brier_a_minus_b':round(brier_a-brier_b,6),
    'model_a_log_loss':round(log_a,6),'model_b_log_loss':round(log_b,6),
    'delta_log_loss_a_minus_b':round(log_a-log_b,6),
    'common_game_ids':shared})
 market_vs_model=[]
 for model,by_game in sorted(market_by_model.items()):
  values=[by_game[gid] for gid in sorted(by_game)]
  n=len(values)
  if not n:continue
  avg=lambda key:round(sum(float(row[key]) for row in values)/n,6)
  market_vs_model.append({'model_version':model,'n':n,
   'market_accuracy':round(sum(row.get('market_correct') is True for row in values)/n,6),
   'model_accuracy':round(sum(row.get('model_correct') is True for row in values)/n,6),
   'market_brier':avg('market_brier'),'model_brier':avg('model_brier'),
   'delta_brier_model_minus_market':round(avg('model_brier')-avg('market_brier'),6),
   'market_log_loss':avg('market_log_loss'),'model_log_loss':avg('model_log_loss'),
   'delta_log_loss_model_minus_market':round(avg('model_log_loss')-avg('market_log_loss'),6),
   'common_game_ids':sorted(by_game)})
 return {'kind':'nhl_retrospective_audit_v1',
  'selection_policy':'Un único pronóstico congelado por partido/modelo/mercado: primera emisión válida antes del inicio; resultados NHL oficiales.',
  'paired_policy':'Solo ganador (ML), fuentes pregame verificadas y mismos game_id con resultado oficial; no se imputan modelos ni se promedian escenarios.',
  'coverage':{'official_games':official_games,'forecast_games':forecast_games,
   'graded_forecast_games':graded_games,'unpredicted_official_games':official_games-forecast_games,
   'ungraded_forecast_games':forecast_games-graded_games,
   'partially_graded_forecast_games':len(partial_results),
   'verified_scored_ml_predictions':verified_scored,'unverified_scored_ml_predictions':unverified_scored,
   'two_way_market_paired_predictions':sum(len(rows) for rows in market_by_model.values())},
  'paired_ml_comparisons':paired,'market_vs_model_comparisons':market_vs_model,'gaps':gaps+partial_results,
  'automatic_parameter_updates':False,
  'limitations':['Acierto direccional no sustituye Brier ni log loss.','Una muestra pequeña o sin partidos coincidentes no permite concluir superioridad.','Las salidas no verificadas se excluyen de la comparación pareada.']}


def update_index(repo):
 repo=Path(repo);reports=[read(p) for p in sorted((repo/'frontend/data/nhl-postmortems').glob('*.json'))]
 summary={'kind':'nhl_postmortem_index','automatic_parameter_updates':False,
  'retrospective_audit':retrospective_audit(reports),
  'days':[{**{k:r.get(k) for k in ('date','status','complete','official_games','forecast_games','graded_games','market_forecasts_scored','metrics','revision_sha256','generated_at_utc','market_probability_comparison')},
   'player_props':{k:r.get('player_props',{}).get(k) for k in ('status','forecast_games','graded_games','forecast_players','graded_players','metrics')}} for r in reports]}
 write(repo/'frontend/data/nhl-postmortem-latest.json',summary)
 return summary

def run(repo,days,get=fetch_json,now=None,get_report=None):
 outputs=[]
 for day in sorted(set(days)):
  core,sources,forecasts=analyze(Path(repo),day,get,now,get_report);outputs.append(save(repo,core,sources,forecasts,now))
 update_index(repo);return outputs

def main():
 p=argparse.ArgumentParser();p.add_argument('--date');p.add_argument('--lookback',type=int,default=7);p.add_argument('--repo',default='.')
 args=p.parse_args();today=datetime.now(TZ).date()
 if not 1<=args.lookback<=30:raise ValueError('Lookback must be 1 through 30')
 days=[args.date] if args.date else [(today-timedelta(days=i)).isoformat() for i in range(1,args.lookback+1)]
 result=run(Path(args.repo).resolve(),days,get_report=fetch_gamecenter_report);print(json.dumps(result,indent=2))
 for item in result:
  if item.get('source_errors'):print('::warning::NHL '+item['date']+' has source errors; missing results were not scored')
if __name__=='__main__':main()
