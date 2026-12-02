"""Official schedule context: rest, B2B, venue and time-zone transitions; no inferred route distance."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date,datetime,timezone
import gzip
import hashlib
import json
import re
from pathlib import Path
from nhl.pulso_goalie_multisource_257 import TEAM_NAMES
from nhl.pulso_goalie_history_251 import season_for
from nhl.pulso_pregame_v7 import parse_utc
from nhl.special_teams_capture import fetch


def _trip_context(team, previous, current_is_home):
    """Describe the team's current home stand or road trip from completed fixtures."""
    ordered=sorted(previous,key=lambda g:parse_utc(g['startTimeUTC']))
    if not ordered:
        return dict(trip_sequence_status='missing_previous_fixture',
                    previous_consecutive_road_games=None,previous_consecutive_home_games=None,
                    road_trip_game_number=None,home_stand_game_number=None,
                    returning_home_after_road_trip=None,observed_road_venues=[])
    if ordered[-1].get('gameState') not in ('OFF','FINAL'):
        return dict(trip_sequence_status='latest_previous_game_not_final',
                    previous_consecutive_road_games=None,previous_consecutive_home_games=None,
                    road_trip_game_number=None,home_stand_game_number=None,
                    returning_home_after_road_trip=None,observed_road_venues=[])

    road_count=home_count=0
    road_venues=[]
    boundary_found=False
    for game in reversed(ordered):
        if game.get('gameState') not in ('OFF','FINAL'):
            break
        is_home=game.get('homeTeam',{}).get('abbrev')==team
        if is_home:
            if road_count:
                boundary_found=True
                break
            home_count+=1
        else:
            if home_count:
                boundary_found=True
                break
            road_count+=1
            venue=game.get('venue',{}).get('default')
            if venue: road_venues.append(venue)

    status='observed_complete' if boundary_found else 'incomplete_season_history'
    exact=boundary_found
    return dict(
        trip_sequence_status=status,
        previous_consecutive_road_games=road_count if exact else None,
        previous_consecutive_home_games=home_count if exact else None,
        road_trip_game_number=(road_count+1 if exact and not current_is_home else None),
        home_stand_game_number=(home_count+1 if exact and current_is_home else None),
        returning_home_after_road_trip=bool(road_count>0) if exact and current_is_home else (False if exact else None),
        observed_road_venues=list(reversed(road_venues)),
    )


def _utc_offset_minutes(value):
    if value == "Z": return 0
    match=re.fullmatch(r"([+-])(\d{2}):(\d{2})",str(value or ""))
    if not match:return None
    sign=1 if match.group(1)=="+" else -1
    hours,minutes=int(match.group(2)),int(match.group(3))
    if hours>14 or minutes>59:return None
    return sign*(hours*60+minutes)


def _timezone_transition(previous, current, previous_completed):
    previous_tz=previous.get("venueTimezone")
    current_tz=current.get("venueTimezone")
    previous_offset=previous.get("venueUTCOffset")
    current_offset=current.get("venueUTCOffset")
    result={"previous_venue_timezone":previous_tz,"venue_timezone":current_tz,
            "previous_venue_utc_offset":previous_offset,"venue_utc_offset":current_offset,
            "timezone_shift_hours":None,"travel_direction_by_timezone":"unavailable",
            "timezone_shift_status":"unavailable_previous_or_current_timezone"}
    if not previous_completed:
        result["timezone_shift_status"]="previous_fixture_not_confirmed_final"
        return result
    old_minutes=_utc_offset_minutes(previous_offset)
    new_minutes=_utc_offset_minutes(current_offset)
    if previous_tz and current_tz and previous_tz==current_tz:
        delta=0
    elif old_minutes is not None and new_minutes is not None:
        delta=new_minutes-old_minutes
    else:
        return result
    shift=delta/60
    direction="eastward" if delta>0 else "westward" if delta<0 else "no_offset_change"
    result.update(timezone_shift_hours=shift,travel_direction_by_timezone=direction,
                  timezone_shift_status="observed")
    return result


def team_context(team,payload,fixture,source_at):
    if not isinstance(payload.get('games'),list):raise ValueError('Missing official schedule')
    games={str(g['id']):g for g in payload['games']}
    if len(games)!=len(payload['games']):raise ValueError('Duplicate schedule game')
    game=games.get(str(fixture['game_id']));start=parse_utc(fixture['start_utc']);at=parse_utc(source_at)
    if at>=start:raise ValueError('Game already started at source retrieval')
    if game is None or game['homeTeam']['abbrev']!=fixture['home'] or game['awayTeam']['abbrev']!=fixture['away'] or parse_utc(game['startTimeUTC'])!=start:raise ValueError('Official fixture identity changed')
    previous=[g for g in games.values() if team in (g.get('homeTeam',{}).get('abbrev'),g.get('awayTeam',{}).get('abbrev')) and parse_utc(g['startTimeUTC'])<start and g.get('gameScheduleState') not in ('PPD','CNCL')]
    if not previous:return dict(status='missing_previous_fixture',game_date=game.get('gameDate'),previous_game_id=None,previous_game_date=None,rest_days_before_game=None,hours_between_starts=None,back_to_back=None,venue_changed=None,travel_km=None,**_timezone_transition({},game,False),**_trip_context(team,previous,game['homeTeam']['abbrev']==team),applied_to_probability=False)
    prior=max(previous,key=lambda g:parse_utc(g['startTimeUTC']))
    prior_start=parse_utc(prior['startTimeUTC']);old=prior.get('venue',{}).get('default');current=game.get('venue',{}).get('default')
    completed=prior.get('gameState') in ('OFF','FINAL') and prior_start<at
    game_date=game.get('gameDate');previous_date=prior.get('gameDate')
    rest_days=max(0,(date.fromisoformat(game_date)-date.fromisoformat(previous_date)).days-1) if completed and game_date and previous_date else None
    trip=_trip_context(team,previous,game['homeTeam']['abbrev']==team)
    timezone_transition=_timezone_transition(prior,game,completed)
    return dict(status='observed_schedule_context' if completed else 'planned_previous_fixture_not_completed',game_date=game_date,previous_game_id=str(prior['id']),previous_game_date=previous_date,rest_days_before_game=rest_days,previous_start_utc=prior['startTimeUTC'],previous_game_state=prior.get('gameState'),hours_between_starts=(start-prior_start).total_seconds()/3600,back_to_back=(date.fromisoformat(game_date)-date.fromisoformat(previous_date)).days==1 if game_date and previous_date else None,previous_venue=old,venue=current,venue_changed=old!=current if old and current else None,travel_km=None,actual_rest_hours=None,**timezone_transition,**trip,applied_to_probability=False)


def collect(report,get=fetch):
    if report.get('data_kind')!='source_readiness_only' or report.get('official_predictions')!=0:raise ValueError('NHL source report required')
    capture=parse_utc(report['generated_at_utc']);season=season_for(capture.date().isoformat())
    teams=sorted({t for f in report['games'] for t in (f['home'],f['away'])})
    if any(t not in TEAM_NAMES for t in teams):raise ValueError('Unknown NHL team')
    def retrieve(team):
        url='https://api-web.nhle.com/v1/club-schedule-season/'+team+'/'+season
        try:
            raw,at=get(url)
            if parse_utc(at)<capture:raise ValueError('Schedule source predates requested capture')
            return team,json.loads(raw),dict(url=url,sha256=hashlib.sha256(raw).hexdigest(),retrieved_at=at),raw.decode(),None
        except (OSError,ValueError,TypeError,KeyError) as e:return team,None,None,None,str(e)[:160]
    with ThreadPoolExecutor(max_workers=4) as pool:responses=list(pool.map(retrieve,teams))
    cache={t:(p,m) for t,p,m,_,e in responses if e is None};archive={t:raw for t,_,_,raw,e in responses if e is None};errors={t:e for t,_,_,_,e in responses if e is not None}
    games=[]
    for f in report['games']:
        sides={}
        for team in (f['home'],f['away']):
            try:
                payload,metadata=cache[team]
                sides[team]=dict(team_context(team,payload,f,metadata['retrieved_at']),source=metadata)
            except (ValueError,KeyError,TypeError) as e:sides[team]=dict(status='missing_or_invalid_source',reason=errors.get(team,str(e)[:160]),applied_to_probability=False)
        games.append(dict(game_id=str(f['game_id']),home=f['home'],away=f['away'],start_utc=f['start_utc'],game_date=next((s.get('game_date') for s in sides.values() if s.get('game_date')),None),teams=sides))
    return dict(kind='nhl_official_schedule_context_v1',source_capture_as_of=report['generated_at_utc'],as_of_utc=max([parse_utc(m['retrieved_at']) for _,_,m,_,e in responses if e is None]+[capture]).isoformat(),games=games,errors=errors,probabilities_modified=False,limitations=['Hours are between scheduled starts, not verified rest since the previous final horn.','Trip sequence, venue offsets and timezone transitions are descriptive; route distance and biological jet-lag effect are not inferred.','Planned prior fixtures do not prove actual workload.']),archive


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--report',required=True);p.add_argument('--output',required=True);a=p.parse_args()
    result,archive=collect(json.loads(Path(a.report).read_text()))
    path=Path(a.output);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(result,indent=2))
    path.with_suffix('.sources.json.gz').write_bytes(gzip.compress(json.dumps(archive).encode(),mtime=0))
    print(json.dumps(dict(fixtures=len(result['games']),observed_sides=sum(t['status']=='observed_schedule_context' for g in result['games'] for t in g['teams'].values()),errors=result['errors'])))
