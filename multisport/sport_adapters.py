"""Read-only adapters to common five-sport evidence/report format.

No claim of certified official forecasts: raw pipeline forecasts remain
research candidates until source lineage and independent validation exist.
"""
import argparse,json,math,copy
from pathlib import Path
from datetime import datetime,timezone
from multisport.model_registry import SPORTS
from multisport.contract import validate_report
from multisport.quality_gate import assess
from multisport.forecast_revisions import make_forecast, snapshot, save_snapshot
from multisport.data_lineage import digest, verify_manifest

def utc(value):
    d=datetime.fromisoformat(str(value).replace("Z","+00:00"))
    if d.tzinfo is None:raise ValueError("Missing timezone")
    return d.astimezone(timezone.utc).isoformat().replace("+00:00","Z")


def verified_nhl_input_snapshot(source,event,stamp):
    if source.get('odds_used_in_sport_model') is not False:
        return False
    provenance=source.get('model_provenance') or {}
    snapshots=provenance.get('point_in_time_source_snapshots') or {}
    standings=snapshots.get('standings') or {}
    schedule=snapshots.get('schedule') or {}
    try:
        for key in ('model_code_sha256','predictor_input_sha256','schedule_input_sha256'):
            value=provenance.get(key)
            if not isinstance(value,str) or len(value)!=64 or any(ch not in '0123456789abcdef' for ch in value):
                return False
        revision=provenance.get('model_code_revision')
        if not isinstance(revision,str) or len(revision)<7 or any(ch not in '0123456789abcdef' for ch in revision):
            return False
        for entry,expected,path in (
            (standings,provenance.get('predictor_input_sha256'),'/standings/'),
            (schedule,provenance.get('schedule_input_sha256'),'/score/'),
        ):
            source_id=entry.get('source_id')
            data=entry.get('data')
            if not isinstance(source_id,str) or not source_id.startswith('https://api-web.nhle.com/v1'+path):
                return False
            if not isinstance(data,(dict,list)) or entry.get('content_sha256')!=digest(data) or entry.get('content_sha256')!=expected:
                return False
        fixture_rows=schedule.get('data')
        if not isinstance(fixture_rows,list):
            return False
        fixtures={str(row.get('event_id')):row for row in fixture_rows if isinstance(row,dict)}
        event_id=str(event.get('event_id') or event.get('game_id') or '')
        fixture=fixtures.get(event_id)
        if not fixture or fixture.get('game_type')!=2 or fixture.get('game_state') not in ('FUT','PRE'):
            return False
        if str(fixture.get('home_team'))!=str(event.get('home_team') or event.get('home')):
            return False
        if str(fixture.get('away_team'))!=str(event.get('away_team') or event.get('away')):
            return False
        if utc(fixture.get('start_utc'))!=utc(event.get('start_utc') or event.get('tipoff_utc')):
            return False
        if (event.get('line_pair_probability_effect') or {}).get('applied') is True:
            return False
        standings_data=standings.get('data')
        home=standings_data.get(str(fixture['home_team'])) if isinstance(standings_data,dict) else None
        away=standings_data.get(str(fixture['away_team'])) if isinstance(standings_data,dict) else None
        if not all(isinstance(row,dict) and type(row.get('games')) is int and type(row.get('goal_diff')) in (int,float) for row in (home,away)):
            return False
        def quality(row):
            return row['goal_diff']/(row['games']+10)
        diff=max(-3,min(3,quality(home)-quality(away)))
        expected=round(1/(1+math.exp(-(0.16+0.35*diff))),6)
        actual=event.get('statistical_p_home')
        if type(actual) not in (int,float) or round(actual,6)!=expected:
            return False
        if type(event.get('statistical_p_away')) not in (int,float) or round(event['statistical_p_away'],6)!=round(1-expected,6):
            return False
        start=event.get('start_utc') or event.get('tipoff_utc')
        manifest={'prediction_as_of_utc':stamp,'event_start_utc':start,'odds_used_in_model':False,
                  'sources':[{'source_id':entry['source_id'],'observed_at_utc':entry.get('observed_at_utc'),
                              'content_sha256':entry['content_sha256']} for entry in (standings,schedule)]}
        verify_manifest(manifest)
        if any(utc(entry['observed_at_utc'])>utc(stamp) for entry in (standings,schedule)):
            return False
        return True
    except (KeyError,TypeError,ValueError,OverflowError):
        return False

def source_probabilities(sport, event):
    values=event.get('forecast_probabilities')
    if values is not None:
        return values,'forecast_probabilities'
    if sport=='soccer':
        values=event.get('probabilities')
        if isinstance(values,list) and len(values)==3:
            return dict(zip(('home','draw','away'),values)),'probabilities'
        if isinstance(values,dict):return values,'probabilities'
        return None,None
    for key in (('hybrid_p_home','p_challenger','elo_p_home','historical_elo_candidate','statistical_p_home','p_home','p_home_elo','baseline_p_home') if sport=='nba' else ('elo_p_home','historical_elo_candidate','statistical_p_home','p_home','p_home_elo','baseline_p_home','p_challenger')):
        if event.get(key) is not None:
            p=event[key]
            if type(p) not in (int,float):raise ValueError('Invalid source forecast probability')
            away_key = key.replace('home', 'away')
            if away_key != key and event.get(away_key) is not None:
                away = event[away_key]
                if type(away) not in (int, float) or not math.isfinite(away) or abs(p + away - 1) > 1e-6:
                    raise ValueError('Source home/away probabilities contradict each other')
            return {'home':p,'away':1-p},key
    illustrative=event.get('illustrative_ml')
    if isinstance(illustrative,dict) and illustrative.get('home') is not None:
        p=illustrative['home']
        if type(p) not in (int,float):raise ValueError('Invalid source forecast probability')
        return {'home':p,'away':illustrative.get('away',1-p)},'illustrative_ml'
    return None,None


def adapt(sport,source,revision="unrecorded",stage="initial"):
    if sport not in SPORTS:raise ValueError("Unsupported sport")
    if source.get('odds_used') is True or source.get('odds_used_in_sport_model') is True:
        raise ValueError('Market odds prohibited')
    stamp=source.get("as_of_utc") or source.get("created_at_utc")
    if not stamp:raise ValueError("Missing evidence timestamp")
    stamp=utc(stamp)
    games=source.get("predictions") if sport=="nba" else source.get("games",source.get("events")) if sport=="nhl" else source.get("events")
    if not isinstance(games,list):raise ValueError("Missing source event list")
    events=[]
    quality_context = {
        'source_input_declares_no_odds': source.get('odds_used') is False or source.get('odds_used_in_sport_model') is False,
        'expected_event_ids': copy.deepcopy(source.get('expected_event_ids')),
        'actual_event_ids': [str(x.get('event_id') or x.get('game_id')) for x in games],
    }
    for x in games:
        gid=x.get("event_id") or x.get("game_id")
        start=x.get("start_utc") or x.get("tipoff_utc") or x.get("start_time_utc")
        home=x.get("home_team") or x.get("home")
        away=x.get("away_team") or x.get("away")
        if not (gid and start and home and away):raise ValueError("Incomplete match identity and start")
        for key in ('observed_at_utc','feature_as_of_utc','prediction_as_of_utc'):
            if x.get(key) is not None and datetime.fromisoformat(utc(x[key]).replace('Z','+00:00'))>datetime.fromisoformat(stamp.replace('Z','+00:00')):
                raise ValueError('Source observation follows forecast cutoff')
        values,source_key=source_probabilities(sport,x)
        forecast=None
        experimental_forecasts=[]
        baseline_probability=None
        challenger_probability=None
        # NBA's official baseline is Elo. The guarded challenger remains a
        # separately labeled candidate and never silently replaces that baseline.
        elo_home=x.get('elo_p_home')
        if sport=='nba' and x.get('forecast_probabilities') is None and type(elo_home) in (int,float) and math.isfinite(elo_home) and 0<elo_home<1:
            baseline_probability=elo_home
            values={'home':elo_home,'away':1-elo_home}
            source_key='elo_p_home'
            hybrid_home=x.get('hybrid_p_home')
            if type(hybrid_home) in (int,float) and math.isfinite(hybrid_home) and 0<hybrid_home<1:
                route=str(x.get('hybrid_route') or 'selected')
                experimental_forecasts.append(make_forecast(
                    sport,{'home':hybrid_home,'away':1-hybrid_home},
                    'nba-existing-baselines-hybrid-'+route,stage,
                    assumptions=['Experimental guarded NBA challenger; shown separately from Elo baseline.'],
                    unresolved_inputs=['Out-of-sample calibration and production approval are pending.'],
                    forecast_role='experimental'))
                challenger_probability=hybrid_home
        # The NHL trio/pair adjustment is a challenger; preserve the standings
        # probability as the published baseline and archive the candidate beside it.
        if sport=='nhl' and (x.get('line_pair_probability_effect') or {}).get('applied') is True:
            base_home=x.get('baseline_statistical_p_home')
            candidate_home=values.get('home') if isinstance(values,dict) else None
            if (type(base_home) in (int,float) and math.isfinite(base_home) and 0<base_home<1
                    and type(candidate_home) in (int,float) and math.isfinite(candidate_home) and 0<candidate_home<1):
                experimental_forecasts.append(make_forecast(
                    sport,{'home':candidate_home,'away':1-candidate_home},
                    'nhl-prior-day-standings+line-pair-experimental-v1',stage,
                    assumptions=['Experimental 5v5 line/pair adjustment; kept separate from the standings baseline.'],
                    unresolved_inputs=['Independent out-of-sample validation and production approval are pending.'],
                    forecast_role='experimental'))
                baseline_probability=base_home
                challenger_probability=candidate_home
                values={'home':base_home,'away':1-base_home}
                source_key='baseline_statistical_p_home'
        forecast_role='base'
        if values is not None:
            model_version=str(x.get('model_version') or source.get('model_version') or revision)
            if sport=='nba':
                if source_key=='hybrid_p_home':
                    model_version+='-hybrid-'+str(x.get('hybrid_route') or 'selected')
                    forecast_role='experimental'
                elif source_key in ('challenger_p_home','p_challenger'):
                    forecast_role='experimental'
                elif source_key=='elo_p_home':
                    model_version='nba-existing-baselines'
                    forecast_role='base'
            if sport=='nhl' and source_key=='baseline_statistical_p_home':
                model_version='nhl-prior-day-standings'
                forecast_role='base'
            if sport=='nfl' and source_key=='historical_elo_candidate':
                forecast_role='experimental'
            if sport=='nhl' and 'line-pair-experimental' in model_version:
                forecast_role='experimental'
            forecast=make_forecast(sport,values,model_version,stage,
                assumptions=x.get('assumptions',['Existing source-model forecast; availability has not been independently audited by this adapter.']),
                unresolved_inputs=x.get('unresolved_inputs',['Current lineup and availability not verified by this adapter']),
                forecast_role=forecast_role)
            if sport=='nba' and forecast_role=='base' and baseline_probability is None:
                baseline_probability=values.get('home')
            if sport in ('nba','nfl') and forecast_role=='experimental' and challenger_probability is None:
                challenger_probability=values.get('home')
            point_in_time_verified=verified_nhl_input_snapshot(source,x,stamp) if sport=='nhl' else False
            forecast['point_in_time_sources_verified']=point_in_time_verified
            forecast['source_probability_field']=source_key
            forecast['source_classification']='illustrative' if source_key=='illustrative_ml' else 'unvalidated_model_output'
            if sport=='nhl' and isinstance(x.get('rotowire_pregame_evidence'),dict):
                forecast['rotowire_pregame_evidence']=copy.deepcopy(x['rotowire_pregame_evidence'])
        # Keep unvalidated candidates distinct from the baseline distribution.
        event_record={"event_id":str(gid),"start_utc":utc(start),
                       "participants":[str(home),str(away)],
                       "official_baseline":baseline_probability,"challenger":challenger_probability,
                       "final_probability":None,"forecast":forecast,
                       "experimental_forecasts":experimental_forecasts,
                       "forecast_unavailable_reason":x.get("missing_baseline_reason") if forecast is None else None,
                       "source_candidate_available":forecast is not None,
                       "point_in_time_sources_verified":forecast.get("point_in_time_sources_verified",False) if forecast else False}
        if sport=="tennis" and x.get("home_player_id") and x.get("away_player_id"):
            event_record["participant_ids"]=[str(x["home_player_id"]),str(x["away_player_id"])]
        event_record['quality_evidence'] = copy.deepcopy(x.get('quality_evidence', {}))
        event_record['quality_gate'] = assess(sport, event_record, stamp, quality_context)
        if event_record['quality_gate']['contradictions']:
            raise ValueError('Data quality contradiction for ' + str(gid) + ': ' + '; '.join(event_record['quality_gate']['contradictions']))
        events.append(event_record)
    report={"sport":sport,"as_of_utc":stamp,"odds_used_in_sport_model":False,
            "events":events,"source_revision":revision,
            "verified_point_in_time_source":bool(events) and all(event.get("point_in_time_sources_verified") is True for event in events),
            "source_input_declares_no_odds":source.get("odds_used") is False or source.get("odds_used_in_sport_model") is False,
            "automatic_promotion":False, "quality_context":quality_context}
    # The no-odds field is a publication policy, not an audit that the original
    # source really omitted prices. The original source must be audited.
    validate_report(report)
    return report

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--sport",required=True,choices=SPORTS)
    p.add_argument("--input",required=True);p.add_argument("--output",required=True)
    p.add_argument("--revision",default="unrecorded")
    p.add_argument("--stage",choices=("initial","update","final_pregame"),default="initial")
    p.add_argument("--previous-snapshot")
    a=p.parse_args()
    result=adapt(a.sport,json.loads(Path(a.input).read_text()),a.revision,a.stage)
    previous=json.loads(Path(a.previous_snapshot).read_text()) if a.previous_snapshot else None
    result=snapshot(result,previous)
    path=Path(a.output);path.parent.mkdir(parents=True,exist_ok=True)
    save_snapshot(path,result)
    print(json.dumps({"sport":a.sport,"events":len(result["events"]),
                      "validated_predictions":0,"auto_promoted":False}))
if __name__=="__main__":main()
