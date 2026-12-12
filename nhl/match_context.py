"""Public display context and frozen player identity observations; no fitted model effects."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import hashlib
from html import unescape
import json
from pathlib import Path
import re
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
from nhl.nhlcom_projected_lineup_capture import Text, URL


def fetch(url):
    with urlopen(Request(url, headers={'User-Agent': 'PULSO-match-context/1.0'}), timeout=20) as response:
        raw = response.read(4_000_001)
    if len(raw) > 4_000_000: raise ValueError('Oversized source')
    return raw


def label(value):
    return value.get('default', '') if isinstance(value, dict) else value if isinstance(value, str) else ''


def article_matches_fixture(published, start, max_age_hours=24):
    """Accept the current editorial slate by time, including Chile midnight rollovers."""
    age = start - published
    return timedelta(0) <= age <= timedelta(hours=max_age_hours)


def editorial(raw, now):
    """Parse NHL.com lineup units while retaining their matchup and day headings."""
    html = raw.decode('utf-8')
    dates = []
    for script in re.findall(r'<script[^>]*type="application/ld[^>]*>(.*?)</script>', html, re.S):
        try: obj = json.loads(unescape(script))
        except ValueError: continue
        if isinstance(obj, dict) and obj.get('@type') == 'NewsArticle':
            dates.append(datetime.fromisoformat(obj['dateModified'].replace('Z', '+00:00')))
    if len(dates) != 1 or dates[0] > now:
        raise ValueError('Unverified article timestamp')
    parser = Text(); parser.feed(html)
    lines = [re.sub(r'\s+', ' ', x).strip() for x in ''.join(parser.parts).splitlines()]
    eastern_day = dates[0].astimezone(ZoneInfo('America/New_York')).date()
    weekdays = {name: index for index, name in enumerate(
        ('MONDAY', 'TUESDAY', 'WEDNESDAY', 'THURSDAY', 'FRIDAY', 'SATURDAY', 'SUNDAY'))}
    slate_day = eastern_day
    matchup = None
    blocks, block = {}, None
    for raw_line in lines:
        line = raw_line.lstrip('# ').strip()
        day_heading = re.fullmatch(r'(MONDAY|TUESDAY|WEDNESDAY|THURSDAY|FRIDAY|SATURDAY|SUNDAY)', line, re.I)
        if day_heading:
            target = weekdays[day_heading[1].upper()]
            slate_day = eastern_day + timedelta(days=(target - eastern_day.weekday()) % 7)
            matchup = None
            continue
        game_heading = re.fullmatch(r'(.+?)\s+\([^)]*\)\s+at\s+(.+?)\s+\([^)]*\)', line, re.I)
        if game_heading:
            matchup = dict(away=game_heading[1].strip(), home=game_heading[2].strip(),
                           slate_date=slate_day.isoformat())
            block = None
            continue
        heading = re.fullmatch(r'(.+?) projected lineup', line, re.I)
        if heading:
            name = heading[1].casefold()
            if name in blocks: raise ValueError('Ambiguous editorial heading')
            block = dict(units=[], forwards=[], defense=[], goalies=[], injuries=None,
                         scratches=None, matchup=matchup)
            blocks[name] = block
            continue
        if block is None or not line:
            continue
        if line == 'Status report':
            block = None
            continue
        if line.startswith(('Scratched:', 'Injured:')):
            key = 'scratches' if line.startswith('Scratched:') else 'injuries'
            value = line.split(':', 1)[1].strip()
            block[key] = [] if value.casefold() == 'none' else [s.strip() for s in value.split(',') if s.strip()]
            continue
        if block['scratches'] is not None or block['injuries'] is not None:
            continue
        names = [part.strip() for part in re.split(r'\s+(?:--|–|—|−)\s+', line) if part.strip()]
        if 1 <= len(names) <= 3 and all(re.fullmatch(r"[\w .’'\-]+", name) for name in names):
            block['units'].append(names)
            # Preserve the historical shape consumed by context-only readers.
            # The model resolver below classifies ambiguous two-player units
            # against official roster positions instead of relying on this hint.
            if len(names) == 3 and len(block['forwards']) < 4:
                block['forwards'].append(names)
            elif len(names) == 2 and len(block['forwards']) < 4:
                block['forwards'].append(names)
            elif len(names) == 2 and len(block['defense']) < 3:
                block['defense'].append(names)
            elif len(names) == 1 and len(block['forwards']) == 4 and len(block['defense']) == 3 and len(block['goalies']) < 2:
                block['goalies'].append(names[0])
    return dates[0], blocks


def build(schedule, raw_article, get=fetch, now=None):
    live_capture = now is None
    now = now or datetime.now(timezone.utc)
    errors, blocks, published = [], {}, None
    try: published, blocks = editorial(raw_article, now)
    except (ValueError, KeyError, UnicodeError): errors.append('Lineups unavailable or unverified article date')
    def game_context(g):
        row = dict(game_id=g['id'], home=g['home'], away=g['away'], start_utc=g['start_utc'], venue=g.get('venue'), city=None, teams={}, referees=[], linesmen=[], sources=[], errors=[])
        start = datetime.fromisoformat(g['start_utc'].replace('Z', '+00:00'))
        # Current observations cannot supply a historical pregame context.
        if start <= now:
            row['errors'].append('Pregame context not captured before start'); return row
        for endpoint in ('landing', 'right-rail'):
            url = 'https://api-web.nhle.com/v1/gamecenter/' + g['id'] + '/' + endpoint
            try:
                raw = get(url); obj = json.loads(raw)
                if endpoint == 'landing':
                    if str(obj['id']) != g['id'] or obj['homeTeam']['abbrev'] != g['home'] or obj['awayTeam']['abbrev'] != g['away'] or obj['startTimeUTC'] != g['start_utc']: raise ValueError('Fixture mismatch')
                    row['venue'], row['city'] = label(obj.get('venue')), label(obj.get('venueLocation'))
                else:
                    # Endpoint is game-ID scoped; retain role labels and never infer missing names.
                    info = obj.get('gameInfo', {})
                    for key in ('referees', 'linesmen'):
                        row[key] = [label(p.get('name')) for p in info.get(key, []) if isinstance(p, dict) and label(p.get('name'))]
                row['sources'].append(dict(url=url, sha256=hashlib.sha256(raw).hexdigest()))
            except Exception:
                row['errors'].append(endpoint + ' unavailable or invalid')
        # Exact source common-name match, both fixture teams, and Chile game-date gate.
        day = start.astimezone(ZoneInfo('America/Santiago')).date()
        names = {code: g.get(side + '_name', '').casefold() for side, code in [('home', g['home']), ('away', g['away'])]}
        eligible = published and article_matches_fixture(published, start) and all(n and n in blocks for n in names.values())
        if eligible:
            for code, name in names.items():
                b = blocks[name]
                if len(b['forwards']) != 4 or len(b['defense']) != 3: continue
                row['teams'][code] = dict(**b, status='projected', starting_goalie=None, starting_goalie_status='unconfirmed')
            row['sources'].append(dict(url=URL, sha256=hashlib.sha256(raw_article).hexdigest(), published_at=published.isoformat()))
        return row
    with ThreadPoolExecutor(max_workers=4) as pool: games = list(pool.map(game_context, schedule['games']))
    return dict(kind='nhl_match_context_v1', as_of_utc=(datetime.now(timezone.utc) if live_capture else now).isoformat(), model_features_used=False, games=games, errors=errors)




def _rotowire_index(report, evidence, issued, parse_utc):
    if evidence is None:
        return {}
    if evidence.get('kind') != 'nhl_rotowire_reconciled_pregame_v475':
        raise ValueError('Invalid RotoWire evidence kind')
    captured = parse_utc(evidence.get('captured_at_utc'))
    if captured > issued:
        raise ValueError('Future RotoWire capture')
    fixtures = {str(g['game_id']): g for g in report.get('games', [])}
    rows = {}
    for row in evidence.get('games', []):
        gid = str(row.get('game_id') or '')
        if not gid or gid in rows:
            raise ValueError('Invalid or duplicate RotoWire fixture')
        fixture = fixtures.get(gid)
        if fixture is None:
            raise ValueError('RotoWire fixture absent from source report')
        if (row.get('home'), row.get('away'), row.get('start_utc')) != (
                fixture.get('home'), fixture.get('away'), fixture.get('start_utc')):
            raise ValueError('RotoWire fixture identity mismatch')
        source = row.get('source') or {}
        if row.get('status') == 'observed':
            if source.get('provider') != 'RotoWire' or source.get('url') != 'https://www.rotowire.com/hockey/nhl-lineups.php':
                raise ValueError('Unexpected RotoWire source URL')
            if not re.fullmatch(r'[a-f0-9]{64}', str(source.get('page_sha256') or '')):
                raise ValueError('Missing RotoWire page digest')
            if not re.fullmatch(r'[a-f0-9]{64}', str(source.get('card_sha256') or '')):
                raise ValueError('Missing RotoWire fixture-card digest')
            source_at = parse_utc(source.get('captured_at_utc'))
            if source_at > issued or source_at >= parse_utc(fixture['start_utc']):
                raise ValueError('RotoWire capture outside pregame window')
        rows[gid] = row
    return rows


def _rotowire_block(side, roster):
    if not isinstance(side, dict) or side.get('status') != 'observed':
        return None
    players = side.get('players')
    if not isinstance(players, list):
        return None
    excluded = {'OUT', 'IR', 'IR-LT', 'IR-NR'}
    forwards, defense = {}, {}
    statuses = []
    for item in players:
        if not isinstance(item, dict):
            continue
        name = item.get('resolved_name') or item.get('name')
        if name:
            statuses.append(dict(name=name, player_id=item.get('player_id'),
                status=item.get('reported_status'), position_group=item.get('position_group'),
                provider_order=item.get('provider_order')))
        if str(item.get('reported_status') or '').upper() in excluded:
            continue
        role = item.get('position_group')
        if role == 'forward':
            number = item.get('projected_line_number')
            if type(number) is int and number > 0:
                forwards.setdefault(number, []).append(name)
        elif role == 'defense':
            number = item.get('projected_pair_number')
            if type(number) is int and number > 0:
                defense.setdefault(number, []).append(name)
    injuries = side.get('injuries') or {}
    injury_rows = injuries.get('players') if injuries.get('status') == 'captured' else None
    injury_names = [
        p.get('resolved_name') or p.get('name')
        for p in injury_rows or []
        if isinstance(p, dict) and (p.get('resolved_name') or p.get('name'))
    ]
    goalie = side.get('goalie') if isinstance(side.get('goalie'), dict) else None
    goalie_name = (goalie.get('resolved_name') or goalie.get('name')) if goalie else None
    power_play = {}
    for key in ('power_play_1', 'power_play_2'):
        section = side.get(key) or {}
        power_play[key] = [
            p.get('resolved_name') or p.get('name')
            for p in section.get('players', [])
            if isinstance(p, dict) and (p.get('resolved_name') or p.get('name'))
        ] if section.get('status') == 'captured' else None
    return dict(
        forwards=[forwards[n] for n in sorted(forwards)],
        defense=[defense[n] for n in sorted(defense)],
        goalies=[goalie_name] if goalie_name else None,
        injuries=injury_names,
        scratches=None,
        power_play=power_play,
        player_status_observations=statuses,
        goalie_observation=goalie,
        identity_coverage=side.get('identity_coverage'),
        capture_status=side.get('capture_status'),
    )

def player_evidence(report, rosters, crosswalk, goalie_history, raw_article, as_of, rotowire_evidence=None, goalie_candidates=None):
    """Resolve projected deployment to IDs; missing data stays null, never neutral."""
    from nhl.pulso_pregame_v7 import parse_utc
    from nhl.nhlcom_lineup_identity import normalized
    from nhl.pulso_goalie_multisource_257 import TEAM_NAMES
    issued = parse_utc(as_of)
    if report.get('data_kind') != 'source_readiness_only' or parse_utc(report['generated_at_utc']) > issued:
        raise ValueError('Invalid source report or future capture')
    if parse_utc(crosswalk['retrieved_at']) > issued: raise ValueError('Future goalie crosswalk')
    roster_by_team = {}
    for row in rosters:
        if row['team'] in roster_by_team: raise ValueError('Duplicate roster')
        if parse_utc(row['as_of']) > issued: raise ValueError('Future roster')
        if not row.get('source_url', '').startswith('https://api-web.nhle.com/v1/roster/') or not re.fullmatch(r'[a-f0-9]{64}', row.get('source_sha256', '')):
            raise ValueError('Missing official roster provenance')
        roster_by_team[row['team']] = row
    try: published, blocks = editorial(raw_article, issued)
    except (ValueError, KeyError, UnicodeError): published, blocks = None, {}
    # Source reports use common-name headings; only unique suffix matches of the
    # explicit NHL team registry are admitted (no fuzzy player/team guessing).
    def team_block(team):
        matches = [b for name, b in blocks.items() if normalized(TEAM_NAMES[team]).endswith(' '+normalized(name))]
        return matches[0] if len(matches) == 1 else None
    history_games = {str(g['game_id']): g for g in goalie_history.get('games', [])}
    if len(history_games) != len(goalie_history.get('games', [])): raise ValueError('Duplicate goalie history fixture')
    rotowire_games = _rotowire_index(report, rotowire_evidence, issued, parse_utc)
    goalie_candidate_games = {str(g['game_id']): g for g in (goalie_candidates or {}).get('games', [])}
    if goalie_candidates and (goalie_candidates.get('kind') != 'nhl_all_goalie_candidates_history_260' or parse_utc(goalie_candidates.get('as_of_utc')) > issued):
        raise ValueError('Invalid or future goalie-candidate history')
    if len(goalie_candidate_games) != len((goalie_candidates or {}).get('games', [])): raise ValueError('Duplicate goalie-candidate fixture')
    output, skipped, seen = [], [], set()
    for fixture in report['games']:
        gid = str(fixture['game_id'])
        if gid in seen: raise ValueError('Duplicate fixture')
        seen.add(gid)
        start = parse_utc(fixture['start_utc'])
        if issued >= start:
            skipped.append(gid); continue
        codes = (fixture['home'], fixture['away'])
        day = start.astimezone(ZoneInfo('America/Santiago')).date()
        editorial_blocks = {team: team_block(team) for team in codes}
        matchup = editorial_blocks[codes[0]].get('matchup') if editorial_blocks[codes[0]] else None
        eastern_start = start.astimezone(ZoneInfo('America/New_York'))
        exact_matchup = bool(matchup
            and editorial_blocks[codes[1]] and editorial_blocks[codes[1]].get('matchup') == matchup
            and matchup.get('slate_date') == eastern_start.date().isoformat()
            and re.sub(r'[^a-z0-9]', '', TEAM_NAMES[codes[1]].casefold()).endswith(
                re.sub(r'[^a-z0-9]', '', matchup.get('away', '').casefold()))
            and re.sub(r'[^a-z0-9]', '', TEAM_NAMES[codes[0]].casefold()).endswith(
                re.sub(r'[^a-z0-9]', '', matchup.get('home', '').casefold())))
        # Legacy two-team fixtures used by context-only/backfill consumers have
        # no matchup heading. Admit only a page containing exactly those two
        # unique team blocks; real multi-game slates still require exact headers.
        legacy_pair = bool(not any(b and b.get('matchup') for b in blocks.values())
            and len(blocks) == 2 and all(editorial_blocks.values()))
        mapped = bool(published and article_matches_fixture(published, start)
            and all(editorial_blocks.values()) and (exact_matchup or legacy_pair))
        rw_game = rotowire_games.get(gid)
        rw_source = (rw_game or {}).get('source') or {}
        sides = {}
        team_sources = {}
        for team in codes:
            roster = roster_by_team.get(team)
            players = roster.get('players', []) if roster else []
            rw_side = ((rw_game or {}).get('teams') or {}).get(team)
            rw_block = _rotowire_block(rw_side, roster) if roster else None
            identities = {}
            for p in players:
                identities.setdefault(normalized(p['full_name']), []).append(p)
            def resolve_name(name, role=None):
                name_only = re.sub(r'\s*\([^)]*\)', '', name).strip()
                requested = normalized(name_only)
                eligible = [p for p in players if role is None or p['position_group'] == role]
                exact = [p for p in identities.get(requested, []) if p in eligible]
                match, method = (exact[0], 'exact') if len(exact) == 1 else (None, None)
                if not exact and not match:
                    parts = requested.split()
                    aliases = {'mikey': {'michael'}, 'philip': {'filip'}, 'filip': {'philip'}}
                    nick = []
                    if len(parts) >= 2:
                        for p in eligible:
                            candidate = normalized(p['full_name']).split()
                            if len(candidate) == len(parts) and candidate[-1] == parts[-1] and candidate[0] in aliases.get(parts[0], set()) and candidate[1:-1] == parts[1:-1]:
                                nick.append(p)
                    if len(nick) == 1:
                        match, method = nick[0], 'recognized_first_name_variant'
                def one_edit(a, b):
                    if abs(len(a) - len(b)) > 1: return False
                    i = j = edits = 0
                    while i < len(a) and j < len(b):
                        if a[i] == b[j]: i += 1; j += 1; continue
                        edits += 1
                        if edits > 1: return False
                        if len(a) == len(b): i += 1; j += 1
                        elif len(a) > len(b): i += 1
                        else: j += 1
                    edits += (len(a) - i) + (len(b) - j)
                    return edits <= 1
                if not match and not exact and role is not None:
                    near = [p for p in eligible if one_edit(requested, normalized(p['full_name']))]
                    if len(near) == 1:
                        match, method = near[0], 'unique_single_character_correction'
                return dict(name=name, player_id=match['player_id'] if match else None,
                    identity_resolved=match is not None, identity_match_method=method)
            editorial_raw = editorial_blocks.get(team) if mapped else None
            editorial_block = None
            if editorial_raw:
                editorial_block = dict(forwards=[], defense=[], goalies=[],
                    injuries=editorial_raw.get('injuries'), scratches=editorial_raw.get('scratches'),
                    units=editorial_raw.get('units', []))
                for unit in editorial_block['units']:
                    preferred = 'forward' if len(unit) >= 2 else 'goalie'
                    candidate = [resolve_name(name, preferred) for name in unit]
                    if len(unit) == 2 and not all(item['identity_resolved'] for item in candidate):
                        candidate = [resolve_name(name, 'defense') for name in unit]
                    if not all(item['identity_resolved'] for item in candidate):
                        continue
                    groups_for_unit = {next(p['position_group'] for p in players
                        if str(p['player_id']) == str(item['player_id'])) for item in candidate}
                    if groups_for_unit == {'forward'}:
                        editorial_block['forwards'].append(unit)
                    elif groups_for_unit == {'defense'}:
                        editorial_block['defense'].append(unit)
                    elif groups_for_unit == {'goalie'} and len(unit) == 1:
                        editorial_block['goalies'].append(unit[0])
                editorial_block['forwards'].sort(key=lambda line: editorial_raw['units'].index(line))
                editorial_block['defense'].sort(key=lambda line: editorial_raw['units'].index(line))
            def candidate_quality(candidate):
                if not candidate:
                    return (0, False)
                resolved_ids = []
                captured = 0
                for field, role in [('forwards', 'forward'), ('defense', 'defense')]:
                    for unit in candidate.get(field) or []:
                        for name in unit:
                            player = resolve_name(name, role)
                            if player['identity_resolved']:
                                resolved_ids.append(player['player_id'])
                                captured += 1
                complete = (captured == 18 and len(set(resolved_ids)) == 18
                    and len(candidate.get('forwards') or []) == 4
                    and len(candidate.get('defense') or []) == 3)
                return (captured, complete)
            rw_quality = candidate_quality(rw_block)
            editorial_quality = candidate_quality(editorial_block)
            use_rotowire = bool(rw_block and (rw_quality[1] or rw_quality[0] > editorial_quality[0]))
            block = rw_block if use_rotowire else editorial_block or rw_block
            groups = {}
            for field, role in [('forwards', 'forward'), ('defense', 'defense'), ('goalies', 'goalie')]:
                raw = block.get(field) if block else None
                if field == 'goalies': groups[field] = [resolve_name(n, role) for n in raw] if raw is not None else None
                else: groups[field] = [[resolve_name(n, role) for n in line] for line in raw] if raw is not None else None
            for field in ('injuries', 'scratches'):
                raw = block.get(field) if block else None
                if raw is None and rw_block:
                    raw = rw_block.get(field)
                if raw is None and editorial_block:
                    raw = editorial_block.get(field)
                groups[field] = [resolve_name(n) for n in raw] if raw is not None else None
            if rw_block:
                for field in ('power_play_1', 'power_play_2'):
                    raw = (rw_block.get('power_play') or {}).get(field)
                    groups[field] = [resolve_name(n) for n in raw] if raw is not None else None
            else:
                groups['power_play_1'] = groups['power_play_2'] = None
            skaters = [p for key in ('forwards','defense') for line in groups[key] or [] for p in line]
            ids = [p['player_id'] for p in skaters if p['identity_resolved']]
            duplicates = len(ids) != len(set(ids))
            complete = bool(block and len(groups['forwards'])==4 and len(groups['defense'])==3 and len(skaters)==18 and len(ids)==18 and not duplicates)
            absent_ids = {p['player_id'] for field in ('injuries','scratches') for p in groups[field] or [] if p['identity_resolved']}
            conflict = bool(set(ids) & absent_ids)
            complete = complete and not conflict
            unresolved_skaters = [p['name'] for p in skaters if not p['identity_resolved']]
            line_shape_complete = bool(block and len(groups['forwards']) == 4 and len(groups['defense']) == 3 and len(skaters) == 18)
            if not block: lineup_capture_status = 'source_unavailable'
            elif not line_shape_complete: lineup_capture_status = 'projected_lines_incomplete'
            elif complete: lineup_capture_status = 'projected_identity_complete'
            else: lineup_capture_status = 'projected_identity_partial'
            source = None
            if use_rotowire:
                source = dict(provider='RotoWire', url=rw_source.get('url'), sha256=rw_source.get('card_sha256'),
                    page_sha256=rw_source.get('page_sha256'), captured_at_utc=rw_source.get('captured_at_utc'),
                    lineup_status='provider_observed')
            elif editorial_block and mapped:
                source = dict(provider='NHL.com', url=URL, sha256=hashlib.sha256(raw_article).hexdigest(),
                    captured_at_utc=as_of, published_at_utc=published.isoformat(),
                    matchup=matchup, lineup_status='editorial_projection_not_confirmed')
            if source: team_sources[team] = source
            candidates = [g for g in crosswalk.get('observations', []) if str(g.get('nhl_game_id'))==gid and g.get('team')==team and g.get('usable_pregame_identity') is True and not g.get('validation_errors') and g.get('matchup_verified') is True]
            usable = []
            for g in candidates:
                if g.get('event_start') is None or parse_utc(g['event_start']) != start: continue
                captured = parse_utc(g.get('source_captured_at'))
                if captured > issued or captured >= start: continue
                if roster and captured < parse_utc(roster['as_of']): continue
                found = [p for p in players if p['player_id']==g.get('nhl_player_id') and p['position_group']=='goalie']
                if len(found)==1: usable.append(g)
            rw_goalie = (rw_side or {}).get('goalie') if isinstance(rw_side, dict) else None
            rw_goalie_present = bool(use_rotowire and isinstance(rw_goalie, dict) and (rw_goalie.get('resolved_name') or rw_goalie.get('name')))
            rw_goalie_match = []
            if rw_goalie_present and type(rw_goalie.get('player_id')) is int:
                rw_goalie_match = [p for p in players if p.get('player_id') == rw_goalie['player_id'] and p.get('position_group') == 'goalie']
            if rw_goalie_present:
                goalie = dict(nhl_player_id=rw_goalie['player_id'], goalie_status=rw_goalie.get('reported_status'),
                    source_url=rw_source.get('url'), source_captured_at=rw_source.get('captured_at_utc'),
                    provider='RotoWire', independently_confirmed=False) if len(rw_goalie_match) == 1 else None
            else:
                goalie = usable[0] if len(usable)==1 else None
            history = history_games.get(gid, {})
            if history and (history.get('home'), history.get('away')) != codes: raise ValueError('Goalie history fixture mismatch')
            h = history.get('teams', {}).get(team, {})
            statistics = None
            candidate_game = goalie_candidate_games.get(gid, {})
            candidate_side = (candidate_game.get('teams') or {}).get(team, {})
            candidate_rows = [x for x in candidate_side if str(x.get('player_id')) == str(goalie.get('nhl_player_id'))] if goalie and isinstance(candidate_side, list) else []
            candidate_row = candidate_rows[0] if len(candidate_rows) == 1 else None
            candidate_source = (candidate_row or {}).get('source') or {}
            candidate_metrics = (candidate_row or {}).get('metrics') or {}
            if (goalie and candidate_row and candidate_row.get('status') == 'observed'
                    and candidate_source.get('url','').startswith('https://api-web.nhle.com/v1/player/'+str(goalie['nhl_player_id'])+'/game-log/')
                    and re.fullmatch(r'[a-f0-9]{64}', candidate_source.get('sha256',''))):
                retrieved = parse_utc(candidate_source.get('retrieved_at'))
                if retrieved <= issued and retrieved < start and candidate_metrics.get('cutoff_exclusive') == parse_utc(report['generated_at_utc']).date().isoformat():
                    statistics = dict(season_to_date=candidate_metrics.get('season_to_date'),
                        last_5_games=candidate_metrics.get('last_5_games'), source=candidate_source,
                        cutoff_exclusive=candidate_metrics.get('cutoff_exclusive'))
            if statistics is None and goalie and h.get('nhl_player_id')==goalie['nhl_player_id'] and h.get('status')=='observed':
                source, m = h.get('source', {}), h.get('metrics', {})
                retrieved = parse_utc(source.get('retrieved_at'))
                if retrieved <= issued and retrieved < start and m.get('cutoff_exclusive', '') == parse_utc(report['generated_at_utc']).date().isoformat():
                    # The existing #251 collector validates the official log and
                    # excludes same-day results; retain both rates and sample sizes.
                    expected_url = 'https://api-web.nhle.com/v1/player/'+str(goalie['nhl_player_id'])+'/game-log/'
                    def valid_metric(v):
                        import math
                        return (all(type(v.get(k)) is int for k in ('games','shots_against','saves')) and v['games']>0 and v['shots_against']>0 and 0<=v['saves']<=v['shots_against'] and type(v.get('save_pct')) in (int,float) and math.isfinite(v['save_pct']) and abs(v['save_pct']-v['saves']/v['shots_against'])<0.00001)
                    if not source.get('url','').startswith(expected_url) or not re.fullmatch(r'[a-f0-9]{64}',source.get('sha256','')) or not all(valid_metric(m.get(key,{})) for key in ('season_to_date','last_5_games')):
                        raise ValueError('Malformed prior goalie statistics')
                    statistics = dict(season_to_date=m['season_to_date'], last_5_games=m['last_5_games'], source=source, cutoff_exclusive=m['cutoff_exclusive'])
            blockers = []
            if not complete: blockers.append('projected_lines_incomplete_or_unresolved')
            if groups['injuries'] is None or any(not p['identity_resolved'] for p in groups['injuries']): blockers.append('injuries_missing_or_unresolved')
            if not goalie: blockers.append('no_unique_fixture_goalie_identity')
            if statistics is None: blockers.append('goalie_prior_statistics_missing')
            blockers += ['projected_not_confirmed_availability', 'incremental_effect_not_fitted_or_validated']
            sides[team] = dict(projected=groups, projected_skaters_identity_complete=complete,
                lineup_capture_status=lineup_capture_status, lineup_source=source,
                provider_status_observations=rw_block.get('player_status_observations', []) if rw_block else [],
                goalie_provider_observation=dict(name=rw_goalie.get('resolved_name') or rw_goalie.get('name'),
                    status=rw_goalie.get('reported_status'), source='RotoWire', independently_confirmed=False) if rw_goalie_present else None,
                projected_skaters_identity_coverage=dict(captured=len(skaters), resolved=len(ids), unresolved_names=unresolved_skaters),
                duplicate_player_ids=duplicates, availability_conflict=conflict,
                roster_source={k:roster[k] for k in ('source_url','source_sha256','as_of')} if roster else None,
                goalie_player_id=goalie['nhl_player_id'] if goalie else None,
                goalie_provider_status=goalie.get('goalie_status') if goalie else None,
                goalie_source=goalie.get('source_url') if goalie else None, goalie_source_captured_at=goalie.get('source_captured_at') if goalie else None,
                independent_starter_confirmation=False, goalie_prior_statistics=statistics,
                blockers=blockers, model_eligible=False)
        shared_source = None
        if len(team_sources) == 2 and all(team_sources[t]['provider'] == team_sources[codes[0]]['provider'] for t in codes):
            shared_source = team_sources[codes[0]]
        output.append(dict(game_id=gid, home=codes[0], away=codes[1], start_utc=fixture['start_utc'], feature_as_of_utc=as_of,
            editorial_source=shared_source or (dict(provider='NHL.com', url=URL, published_at_utc=published.isoformat(), sha256=hashlib.sha256(raw_article).hexdigest(), captured_at_utc=as_of) if mapped else None),
            teams=sides, applied_probability_delta=None, training_ready=False))
    return dict(kind='nhl_pregame_player_evidence_v1', as_of_utc=as_of, games=output, skipped_started_games=skipped,
        probabilities_modified=False, automatic_promotion=False,
        status='prospective_observations_not_fitted',
        note='Projected lines and provider goalie assertions are not independently confirmed availability. Never impute missing ratings or train on the display snapshot.')


def freeze_player_evidence(directory, run_id, destination):
    """Keep original source files and resolved IDs together, append-only per run."""
    import gzip
    if not str(run_id).isdigit(): raise ValueError('Numeric run ID required')
    root = Path(directory)
    names = ['report.json','official_roster_candidates.json','goalie_identity_crosswalk.json','goalie_history_251.json','editorial_lineup_raw.html','goalie_observations.json','espn_raw.json']
    blobs = {name: (root/name).read_bytes() for name in names}
    for optional in ('rotowire_evidence_475.json', 'rotowire_pregame_raw.html', 'all_goalie_candidates_260.json'):
        if (root/optional).exists():
            blobs[optional] = (root/optional).read_bytes()
    read = lambda name: json.loads(blobs[name])
    at = datetime.now(timezone.utc).isoformat()
    result = player_evidence(read('report.json'), read('official_roster_candidates.json')['rosters'], read('goalie_identity_crosswalk.json'), read('goalie_history_251.json'), blobs['editorial_lineup_raw.html'], at,
        read('rotowire_evidence_475.json') if 'rotowire_evidence_475.json' in blobs else None,
        read('all_goalie_candidates_260.json') if 'all_goalie_candidates_260.json' in blobs else None)
    result['run_id'] = str(run_id)
    result['source_files_sha256'] = {name:hashlib.sha256(raw).hexdigest() for name,raw in blobs.items()}
    result['content_sha256'] = hashlib.sha256(json.dumps(result,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    output = Path(destination); output.parent.mkdir(parents=True,exist_ok=True)
    # Exclusive creation prevents accidental replacement of an existing run.
    if output.exists() or output.with_suffix('.sources.json.gz').exists(): raise FileExistsError('Run evidence already exists')
    with output.open('x') as handle: json.dump(result,handle,ensure_ascii=False,indent=2)
    bundle = output.with_suffix('.sources.json.gz')
    with bundle.open('xb') as handle:
        handle.write(gzip.compress(json.dumps({name:raw.decode('utf-8') for name,raw in blobs.items()},ensure_ascii=False).encode(),mtime=0))
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--schedule', default='frontend/data/nhl-schedule.json')
    parser.add_argument('--output', default='frontend/data/nhl-match-context.json')
    parser.add_argument('--pregame-evidence-dir')
    parser.add_argument('--run-id')
    args = parser.parse_args()
    if args.pregame_evidence_dir:
        result = freeze_player_evidence(args.pregame_evidence_dir, args.run_id, args.output)
        print(json.dumps(dict(games=len(result['games']), status=result['status'])))
        raise SystemExit(0)
    try: article = fetch(URL)
    except Exception: article = b''
    result = build(json.loads(Path(args.schedule).read_text()), article)
    path = Path(args.output); path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps(dict(games=len(result['games']), teams_with_projected_lines=sum(len(g['teams']) for g in result['games']))))
