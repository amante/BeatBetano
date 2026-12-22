"""Read timestamped sporting sidecars; no availability is inferred from silence."""
import hashlib
import json
from pathlib import Path
from datetime import datetime,time,timezone
from prospective import utc
from official_injury_impact import _official_claims

LEGACY=Path('reports/nba-availability-2026-11-04-2147')
OFFICIAL_REPORT_RELEASE_UTC=time(10,30)

def official_report_module_state(summary,error=None):
    if summary.get('official_injury_report_retrieved') is True:
        return {'status':'available','entered_prediction':False,
                'detail':'Fuente capturada; el modelo actual no aplica ajuste de lesiones.'}
    if error is None and not summary.get('errors',{}).get('official_injury_report'):
        return {'status':'not_observed','entered_prediction':False,
                'detail':'No hay captura de la fuente oficial en este paquete.'}
    failure=error or summary.get('errors',{}).get('official_injury_report') or {}
    if failure.get('error_type') in ('HTTPError','Timeout','ConnectionError','ReadTimeout'):
        return {'status':'failed','entered_prediction':False,'detail':str(failure.get('detail',''))[:500]}
    captured=summary.get('captured_at_utc')
    try:
        at=datetime.fromisoformat(str(captured).replace('Z','+00:00'))
        if at.tzinfo is None:raise ValueError('Capture timestamp must include timezone')
        release=datetime.combine(at.date(),OFFICIAL_REPORT_RELEASE_UTC,tzinfo=timezone.utc)
    except (TypeError,ValueError):
        return {'status':'failed','entered_prediction':False,
                'detail':'No se pudo validar la hora de captura de la fuente oficial.'}
    if at.astimezone(timezone.utc)<release:
        return {'status':'pending','entered_prediction':False,
                'detail':'Captura anterior a las 10:30 UTC; el informe aún puede no estar publicado.'}
    detail=(error or summary.get('errors',{}).get('official_injury_report') or {}).get('detail','Fuente oficial no disponible tras la hora de publicación esperada.')
    return {'status':'failed','entered_prediction':False,'detail':str(detail)[:500]}


def bundles(root):
    folders=sorted((Path(root)/'captures').glob('*'))
    if LEGACY.is_dir():folders=[LEGACY]+folders
    good=[];errors=[]
    for folder in folders:
        try:
            manifest=json.loads((folder/'manifest.json').read_text())
            for name,expected in manifest['files'].items():
                if Path(name).name!=name:raise ValueError('Invalid manifest path')
                if hashlib.sha256((folder/name).read_bytes()).hexdigest()!=expected:raise ValueError('Manifest mismatch')
            summary=json.loads((folder/'summary.json').read_text()) if (folder/'summary.json').is_file() else {}
            source_errors=summary.get('errors',{})
            official_error=source_errors.get('official_injury_report')
            module_status={**official_report_module_state(summary,official_error),
                           'captured_at_utc':summary.get('captured_at_utc')}
            for name,error in source_errors.items():
                if name=='official_injury_report' and module_status['status']=='pending':
                    continue
                errors.append({'path':str(folder),'scope':name,**error})
            good.append({'ref':str(folder),'availability':json.loads((folder/'availability.json').read_text()),
                         'lineups':json.loads((folder/'lineups.json').read_text()),
                         'module_statuses':{'official_injury_report':module_status}})
        except (OSError,ValueError,KeyError,TypeError) as exc:
            errors.append({'path':str(folder),'error_type':type(exc).__name__})
    return good,errors


def team_observation(records,gid,team,tip,as_of):
    availability_candidates=[];lineup_candidates=[]
    for bundle in records:
        availability=bundle['availability'].get('games',{}).get(str(gid),{}).get('teams',{}).get(team,{})
        when=availability.get('observed_at_utc')
        try:timely=bool(when and utc(when)<utc(tip) and utc(when)<=utc(as_of))
        except (ValueError,TypeError):timely=False
        players=availability.get('players',[])
        ids=[str(p.get('player_id') or '').strip() for p in players]
        if not ids or not all(ids) or len(ids)!=len(set(ids)):
            timely=False
        # A roster timestamp alone cannot attest later status observations.
        if timely:
            try:
                when=max([utc(when)]+[utc(src.get('observed_at_utc')) for player in players
                                     for src in player.get('status_sources',[])]).isoformat()
                timely=utc(when)<utc(tip) and utc(when)<=utc(as_of)
            except (TypeError,ValueError):
                timely=False
        if timely and availability.get('roster_complete'):
            availability_candidates.append((utc(when),bundle,availability))

        lineup=bundle['lineups'].get('games',{}).get(str(gid),{}).get('teams',{}).get(team,{})
        lineup_time=lineup.get('observed_at_utc')
        starters=lineup.get('starters',[])
        status=lineup.get('lineup_status')
        try:lineup_timely=bool(lineup_time and utc(lineup_time)<utc(tip) and utc(lineup_time)<=utc(as_of))
        except (ValueError,TypeError):lineup_timely=False
        if lineup_timely and status in ('confirmed','projected') and isinstance(starters,list) and 0<len(starters)<=5 and all(isinstance(name,str) and name.strip() for name in starters) and len({name.strip().casefold() for name in starters})==len(starters):
            if status=='confirmed' and len(starters)!=5:
                continue
            lineup_candidates.append((utc(lineup_time),bundle,lineup))

    availability_choice=max(availability_candidates,key=lambda item:(item[0],item[1]['ref'])) if availability_candidates else None
    lineup_choice=max(lineup_candidates,key=lambda item:(item[0],item[1]['ref'])) if lineup_candidates else None
    if not availability_choice and not lineup_choice:return None

    a_bundle,a=(availability_choice[1],availability_choice[2]) if availability_choice else (None,{})
    l_bundle,lineup=(lineup_choice[1],lineup_choice[2]) if lineup_choice else (None,{})
    observed_times=[item[0] for item in (availability_choice,lineup_choice) if item]
    latest_observed=max(observed_times).isoformat().replace('+00:00','Z')
    ref_bundle=(availability_choice or lineup_choice)[1]
    players=[]
    for player in a.get('players',[]):
        claims=_official_claims(player,as_of,tip)
        verified=len({c['status'] for c in claims})==1 and player['status']!='unknown'
        players.append({**{k:player[k] for k in ('player_id','player','status')},
                        'status_sources':player.get('status_sources',[]),
                        'official_status_verified':verified})
    verified_count=sum(p['official_status_verified'] for p in players)
    return {'observed_at_utc':latest_observed,'source_ref':ref_bundle['ref'],
            'source_url':a.get('roster_source') or lineup.get('source_url'),
            'roster_complete':a.get('roster_complete') is True,
            'allocation_ready':a.get('allocation_ready') is True,
            'players':players,'official_verified_players':verified_count,
            'lineup_source_ref':l_bundle['ref'] if l_bundle else None,
            'provider_starters':lineup.get('starters',[]) if lineup else [],
            'lineup_status':lineup.get('lineup_status','unavailable'),
            'lineup_source_provider':lineup.get('source_provider') or lineup.get('provider'),
            'lineup_source_url':lineup.get('source_url'),
            'lineup_observed_at_utc':lineup.get('observed_at_utc'),
            'official_injury_status_verified':bool(players) and verified_count==len(players),'probabilities_adjusted':False}

def market_observation(records,gid,tip,as_of):
    """Select the latest timestamped RotoWire market context for display only."""
    selected=[]
    for bundle in records:
        context=bundle['lineups'].get('market_contexts',{}).get(str(gid))
        if not isinstance(context,dict) or context.get('display_only') is not True or context.get('model_input') is not False:
            continue
        when=context.get('observed_at_utc')
        try:timely=bool(when and utc(when)<utc(tip) and utc(when)<=utc(as_of))
        except (ValueError,TypeError):timely=False
        if timely and context.get('source_url') and context.get('source_provider'):
            selected.append((utc(when),bundle,context))
    if not selected:return None
    _,bundle,context=max(selected,key=lambda item:(item[0],item[1]['ref']))
    return {**context,'source_ref':bundle['ref']}


def player_ledger(records,observed_games,as_of):
    rows=[];seen_games=set()
    for observed in observed_games:
        game=observed['game'];gid=str(game['game_id']);tip=game['tipoff_utc']
        if gid in seen_games:raise ValueError('Duplicate actual game')
        seen_games.add(gid)
        if utc(observed['observed_at_utc'])>utc(as_of):continue
        if utc(observed['observed_at_utc'])<=utc(tip):raise ValueError('Actual minutes observed before game')
        seen=set()
        for player in observed['players']:
            key=(player['team'],player['player_id'])
            if key in seen:raise ValueError('Duplicate actual player row')
            seen.add(key)
            team=team_observation(records,gid,player['team'],tip,as_of)
            claim=next((p for p in team['players'] if p['player_id']==player['player_id']),None) if team else None
            actual=player['minutes_played']
            rows.append({'game_id':gid,'team':player['team'],'player_id':player['player_id'],'player':player['player'],
                         'tipoff_utc':tip,'pregame_status':claim['status'] if claim else 'unknown',
                         'pregame_observed_at_utc':team['observed_at_utc'] if team else None,
                         'pregame_source_ref':team['source_ref'] if team else None,
                         'minutes_actual':actual,'did_not_play':player['did_not_play'],
                         'outcome_observed_at_utc':observed['observed_at_utc'],
                         'starter_reported_postgame':player.get('starter_reported_postgame'),
                         'fit_for_availability_impact':False,
                         'status':'observed_minutes_with_pretip_context' if claim and type(actual) in (int,float) else 'missing_pretip_context_or_minutes'})
    return {'schema_version':1,'created_at_utc':as_of,'rows':rows,
            'available_player_game_rows':len(rows),'fit_for_validated_impact_training':False,
            'note':'Postgame minutes are targets only; DNP is not proof of a pregame injury. Supplementary statuses are not independently verified active/out history.'}


def actual_games(root):
    result=[]
    for path in sorted((Path(root)/'player-games').glob('*.json')):
        expected=path.with_suffix('.json.sha256').read_text().strip()
        if hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
            raise ValueError('Actual player target integrity mismatch')
        result.append(json.loads(path.read_text()))
    return result
