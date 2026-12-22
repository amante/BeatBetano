"""Publish the accumulated forward cohort and attributed sporting coverage."""
import argparse
import json
from datetime import datetime,timedelta,timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from forward_ledger import load_observations,reconstruct
from forward_capture import DEFAULT_PROTOCOL,verify_sources
from sporting_archive import bundles,team_observation,market_observation
from prospective import utc


def build(protocol,observations,records,as_of,evidence_errors=None):
    ledger=reconstruct(observations,protocol,as_of)
    rows=[]
    for g in ledger['games']:
        teams={t:team_observation(records,g['game_id'],t,g['tipoff_utc'],as_of) for t in (g['home_team'],g['away_team'])}
        market=market_observation(records,g['game_id'],g['tipoff_utc'],as_of)
        rows.append({**g,'sporting':teams,'market_context':market,'sporting_adjustment_applied':False,'plus20_home':None,'plus20_away':None})
    coverage={}
    for obs in sorted(observations,key=lambda o:utc(o['created_at_utc'])):
        if utc(obs['created_at_utc'])>utc(as_of):continue
        for day in obs.get('source_day_coverage',[]):coverage[day['league_date']]=day['observed_at_utc']
        for err in obs.get('source_errors',[]):
            if err.get('league_date'):coverage.pop(err['league_date'],None)
    # A Chile date can overlap two US league dates. Never call an uncovered
    # future day empty just because there are no rows in the current packet.
    chile=ZoneInfo('America/Santiago');ny=ZoneInfo('America/New_York')
    day=utc(protocol['forecast_window_start_utc']).astimezone(chile).date()
    last=utc(protocol['forecast_window_end_exclusive_utc']).astimezone(chile).date()
    calendar={}
    while day<=last:
        start=datetime.combine(day,datetime.min.time(),tzinfo=chile)
        dates={start.astimezone(ny).date().isoformat(),(start+timedelta(days=1,microseconds=-1)).astimezone(ny).date().isoformat()}
        calendar[day.isoformat()]=all(d in coverage for d in dates)
        day+=timedelta(days=1)
    report_states=[bundle.get('module_statuses',{}).get('official_injury_report',{}) for bundle in records]
    report_states=[state for state in report_states if state]
    def capture_order(state):
        try:return utc(state.get('captured_at_utc'))
        except (ValueError,TypeError):return datetime.min.replace(tzinfo=timezone.utc)
    report_states=[state for state in report_states if capture_order(state)<=utc(as_of)]
    report_states.sort(key=capture_order)
    observations_by_team=[team for row in rows for team in row['sporting'].values() if team]
    coverage_audit={
        'team_games_expected':2*len(rows),
        'team_games_observed':len(observations_by_team),
        'complete_projected_fives':sum(t['lineup_status']=='projected' and len(t['provider_starters'])==5 for t in observations_by_team),
        'confirmed_fives':sum(t['lineup_status']=='confirmed' for t in observations_by_team),
        'rotation_ready':sum(t['allocation_ready'] for t in observations_by_team),
        'team_games_with_official_claims':sum(t['official_verified_players']>0 for t in observations_by_team),
        'official_verified_player_observations':sum(t['official_verified_players'] for t in observations_by_team),
        'scope':'latest_pregame_sidecars_not_features_of_first_prediction',
    }
    injury_state=report_states[-1] if report_states else {'status':'not_observed','entered_prediction':False,
        'detail':'No se encontró captura de la fuente oficial.'}
    return {'kind':'nba_forward_publication_v2','as_of_utc':as_of,'protocol_sha256':ledger['protocol_sha256'],
            'last_source_capture_utc':max((o['created_at_utc'] for o in observations if utc(o['created_at_utc'])<=utc(as_of)),key=utc,default=None),
            'games':rows,'sporting_coverage':coverage_audit,'calendar_date_coverage_chile':calendar,
            'source_error_count':len(ledger['source_errors']),'sporting_evidence_errors':evidence_errors or [],
            'module_statuses':[
                {'module':'Probabilidad estadística base','status':'included','entered_prediction':True,
                 'detail':'La probabilidad base se conserva aunque falte evidencia opcional.'},
                {'module':'Informe oficial de lesiones','status':injury_state['status'],
                 'entered_prediction':injury_state.get('entered_prediction') is True,
                 'detail':injury_state.get('detail','')}
            ],
            'performance_metrics':None,'evaluation_status':ledger['performance_evaluation_status'],
            'calibrated':False,'sporting_adjustment_applied':False,'no_odds_input':True,
            'scope_excludes_knicks':True}


def main():
    p=argparse.ArgumentParser();p.add_argument('--protocol',default=DEFAULT_PROTOCOL)
    p.add_argument('--ledger-root',default='reports/nba-forward');p.add_argument('--sporting-root',default='reports/nba-sporting')
    p.add_argument('--output',default='frontend/data/nba-forward-latest.json');a=p.parse_args()
    protocol=json.loads(Path(a.protocol).read_text());verify_sources(protocol)
    if datetime.now(timezone.utc)>=utc(protocol['forecast_window_end_exclusive_utc'])+timedelta(days=14) and Path(a.output).exists():
        print('Collection window closed; retaining final published packet');return
    records,errors=bundles(a.sporting_root)
    r=build(protocol,load_observations(a.ledger_root),records,datetime.now(timezone.utc).isoformat(),errors)
    path=Path(a.output);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(r,indent=2,allow_nan=False))
    print(json.dumps({'games':len(r['games']),'source_capture':r['last_source_capture_utc'],'sporting_errors':len(errors)}))

if __name__=='__main__':main()
