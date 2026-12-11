"""NB2 goal-count challenger sharing the existing fitted Poisson goal means."""
import math
from soccer.poisson import fit, predict
from multisport.experiments.common import finite, prior_rows, score_law


def fit_dispersion(observations, candidates):
    if not observations or not candidates:
        raise ValueError('Prior goal-rate pairs and dispersion grid required')
    for mean, goals in observations:
        finite(mean, .001, 150)
        if type(goals) is not int or goals < 0:
            raise ValueError('Integer goal count required')
    grid = []
    for k in candidates:
        finite(k, .05, 1e6)
        loss = 0.
        for mean, goals in observations:
            loss -= (math.lgamma(goals + k) - math.lgamma(k) - math.lgamma(goals + 1)
                     + k * math.log(k / (k + mean)) + goals * math.log(mean / (k + mean)))
        grid.append({'dispersion': k, 'training_log_loss': loss / len(observations)})
    return min(grid, key=lambda r: r['training_log_loss'])['dispersion'], grid


def run(rows, cutoff, fixture, penalty, dispersion_grid):
    prior_rows(rows, cutoff)
    identities = [r['event_id'] for r in rows]
    if len(identities) != len(set(identities)):
        raise ValueError('Duplicate sporting training identity')
    prepared = []
    for r in rows:
        for key in ('hg', 'ag'):
            if type(r[key]) is not int or not 0 <= r[key] <= 30:
                raise ValueError('Invalid regulation score')
        prepared.append({'date': r['start_utc'][:10], 'home': r['home'], 'away': r['away'], 'hg': r['hg'], 'ag': r['ag']})
    finite(penalty, .00001, 100)
    model = fit(prepared, penalty=penalty)
    # Estimate dispersion on training only, using fitted goal means, never holdout outcomes.
    idx, v = model['teams'], model['coefficients']; k = len(idx)
    observations = []
    for r in prepared:
        lh = math.exp(v[0] + v[1] + v[2 + idx[r['home']]] - v[2 + k + idx[r['away']]])
        la = math.exp(v[0] + v[2 + idx[r['away']]] - v[2 + k + idx[r['home']]])
        observations.extend([(lh, r['hg']), (la, r['ag'])])
    dispersion, grid = fit_dispersion(observations, dispersion_grid)
    estimate = predict(model, fixture['home'], fixture['away'], fixture['start_utc'][:10])
    if estimate['unknown_teams']:
        raise ValueError('Unseen soccer teams: insufficient training identity coverage')
    h, a = estimate['expected_goals']
    return {'baseline': score_law(h, a), 'challenger': score_law(h, a, dispersion),
            'selected_dispersion': dispersion, 'training_dispersion_grid': grid,
            'training_n': len(prepared), 'fit_poisson_penalty': penalty,
            'assumption': 'Independent NB2 goal counts; score dependence is not modeled.'}
