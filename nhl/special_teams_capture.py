"""Dated official PP/PK counts with a verified completed source day; no fitted ML effect."""
import argparse
from datetime import datetime,timedelta,timezone
import gzip
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.parse import quote, urlencode
from nhl.season_stats import season_filter
from urllib.request import Request,urlopen
from nhl.pulso_goalie_multisource_257 import TEAM_NAMES,norm
from nhl.pulso_pregame_v7 import parse_utc
from nhl.pulso_goalie_history_251 import season_for

API='https://api.nhle.com/stats/rest/en/team/'


def fetch(url):
    with urlopen(Request(url,headers={'User-Agent':'PULSO-special-teams/1.0'}),timeout=25) as response:raw=response.read(4_000_001)
    if len(raw)>4_000_000:raise ValueError('Oversized NHL response')
    return raw,datetime.now(timezone.utc).isoformat()


def urls(day,season):
    if season_for(day) != season:
        raise ValueError("Wrong statistics season for cutoff day")
    query=urlencode(dict(isAggregate='false',isGame='false',start=0,limit=100,
                         sort='[{"property":"teamId","direction":"ASC"}]',
                         cayenneExp=season_filter(season)),quote_via=quote)
    return {key:API+part+'?'+query for key,part in [('pp','powerplay'),('pk','penaltykill')]}


def parse_counts(pp,pk,season):
    index={norm(name):team for team,name in TEAM_NAMES.items()};result={};unmatched=[]
    for key,data in [('pp',pp),('pk',pk)]:
        rows=data.get('data')
        if not isinstance(rows,list) or data.get('total')!=len(rows) or len(rows)>100:raise ValueError('Incomplete official special-teams response')
        seen=set()
        for r in rows:
            if str(r.get('seasonId'))!=season:raise ValueError('Wrong statistics season')
            team=index.get(norm(r.get('teamFullName','')))
            if team is None:unmatched.append(r.get('teamFullName'));continue
            if team in seen:raise ValueError('Duplicate team statistics')
            seen.add(team)
            goals,trials=(r.get('powerPlayGoalsFor'),r.get('ppOpportunities')) if key=='pp' else (r.get('ppGoalsAgainst'),r.get('timesShorthanded'))
            n=r.get('gamesPlayed')
            if any(type(v) is not int for v in (goals,trials,n)) or not 0<=goals<=trials or n<0:raise ValueError('Invalid observed counts')
            record=result.setdefault(team,{})
            if record.get('games_played',n)!=n:raise ValueError('PP and PK game counts disagree')
            record['games_played']=n
            if key=='pp':record.update(powerplay_goals=goals,powerplay_opportunities=trials)
            else:record.update(opponent_powerplay_goals=goals,times_shorthanded=trials)
    return result,unmatched


def collect(report,get=fetch):
    if report.get('data_kind')!='source_readiness_only' or report.get('official_predictions')!=0:raise ValueError('NHL source report required')
    capture=parse_utc(report['generated_at_utc'])
    # NHL game dates follow the U.S. Eastern calendar. Using UTC midnight
    # can accidentally query a slate that is still in progress after local
    # midnight; freeze cumulative stats at the previous Eastern date.
    eastern_today=capture.astimezone(ZoneInfo('America/New_York')).date()
    day=(eastern_today-timedelta(days=1)).isoformat()
    season=season_for(day)
    score_url='https://api-web.nhle.com/v1/score/'+day
    raw,at=get(score_url);score=json.loads(raw)
    if score.get('currentDate')!=day or not isinstance(score.get('games'),list):raise ValueError('Invalid official cutoff-day scoreboard')
    if any(g.get('gameState') not in ('OFF','FINAL') and g.get('gameScheduleState') not in ('PPD','CNCL') for g in score['games']):raise ValueError('Cutoff day still has unfinished games')
    archive={'score':raw.decode()};sources=[dict(url=score_url,sha256=hashlib.sha256(raw).hexdigest(),retrieved_at=at)];payloads={}
    for key,url in urls(day,season).items():
        raw,at=get(url);payloads[key]=json.loads(raw);archive[key]=raw.decode();sources.append(dict(url=url,sha256=hashlib.sha256(raw).hexdigest(),retrieved_at=at))
    # Season reports have no date dimension. Verify the league-wide window
    # after both reads, including games absent from a filtered fixture report.
    today = eastern_today.isoformat()
    check_url = 'https://api-web.nhle.com/v1/score/' + today
    raw, at = get(check_url)
    board = json.loads(raw)
    asof = parse_utc(at)
    if (asof.astimezone(ZoneInfo('America/New_York')).date() != eastern_today
            or asof < max(parse_utc(s['retrieved_at']) for s in sources)
            or board.get('currentDate') != today or not isinstance(board.get('games'), list)):
        raise ValueError('Invalid season snapshot verification window')
    # Season totals are team-specific. An earlier game contaminates its
    # participants only, provided the board identifies every affected team.
    excluded = set()
    pending = set()
    for game in board['games']:
        if game.get('gameScheduleState') in ('PPD', 'CNCL'):
            continue
        codes = {(game.get(side) or {}).get('abbrev') for side in ('homeTeam', 'awayTeam')}
        identified = len(codes) == 2 and codes.issubset(TEAM_NAMES)
        if game.get('gameState') not in ('FUT', 'PRE') or parse_utc(game.get('startTimeUTC')) <= asof:
            if not identified:
                raise ValueError('Season totals may include unidentified current-day games')
            excluded.update(codes)
        elif identified:
            pending.add(frozenset(codes))
    archive['cutoff_check'] = raw.decode()
    cutoff_check = dict(url=check_url, sha256=hashlib.sha256(raw).hexdigest(), retrieved_at=at)
    if any(parse_utc(s['retrieved_at'])<capture for s in sources):raise ValueError('Source timestamp predates capture request')
    counts,unmatched=parse_counts(payloads['pp'],payloads['pk'],season)
    selected={};errors=[]
    if excluded:
        eligible = set()
        for fixture in report['games']:
            pair = frozenset((fixture['home'], fixture['away']))
            if pair in pending and pair.isdisjoint(excluded):
                eligible.update(pair)
    for team in sorted({t for g in report['games'] for t in (g['home'],g['away'])}):
        if excluded and team not in eligible:
            errors.append(dict(team=team,reason='current_day_game_or_unverified_pair'))
            continue
        value=counts.get(team,{})
        if not all(k in value for k in ('powerplay_goals','powerplay_opportunities','opponent_powerplay_goals','times_shorthanded')):
            errors.append(dict(team=team,reason='missing_complete_special_teams_counts'));continue
        selected[team]=value
    result=dict(kind='nhl_dated_special_teams_counts_v1',as_of_utc=asof.isoformat(),source_capture_as_of=report['generated_at_utc'],effective_day=day,season=season,cutoff_day_completed=True,cutoff_lag_days=(capture.date()-parse_utc(day+'T00:00:00Z').date()).days,teams=selected,cutoff_check_source=cutoff_check,sources=sources,errors=errors,unmatched_source_teams=unmatched,probabilities_modified=False)
    result["excluded_current_day_teams"] = sorted(excluded)
    return result,archive


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--report',required=True);p.add_argument('--output',required=True);a=p.parse_args()
    report=json.loads(Path(a.report).read_text())
    try:result,archive=collect(report)
    except (OSError,ValueError,KeyError,TypeError) as e:
        result=dict(kind='nhl_dated_special_teams_counts_v1',teams={},errors=[dict(reason='source_unavailable_or_invalid',detail=str(e)[:180])],probabilities_modified=False);archive={}
    path=Path(a.output);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(result,indent=2))
    path.with_suffix('.sources.json.gz').write_bytes(gzip.compress(json.dumps(archive).encode(),mtime=0))
    print(json.dumps(dict(teams=len(result['teams']),errors=result['errors'])))
