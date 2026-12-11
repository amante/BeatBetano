"""Deterministic input/coherence audit, never a calibration or selection approval.

Missing evidence is explicit. Supplied contradictions block publication of a
new research forecast; missing evidence permits a labelled research archive.
"""
import math
from multisport.contract import utc
from multisport.data_lineage import digest

VERSION = 'data-quality-2026-27.1-v1'


def number(value, minimum=0):
    return type(value) in (int, float) and math.isfinite(value) and value >= minimum


def _sha(value):
    return isinstance(value, str) and len(value) == 64 and all(c in '0123456789abcdef' for c in value)


def market_probabilities(distribution, markets):
    """All markets use this same score distribution; probabilities exclude pushes.

Spread convention: home_score + line > away_score. Totals use strict > / <.
A point mass on a line is reported separately, never silently renormalized.
"""
    if not isinstance(distribution, list) or not distribution:
        raise ValueError('Nonempty common score distribution required')
    seen = set()
    for row in distribution:
        if not isinstance(row, dict):
            raise ValueError('Score state must be an object')
        h, a, p = (row.get(k) for k in ('home_score', 'away_score', 'probability'))
        if not all(number(v) for v in (h, a, p)) or p > 1 or (h, a) in seen:
            raise ValueError('Invalid or duplicate score state')
        seen.add((h, a))
    if abs(sum(r['probability'] for r in distribution) - 1) > 1e-6:
        raise ValueError('Score distribution must sum to one')
    if not isinstance(markets, dict):
        raise ValueError('Market definitions must be an object')
    result = {}
    for name, spec in markets.items():
        if not isinstance(spec, dict):
            raise ValueError('Market definition must be an object')
        kind = spec['kind']
        if kind not in ('home_win', 'draw', 'away_win', 'home_or_draw', 'away_or_draw', 'over', 'under', 'home_cover'):
            raise ValueError('Unknown market definition')
        line = spec.get('line')
        if kind in ('over', 'under', 'home_cover') and not number(line, -math.inf):
            raise ValueError('Finite market line required')
        win = push = 0.
        for row in distribution:
            h, a, p = (row[k] for k in ('home_score', 'away_score', 'probability'))
            if kind in ('over', 'under', 'home_cover'):
                margin = h + a - line if kind in ('over', 'under') else h - a + line
                won = margin > 0 if kind != 'under' else margin < 0
                push += p if margin == 0 else 0
            else:
                won = {'home_win': h > a, 'draw': h == a, 'away_win': h < a,
                       'home_or_draw': h >= a, 'away_or_draw': h <= a}[kind]
            win += p if won else 0
        supplied = spec.get('probability')
        if supplied is not None and (not number(supplied) or supplied > 1 or abs(supplied - win) > 1e-6):
            raise ValueError('Market contradicts common score distribution: ' + name)
        result[name] = {'probability': win, 'push_probability': push}
    return result


def nba_integrity(teams, combined):
    if not isinstance(teams, list) or len(teams) != 2 or len({t['team'] for t in teams}) != 2:
        raise ValueError('Two distinct NBA teams required')
    for team in teams:
        players = team['players']
        if not isinstance(players, list) or any(not isinstance(p, dict) for p in players):
            raise ValueError('NBA players must be a list of objects')
        ids = [str(p['player_id']) for p in players]
        if not players or any(p.get('player_id') is None or isinstance(p.get('player_id'), bool) or not str(p.get('player_id')).strip() for p in players) or len(set(ids)) != len(ids):
            raise ValueError('Unique NBA rotation player IDs required')
        mins = [p['minutes'] for p in players]
        if any(not number(m) or m > 48 for m in mins) or abs(sum(mins) - 240) > 1e-6:
            raise ValueError('NBA regulation rotation must total 240 minutes')
        poss, ppp, points = (team[k] for k in ('possessions', 'ppp', 'points'))
        if not all(number(v) for v in (poss, ppp, points)) or poss <= 0 or ppp <= 0:
            raise ValueError('Invalid NBA possession projection')
        # Allow display rounding (points to 0.1 and PPP to 0.001).
        if abs(poss * ppp - points) > .05 + poss * .0005 + 1e-6:
            raise ValueError('NBA points must equal possessions times PPP')
    if not number(combined) or abs(sum(t['possessions'] for t in teams) - combined) > 1e-6:
        raise ValueError('NBA combined possessions must sum both teams')


def nfl_integrity(teams):
    if not isinstance(teams, list) or len(teams) != 2 or len({t['team'] for t in teams}) != 2:
        raise ValueError('Two distinct NFL teams required')
    for team in teams:
        attempts, completions = team['pass_attempts'], team['completions']
        players = team['players']
        if not isinstance(players, list) or any(not isinstance(p, dict) for p in players):
            raise ValueError('NFL players must be a list of objects')
        if not all(number(v) for v in (attempts, completions)) or completions > attempts:
            raise ValueError('NFL completions exceed attempts')
        ids = [str(p['player_id']) for p in players]
        if not players or any(p.get('player_id') is None or isinstance(p.get('player_id'), bool) or not str(p.get('player_id')).strip() for p in players) or len(set(ids)) != len(ids):
            raise ValueError('Unique NFL receiver IDs required')
        for p in players:
            if not all(number(p[k]) for k in ('targets', 'receptions')) or p['receptions'] > p['targets']:
                raise ValueError('NFL receptions exceed targets')
        if sum(p['targets'] for p in players) > attempts + 1e-6:
            raise ValueError('NFL target budget exceeds pass attempts')
        if sum(p['receptions'] for p in players) > completions + 1e-6:
            raise ValueError('NFL reception budget exceeds completions')


def assess(sport, event, as_of, context):
    """Audit declared evidence; fingerprints do not authenticate the provider."""
    evidence = event.get('quality_evidence', {})
    if not isinstance(evidence, dict):
        raise ValueError('Quality evidence must be an object')
    missing, contradictions = [], []
    computed = {}
    if not isinstance(context, dict):
        raise ValueError('Quality context must be an object')
    cutoff = utc(as_of)
    start = utc(event['start_utc'])
    if cutoff >= start:
        contradictions.append('forecast_not_pregame')
    if context.get('source_input_declares_no_odds') is not True:
        missing.append('explicit_no_odds_declaration')
    expected = context.get('expected_event_ids')
    actual = context.get('actual_event_ids', [])
    if expected is None:
        missing.append('independent_schedule_coverage')
    elif (not isinstance(expected, list) or len(expected) != len(set(map(str, expected)))
          or set(map(str, expected)) != set(map(str, actual))):
        contradictions.append('schedule_coverage_mismatch')
    required = evidence.get('required_inputs')
    observations = evidence.get('observations', [])
    if not isinstance(observations, list) or any(not isinstance(row, dict) for row in observations):
        raise ValueError('Quality observations must be a list of objects')
    if not isinstance(required, dict) or not required:
        missing.append('required_input_policy')
    else:
        by_id = {}
        for row in observations:
            key = row.get('input_id')
            if not isinstance(key, str) or not key:
                raise ValueError('Observation input ID required')
            if key in by_id:
                contradictions.append('conflicting_or_duplicate_input:' + str(key))
            by_id[key] = row
        for key, max_age in required.items():
            row = by_id.get(key)
            if not number(max_age) or max_age <= 0:
                contradictions.append('invalid_freshness_policy:' + key)
                continue
            if not row:
                missing.append('input:' + key)
                continue
            try:
                observed = utc(row['observed_at_utc'])
                available = utc(row['available_at_utc'])
                if observed > cutoff or available > observed or observed >= start:
                    contradictions.append('future_input:' + key)
                elif (cutoff - min(observed, available)).total_seconds() > max_age:
                    missing.append('stale_input:' + key)
            except (KeyError, TypeError, ValueError):
                missing.append('input_timestamp:' + key)
            if not row.get('source_ref') or not _sha(row.get('content_sha256')):
                missing.append('input_provenance:' + key)
    if sport in ('nba', 'nfl') and 'teams' in evidence:
        teams = evidence['teams']
        if (not isinstance(teams, list) or any(not isinstance(t, dict) for t in teams)
                or {t.get('team') for t in teams} != set(event['participants'])):
            contradictions.append('sport_projection_team_identity_mismatch')
        else:
            for team in teams:
                if not isinstance(team.get('players', []), list) or any(not isinstance(p, dict) for p in team.get('players', [])):
                    raise ValueError('Sport projection players must be a list of objects')
            ids = [str(p.get('player_id')) for t in teams for p in t.get('players', [])]
            if len(ids) != len(set(ids)):
                contradictions.append('player_on_multiple_teams')
    checks = [('common_distribution', lambda: market_probabilities(evidence['score_distribution'], evidence['markets']))]
    if sport == 'nba':
        checks.append(('nba_integrity', lambda: nba_integrity(evidence['teams'], evidence['combined_possessions'])))
    if sport == 'nfl':
        checks.append(('nfl_integrity', lambda: nfl_integrity(evidence['teams'])))
    for name, check in checks:
        try:
            computed[name] = check()
        except KeyError:
            missing.append(name)
        except (TypeError, ValueError) as exc:
            contradictions.append(name + ':' + str(exc))
    # Compare the archived forecast with the same score law, not a second model.
    if 'common_distribution' in computed:
        markets = evidence['markets']
        values = (event.get('forecast') or {}).get('probabilities', {})
        if event.get('final_probability') is not None:
            values = {'home': event['final_probability'], 'away': event.get('away_probability')}
            if sport == 'soccer':
                values['draw'] = event.get('draw_probability')
        for side, kind in (('home', 'home_win'), ('away', 'away_win'), ('draw', 'draw')):
            relevant = [computed['common_distribution'][name]['probability'] for name, spec in markets.items() if spec['kind'] == kind]
            if side in values and (not relevant or any(not number(values[side]) or abs(values[side] - p) > 1e-6 for p in relevant)):
                contradictions.append('forecast_distribution_mismatch:' + side)
    if not evidence.get('markets'):
        missing.append('market_definitions')
    # Descriptive scenario range, with no invented weights or confidence level.
    scenarios = evidence.get('scenario_probabilities')
    sensitivity = None
    if scenarios is None:
        missing.append('scenario_sensitivity')
    elif not isinstance(scenarios, list) or len(scenarios) < 2 or any(not number(p) or p > 1 for p in scenarios):
        contradictions.append('invalid_scenario_probabilities')
    else:
        sensitivity = {'minimum': min(scenarios), 'maximum': max(scenarios), 'range_pp': 100 * (max(scenarios) - min(scenarios))}
    official, challenger = event.get('official_baseline'), event.get('challenger')
    comparison = {'official': official, 'challenger': challenger, 'difference_pp': None}
    if official is not None and challenger is not None:
        comparison['difference_pp'] = 100 * (challenger - official)
    result = {'version': VERSION, 'status': 'contradiction' if contradictions else 'incomplete' if missing else 'ready_for_review',
              'missing': sorted(set(missing)), 'contradictions': sorted(set(contradictions)),
              'coverage_expected': len(expected) if isinstance(expected, list) else None,
              'coverage_actual': len(actual), 'scenario_sensitivity': sensitivity,
              'model_comparison': comparison, 'computed_markets': computed.get('common_distribution'),
              'calibration_certified': False, 'selection_approved': False,
              'evidence_sha256': digest({'evidence': evidence, 'context': context, 'as_of_utc': as_of})}
    return result
