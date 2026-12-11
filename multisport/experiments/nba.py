"""Weighted minute scenarios reusing the existing NBA first-passage simulator."""
import math
from nba.score_path import simulate
from multisport.quality_gate import nba_integrity
from multisport.experiments.common import finite


def run(baseline, scenarios, simulations, seed):
    if not scenarios or abs(sum(finite(s['weight'], 0, 1) for s in scenarios) - 1) > 1e-8:
        raise ValueError('Exogenous pregame scenario weights must sum to one')
    def evaluate(config):
        teams = config['teams']
        nba_integrity(teams, config['combined_possessions'])
        for i, side in enumerate(('home', 'away')):
            if abs(config[side]['ppp'] - teams[i]['ppp']) > 1e-8:
                raise ValueError('Minute scenario and path PPP differ')
        pace = sum(t['possessions'] for t in teams) / 2
        return simulate(config['home'], config['away'], pace, simulations=simulations, seed=seed)
    base = evaluate(baseline)
    details = []
    expected_teams = [t['team'] for t in baseline['teams']]
    for scenario in scenarios:
        if [t['team'] for t in scenario['teams']] != expected_teams:
            raise ValueError('NBA scenario team identity/order mismatch')
        details.append({'weight': scenario['weight'], 'name': scenario['name'], 'path': evaluate(scenario)})
    keys = base['probabilities']
    mixed = {key: sum(s['weight'] * s['path']['probabilities'][key] for s in details) for key in keys}
    # Shared seeds deliberately correlate scenarios. The triangle bound is valid
    # without assuming independent Monte Carlo errors between weighted scenarios.
    mc_upper = {key: sum(s['weight'] * s['path']['monte_carlo_se'][key] for s in details) for key in keys}
    gap_pp = abs(100 * (mixed['home_ml'] - mixed['away_ml']))
    return {'baseline': base, 'challenger': {'probabilities': mixed, 'monte_carlo_se_upper_bound': mc_upper},
            'scenario_paths': details, 'delta_pp': {key: 100 * (mixed[key] - keys[key]) for key in keys},
            'dual_screen': gap_pp <= 6 + 1e-10, 'dual_gap_pp': gap_pp, 'dual_threshold_pp': 6,
            'includes_overtime': True, 'plus20_method': 'first passage on every simulated scoring event',
            'limitations': ['Scenario PPP/effects and weights must come from pregame sporting evidence, not odds.',
                           'Existing simulator uses the average team possession projection for paired possession paths.',
                           'Monte Carlo uncertainty is not parameter uncertainty or historical calibration.']}
