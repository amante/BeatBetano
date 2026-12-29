"""Daily five-sport forecast runner; isolate source failures and retain revisions."""
import argparse
import os
import csv
import io
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from multisport.contract import SPORTS, utc
from multisport.daily_forecasts import publish
from multisport.model_registry import registry_report
from multisport.data_lineage import digest

ROOT=Path(__file__).resolve().parents[1]
NBA_LEAGUE_TIME=ZoneInfo('America/New_York')
SOCCER_LEAGUE_TIME=ZoneInfo('Europe/London')


def nba_history_window(history, as_of):
    # ESPN uses league days, which can span two UTC dates.
    start = max(utc(g['tipoff_utc']).astimezone(NBA_LEAGUE_TIME).date() for g in history)
    end = utc(as_of).astimezone(NBA_LEAGUE_TIME).date() - timedelta(days=1)
    return start, end


def _soccer_canonical(name):
    # Exact presentation suffix normalization only; no fuzzy team matching.
    return name.removesuffix(' FC').removesuffix(' AFC').removeprefix('AFC ')


def _completed_epl_rows(results_history, teams, latest_static_date, cutoff_date, as_of):
    """Use only already-final ESPN EPL results strictly before the target matchday."""
    aliases={}
    for name in teams:
        aliases.setdefault(_soccer_canonical(name),[]).append(name)
    rows=[]
    seen={}
    for item in results_history or []:
        if (item.get('sport')!='soccer' or item.get('league')!='Premier League'
                or item.get('country') not in (None,'England') or item.get('completed') is not True):
            continue
        try:
            start=utc(item['start_utc'])
            if start>=utc(as_of):
                continue
            local_date=start.astimezone(SOCCER_LEAGUE_TIME).date().isoformat()
            if not (latest_static_date < local_date < cutoff_date):
                continue
            if item.get('status') not in ('STATUS_FULL_TIME','STATUS_FINAL','STATUS_FINAL_AET','STATUS_FINAL_PEN'):
                continue
            scores=[]
            for field in ('home_score','away_score'):
                value=item.get(field)
                if isinstance(value,str) and value.isdigit():value=int(value)
                if type(value) is not int or value<0:raise ValueError('invalid final score')
                scores.append(value)
            names=[]
            for side in ('home','away'):
                matches=aliases.get(_soccer_canonical(str(item.get(side,''))),[])
                if len(matches)!=1:raise ValueError('unmapped or ambiguous team name')
                names.append(matches[0])
            if names[0]==names[1]:raise ValueError('same team on both sides')
            key=(local_date,names[0],names[1])
            row={'id':str(item.get('id') or item.get('source_event_id') or ':'.join(key)),
                 'date':local_date,'home':names[0],'away':names[1],'hg':scores[0],'ag':scores[1]}
        except (KeyError,TypeError,ValueError):
            # Malformed or unresolvable rows never become model inputs.
            continue
        old=seen.get(key)
        if old is not None and old!=row:
            raise ValueError('Conflicting finalized result for '+':'.join(key))
        if old is None:
            seen[key]=row
            rows.append(row)
    return sorted(rows,key=lambda row:(row['date'],row['id']))

def _soccer_base_fixture(game):
    return (game.get('league')=='Premier League' and
            game.get('competition_id') in (None,'eng.1') and
            game.get('country') in (None,'England'))


def soccer_source(games,as_of,cache,results_history=None):
    supported=[game for game in games if _soccer_base_fixture(game)]
    if not supported:
        # Calendar-only competitions never trigger an EPL fit or receive a proxy forecast.
        return {'as_of_utc':as_of,'odds_used_in_sport_model':False,
                'events':[{'event_id':g['id'],'home':g['home'],'away':g['away'],
                           'start_utc':g['start_utc'],
                           'missing_baseline_reason':'Competition is calendar-only; no approved league predictor'}
                          for g in games]}
    from soccer.data import load_history
    from soccer.poisson import fit,predict
    static_rows,manifest=load_history(ROOT/'reports/soccer/base-2026-11-02/history')
    policy=json.loads((ROOT/'reports/soccer/base-2026-11-02/backtest.json').read_text())
    penalty=policy['selected_penalty']
    latest_static_date=max(row['date'] for row in static_rows)
    cutoff_date=min(utc(game['start_utc']).astimezone(SOCCER_LEAGUE_TIME).date().isoformat() for game in supported)
    cutoff_utc=datetime.combine(datetime.fromisoformat(cutoff_date).date(),datetime.min.time(),
                                tzinfo=SOCCER_LEAGUE_TIME).astimezone(timezone.utc).isoformat()
    dynamic_rows=_completed_epl_rows(results_history, {name for row in static_rows for name in (row['home'],row['away'])},
                                     latest_static_date,cutoff_date,as_of)
    rows=static_rows+dynamic_rows
    model_code=(ROOT/'soccer/poisson.py').read_text()
    key=digest({'manifest':manifest,'training_rows':rows,'penalty':penalty,'model_code':model_code,
                'policy':'expanding-epl-history-strictly-before-target-local-matchday-v1'})
    path=Path(cache)/('soccer-model-'+key+'.json')
    if path.exists():model=json.loads(path.read_text())
    else:
        model=fit(rows,penalty)
        path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('x') as f:json.dump(model,f)
    training_latest_event_date=max((row['date'] for row in rows),default=None)
    training_data_sha256=digest(rows)
    lookup={}
    for name in model['teams']:lookup.setdefault(_soccer_canonical(name),[]).append(name)
    events=[]
    for game in games:
        e={'event_id':game['id'],'home':game['home'],'away':game['away'],'start_utc':game['start_utc'],
           'model_version':'soccer-epl-poisson-expanding-v1',
           'training_data_sha256':training_data_sha256,
           'training_latest_event_date':training_latest_event_date,
           'assumptions':['Premier League Poisson model with fixed validation-selected regularization and finalized results strictly before the target UK matchday.','No lineup, availability or odds adjustment.'],
           'unresolved_inputs':['Confirmed lineup and current availability']}
        names=[lookup.get(_soccer_canonical(game[side]),[]) for side in ('home','away')]
        if _soccer_base_fixture(game) and all(len(v)==1 for v in names):
            target_date=utc(game['start_utc']).astimezone(SOCCER_LEAGUE_TIME).date().isoformat()
            e['probabilities']=predict(model,names[0][0],names[1][0],target_date)['probabilities']
        else:e['missing_baseline_reason']='No supported league model or unique historical team mapping'
        events.append(e)
    return {'as_of_utc':as_of,'events':events,'odds_used_in_sport_model':False,
            'model_provenance':{
                'model_code_sha256':digest(model_code),
                'data_role':'completed_season_training_history_plus_point_in_time_finalized_results',
                'training_data_sha256':digest(rows),
                'training_manifest_sha256':digest(manifest),
                'results_history_sha256':digest(results_history or []),
                'dynamic_finalized_rows':len(dynamic_rows),
                'results_capture_limit':'Shared results history has no per-row capture timestamp; only completed rows loaded before this run and before the UK matchday are eligible.',
                'training_cutoff_utc':cutoff_utc,
                'training_cutoff_local_date':cutoff_date,
                'training_latest_event_date':training_latest_event_date,
                'model_code_revision':os.environ.get('GITHUB_SHA') or None,
                'model_family':'soccer-existing-poisson'}}


def generate_source(sport,games,as_of,workdir,archive,tennis_history=None,results_history=None):
    workdir=Path(workdir);workdir.mkdir(parents=True,exist_ok=True)
    if sport=='soccer':return soccer_source(games,as_of,workdir/'cache',results_history=results_history)
    if sport=='tennis':
        from tennis.player_elo import build_source
        base=build_source(games,as_of,tennis_history or [],os.environ.get('GITHUB_SHA'))
        from copy import deepcopy
        try:
            from tennis.challenger import attach
            result=attach(deepcopy(base),games,tennis_history or [],as_of)
        except Exception as exc:
            # A research-only failure must not suppress the established baseline.
            result=base
            result['tennis_shadow']={'status':'source_error','error':str(exc)[:500],
                                     'automatic_promotion':False}
        try:
            from tennis.integrated_shadow import attach as attach_integrated
            return attach_integrated(deepcopy(result),games,tennis_history or [],as_of)
        except Exception as exc:
            # Isolate the frozen integrated shadow from BASE and legacy research.
            result['tennis_integrated_shadow']={'status':'source_error','error':str(exc)[:500],
                                                'automatic_promotion':False}
            return result
    # Keep legacy sport import paths isolated by invoking their real daily entrypoints.
    outputs=[]
    days=sorted({utc(g['start_utc']).astimezone(NBA_LEAGUE_TIME).date().isoformat() for g in games})
    history=None
    if sport=='nba':
        sys.path.insert(0,str(ROOT/'nba'))
        from history_store import daily_delta
        raw=ROOT/'reports/nba-2026-11-04/history.json'
        import hashlib
        manifest=json.loads(raw.with_name('manifest.json').read_text())
        if hashlib.sha256(raw.read_bytes()).hexdigest()!=manifest['files']['history.json']:
            raise ValueError('Historical NBA ledger digest mismatch')
        history_rows=json.loads(raw.read_text())
        start,end=nba_history_window(history_rows,as_of)
        delta,_=daily_delta(workdir/'cache/nba-deltas',start.isoformat(),end.isoformat()) if start<=end else ([],{})
        merged={str(g['game_id']):g for g in history_rows}
        for g in delta:
            if str(g['game_id']) in merged and merged[str(g['game_id'])]!=g:
                raise ValueError('Conflicting NBA result in daily delta')
            merged[str(g['game_id'])]=g
        history=workdir/'nba-history.json';history.write_text(json.dumps(list(merged.values())))
    elif sport=='nfl':
        import requests
        NFL_URL='https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv'
        history=workdir/'cache'/('nfl-'+utc(as_of).date().isoformat()+'.csv')
        if not history.exists():
            response=requests.get(NFL_URL,timeout=40);response.raise_for_status()
            if not {'home_team','away_team','season','gameday'}<=set(next(csv.reader(io.StringIO(response.text)))):
                raise ValueError('Unexpected NFL history schema')
            history.parent.mkdir(parents=True,exist_ok=True)
            with history.open('x') as f:f.write(response.text)
    for day in days:
        output=workdir/(sport+'-'+day+'-'+digest(as_of)[:12]+'.json')
        script={'nba':'nba/daily_pipeline.py','nfl':'nfl/nfl_hoy.py','nhl':'nhl/nhl_hoy.py'}[sport]
        command=[sys.executable,str(ROOT/script),'--date',day,'--output',str(output),'--forecast-archive',str(archive)]
        if history is not None:command+=['--history',str(history)]
        if sport=='nba':command+=['--allow-empty','--capture-availability','--capture-team-metrics']
        done=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,timeout=240 if sport=='nba' else 180)
        if done.returncode:raise ValueError(sport+' source generation failed: '+done.stderr[-800:])
        if output.exists():outputs.append(json.loads(output.read_text()))
    # Each real CLI already emits its own dated snapshots; return its raw output
    # for status accounting, not to assert a new common source observation time.
    return outputs


def coverage_bindings(sport, games, sources, publications):
    """Bind provider-specific event IDs by audited teams and exact start time."""
    available={e['event_id'] for p in publications for e in p['events']
               if e['status'] in ('published','reused')}
    bindings=[]
    if sport=='nhl':
        from nhl.pulso_goalie_multisource_257 import TEAM_NAMES
        import unicodedata
        def normalized(value):
            text=unicodedata.normalize('NFKD',value).casefold().replace('.','')
            return " ".join(''.join(c for c in text if not unicodedata.combining(c)).split())
        names={normalized(name):code for code,name in TEAM_NAMES.items()}
        def team_code(value):return names.get(normalized(value))
        identities={}
        for source in sources:
            for row in source.get('events',source.get('games',[])):
                sid=str(row.get('event_id') or row.get('game_id'))
                identity=(row.get('home_team') or row.get('home'),row.get('away_team') or row.get('away'),
                          utc(row['start_utc']))
                identities.setdefault(sid,set()).add(identity)
        for game in games:
            requested=(team_code(game['home']),team_code(game['away']),utc(game['start_utc']))
            matches=[sid for sid,values in identities.items()
                     if requested[0] and requested[1] and values=={requested}]
            if len(matches)==1:
                bindings.append({'fixture_id':str(game['id']),'forecast_event_id':matches[0],
                                 'method':'explicit_team_name_crosswalk_and_exact_start',
                                 'forecast_available':matches[0] in available})
    else:
        # These adapters use the same ESPN/provider fixture IDs as the collector.
        for game in games:
            gid=str(game['id'])
            bindings.append({'fixture_id':gid,'forecast_event_id':gid,
                             'method':'same_provider_event_id','forecast_available':gid in available})
    matched={b['fixture_id'] for b in bindings if b['forecast_available']}
    return bindings,sorted({str(g['id']) for g in games}-matched)


def run(feed,archive,workdir,provider=generate_source,results_history=None,release_records=None):
    Path(archive).mkdir(parents=True,exist_ok=True)
    now=datetime.now(timezone.utc).isoformat()
    # Latest runtime, not the collector's earlier clock, decides remaining fixtures.
    active=[g for g in feed['games'] if not g.get('completed') and utc(g['start_utc'])>utc(now)
            and g.get('status') in ('STATUS_SCHEDULED','scheduled')]
    release_records=release_records or []
    registry_report(release_records)
    report={'as_of_utc':now,'sports':{},'errors':[],'selection_approval_changed':False,
            'release_registry_sha256':digest(release_records)}
    for sport in SPORTS:
        sport_now=datetime.now(timezone.utc).isoformat()
        games=[g for g in active if g['sport']==sport and utc(g['start_utc'])>utc(sport_now)]
        scoreboard_errors=[e for e in feed.get('errors',[]) if e.get('sport')==sport] if sport in ('tennis','soccer') else []
        if not games:
            report['sports'][sport]={'status':'no_pending_fixtures' if not scoreboard_errors else 'source_error','events':[]}
            if scoreboard_errors:
                report['errors'].append({'sport':sport,'type':'incomplete_scoreboard','detail':scoreboard_errors[:20]})
            continue
        try:
            if provider is generate_source and sport in ('tennis','soccer'):
                if sport=='tennis':
                    kwargs={'tennis_history':[r for r in (results_history or []) if r.get('sport')=='tennis']
                            + [r for r in feed['games'] if r.get('sport')=='tennis' and r.get('completed')]}
                else:
                    kwargs={'results_history':results_history or []}
                sources=provider(sport,games,sport_now,workdir,archive,**kwargs)
            else:
                sources=provider(sport,games,sport_now,workdir,archive)
            if isinstance(sources,dict):sources=[sources]
            publications=[publish(sport,s,archive,revision='daily-'+sport,live_only=True,
                                 release_records=release_records) for s in sources]
            integration = []
            if sport == 'nba':
                seals = {s.get('content_sha256') for s in sources if s.get('content_sha256')}
                for path in Path(workdir).glob('nba-*.integration.json'):
                    diagnostic = json.loads(path.read_text())
                    if diagnostic.get('baseline_snapshot_sha256') in seals:
                        integration.append(diagnostic)
            bindings,missing=coverage_bindings(sport,games,sources,publications)
            release_counts={}
            for publication in publications:
                for status,count in publication.get('release_status_counts',{}).items():
                    release_counts[status]=release_counts.get(status,0)+count
            report['sports'][sport]={'status':'processed' if not missing else 'partial_forecast_coverage',
                                    'publications':publications,'release_status_counts':release_counts,
                                    'fixtures_requested':len(games),
                                    'fixtures_with_forecast':len(games)-len(missing),'fixture_bindings':bindings,
                                    'missing_baseline_fixture_ids':missing}
            if sport == 'nba':report['sports'][sport]['sporting_integration']=integration
            if sport == 'tennis':
                report['sports'][sport]['surface_ctl_research']=[{
                    'summary':s.get('tennis_shadow'),
                    'events':[{'event_id':e['event_id'],'research':e.get('surface_ctl_shadow')}
                              for e in s.get('events',[])]} for s in sources]
                report['sports'][sport]['integrated_tennis_research']=[{
                    'summary':s.get('tennis_integrated_shadow'),
                    'events':[{'event_id':e['event_id'],'research':e.get('integrated_tennis_shadow')}
                              for e in s.get('events',[])]} for s in sources]
            if scoreboard_errors:
                report['sports'][sport]['scoreboard_partial']=True
                report['errors'].append({'sport':sport,'type':'incomplete_scoreboard','detail':scoreboard_errors[:20]})
        except Exception as exc:
            # A failed sport must not suppress another sport's baseline or erase its archive.
            error={'sport':sport,'type':type(exc).__name__,'detail':str(exc)[:1200]}
            report['errors'].append(error)
            report['sports'][sport]={'status':'source_error','fixtures_requested':len(games),'error':error}
    report['status']='partial_source_failure' if report['errors'] else 'partial_forecast_coverage' if any(v['status']=='partial_forecast_coverage' for v in report['sports'].values()) else 'completed'
    return report


def main():
    p=argparse.ArgumentParser()
    for key in ('fixtures','archive','workdir','summary'):p.add_argument('--'+key,required=True)
    p.add_argument('--results-history',default='frontend/data/history.json')
    p.add_argument('--release-registry',default='multisport/forecast_release_registry.json')
    a=p.parse_args()
    history_path=Path(a.results_history)
    results_history=json.loads(history_path.read_text()) if history_path.exists() else []
    release_path=Path(a.release_registry)
    release_document=json.loads(release_path.read_text()) if release_path.exists() else {'schema_version':1,'models':[]}
    if release_document.get('schema_version')!=1 or not isinstance(release_document.get('models'),list):
        raise ValueError('Invalid forecast release registry schema')
    report=run(json.loads(Path(a.fixtures).read_text()),a.archive,a.workdir,
               results_history=results_history,release_records=release_document['models'])
    output=Path(a.summary);output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,indent=2))
    print(json.dumps({'status':report['status'],'sports':{k:v['status'] for k,v in report['sports'].items()}}))


if __name__=='__main__':main()
