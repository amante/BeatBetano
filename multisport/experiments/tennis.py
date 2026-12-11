"""Surface-conditioned CTL and separate tournament TAS with distinct half-lives.

All scale/decay parameters are frozen experimental hypotheses, not calibrated.
Player names and rankings are not model inputs. Retirement recovery is explicit.
"""
import math
from multisport.data_lineage import utc
from multisport.experiments.common import finite, prior_rows, sigmoid


def run(rows, cutoff, fixture, parameters):
    prior_rows(rows, cutoff)
    identities = [(r['event_id'], r['player_id']) for r in rows]
    if len(identities) != len(set(identities)):
        raise ValueError('Duplicate sporting training identity')
    ctl_days = finite(parameters['ctl_half_life_days'], 1, 730)
    tas_days = finite(parameters['tas_half_life_days'], .1, 90)
    if tas_days >= ctl_days:
        raise ValueError('TAS half-life must be shorter than CTL half-life')
    scale = finite(parameters['elo_scale'], 1, 1000)
    step = finite(parameters['performance_step'], 1, 1000)
    tas_cap = finite(parameters['tas_cap_rating'], 0, 100)
    cross_indoor = finite(parameters['cross_indoor_weight'], 0, 1)
    minimum = parameters['minimum_ctl_matches']
    recovery = parameters['retirement_recovery_matches']
    if type(minimum) is not int or minimum < 2 or type(recovery) is not int or recovery not in (2, 3):
        raise ValueError('CTL sample and two/three-match retirement recovery required')
    players = [fixture['home_player_id'], fixture['away_player_id']]
    if len(set(players)) != 2 or not all(isinstance(p, str) and p for p in players):
        raise ValueError('Two distinct player IDs required')
    if type(fixture['indoor']) is not bool or not fixture['surface'] or not fixture['tournament_id']:
        raise ValueError('Explicit surface, indoor and tournament identity required')
    level_weights = parameters['tournament_level_weights']
    if not isinstance(level_weights, dict) or fixture['tournament_level'] not in level_weights:
        raise ValueError('Tournament-level weighting policy required')
    for weight in level_weights.values():
        finite(weight, .001, 10)
    end = utc(cutoff)
    output = {}
    for player in players:
        history = [r for r in rows if r['player_id'] == player]
        history.sort(key=lambda r: utc(r['start_utc']))
        for row in history:
            if type(row['retired']) is not bool or type(row['physical_issue']) is not bool or type(row['indoor']) is not bool:
                raise ValueError('Explicit tennis physical and indoor status required')
            if type(row['won']) is not int or row['won'] not in (0, 1):
                raise ValueError('Resolved tennis outcome required')
            finite(row['opponent_pregame_rating'], 0, 4000)
            finite(row['opponent_quality_weight'], .001, 1)
        incidents = [i for i, r in enumerate(history) if r['retired'] or r['physical_issue']]
        if incidents:
            clean_after = [r for r in history[incidents[-1] + 1:] if not r['retired'] and not r['physical_issue']]
            if len(clean_after) < recovery:
                raise ValueError('Retirement/physical return not validated for ' + player)
        usable = [r for r in history if r['surface'] == fixture['surface'] and not r['retired'] and not r['physical_issue']]
        # CTL uses other tournaments; current-event adaptation is a separate estimator.
        ctl = [r for r in usable if r['tournament_id'] != fixture['tournament_id']]
        tas = [r for r in usable if r['tournament_id'] == fixture['tournament_id']]
        def weighted(group, half_life):
            weights, values = [], []
            for r in group:
                age = (end - utc(r['settled_at_utc'])).total_seconds() / 86400
                if r['tournament_level'] not in level_weights:
                    raise ValueError('Unspecified historical tournament level')
                weight = 2 ** (-age / half_life) * r['opponent_quality_weight'] * level_weights[r['tournament_level']]
                weight *= 1 if r['indoor'] == fixture['indoor'] else cross_indoor
                if weight > 0:
                    weights.append(weight)
                    values.append(r['opponent_pregame_rating'] + step * (2 * r['won'] - 1))
            if not weights:
                return None, 0
            return sum(w * v for w, v in zip(weights, values)) / sum(weights), len(weights)
        level, n = weighted(ctl, ctl_days)
        adaptation, tas_n = weighted(tas, tas_days)
        if n < minimum or level is None:
            raise ValueError('Insufficient surface CTL history for ' + player)
        shift = max(-tas_cap, min(tas_cap, adaptation - level)) if adaptation is not None else 0.
        output[player] = {'ctl': level, 'ctl_matches': n, 'tas_performance': adaptation,
                          'tas_matches': tas_n, 'tas_adjustment': shift, 'combined_level': level + shift,
                          'recovery_validated': True}
    def probability(key):
        gap = output[players[0]][key] - output[players[1]][key]
        p = sigmoid(math.log(10) * gap / scale)
        return {'home': p, 'away': 1 - p}
    return {'baseline': {'probabilities': probability('ctl')},
            'challenger': {'probabilities': probability('combined_level')},
            'players': output, 'parameters': parameters,
            'baseline_definition': 'CTL-only research ablation, not official 2026-27',
            'limitations': ['Match outcomes and opponent quality only; service/return, workload and crowd effects remain unmodeled.',
                           'A retirement requires two/three subsequent completed, physically clear matches; physical status must be explicit.']}
