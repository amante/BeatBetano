"""NFL availability interactions and Poisson/NB2 shared-tempo sensitivity.

The existing joint engine still assigns each target/carry/reception within the
same game draw. No independently sampled props or invented correlation matrix.
"""
import copy
import math
import random
from nfl.betbuilder_joint import validate, draw, hit, simulate
from multisport.experiments.common import finite, prior_rows, sigmoid, logit
from multisport.data_lineage import utc


def vector(features):
    receivers = finite(features['own_receivers_out'], 0, 15) / 5
    blockers = finite(features['own_blockers_out'], 0, 15) / 5
    defenders = finite(features['opponent_defenders_out'], 0, 15) / 5
    return [receivers, blockers, defenders, receivers * blockers]


def fit_interactions(rows, cutoff, penalty, steps=4000):
    prior_rows(rows, cutoff)
    finite(penalty, .001, 100)
    samples = []
    for r in rows:
        targets, receptions = r['targets'], r['receptions']
        if type(targets) is not int or type(receptions) is not int or not 0 <= receptions <= targets or targets < 1:
            raise ValueError('Resolved historical reception/target counts required')
        samples.append((vector(r['availability_features']), logit(r['baseline_catch_rate']), targets, receptions))
    weights = [0.] * 4
    total = sum(s[2] for s in samples)
    for _ in range(steps):
        gradient = [penalty * w for w in weights]
        for x, offset, targets, receptions in samples:
            error = (targets * sigmoid(offset + sum(w * v for w, v in zip(weights, x))) - receptions) / total
            gradient = [g + error * v for g, v in zip(gradient, x)]
        if sum(g * g for g in gradient) < 1e-10:
            break
        weights = [w - .05 * g for w, g in zip(weights, gradient)]
    else:
        raise ValueError('Availability interaction optimizer did not converge')
    return {'weights': weights, 'penalty': penalty, 'training_targets': total, 'training_n': len(rows),
            'features': ['receivers_out_per5', 'blockers_out_per5', 'opponent_defenders_out_per5', 'receivers_x_blockers'],
            'training_cutoff_utc': cutoff}


def adjusted_config(config, model):
    result = copy.deepcopy(config)
    for player in result['players']:
        if player['position'] in ('WR', 'TE', 'RB') and player['status'] == 'available':
            x = vector(result['availability_features'][player['team']])
            offset = sum(w * v for w, v in zip(model['weights'], x))
            # Structural 0/1 probabilities stay fixed; no logit of a boundary.
            if 0 < player['catch_rate'] < 1:
                player['catch_rate'] = sigmoid(logit(player['catch_rate']) + offset)
    return result


def poisson(rng, mean):
    # Knuth sampling is stable for supported game means <= 450.
    finite(mean, 0, 450)
    limit, product, count = math.exp(-mean), 1., 0
    while product > limit:
        product *= rng.random(); count += 1
    return max(0, count - 1)


def sample_plays(config, scenario, rng, dispersion, shared_fraction):
    # Sum gamma components: marginal Gamma(k,1/k), Cov(mult_A,mult_B)=rho/k.
    shared = rng.gammavariate(dispersion * shared_fraction, 1 / dispersion) if dispersion and shared_fraction else 0.
    plays = {}
    for team in config['teams']:
        factor = 1.
        if dispersion is not None:
            independent = rng.gammavariate(dispersion * (1 - shared_fraction), 1 / dispersion) if shared_fraction < 1 else 0.
            factor = shared + independent
        mean = finite(scenario['plays'][team] * scenario['pace_factor'], 1, 225) * factor
        if mean > 450:
            raise ValueError('Tempo tail exceeds supported numerical domain')
        plays[team] = poisson(rng, mean)
        if plays[team] > 300:
            raise ValueError('Simulated play volume exceeds physical support; revise dispersion')
    return plays


def variant(config, legs, samples, seed, dispersion, shared_fraction):
    if type(samples) is not int or not 100 <= samples <= 100000 or type(seed) is not int:
        raise ValueError('Bounded Monte Carlo sample count and integer seed required')
    if dispersion is not None:
        finite(dispersion, 1, 1e6)
    finite(shared_fraction, 0, 1)
    rng = random.Random(seed)
    counts, joint, volumes = [0] * len(legs), 0, []
    for _ in range(samples):
        scenario = rng.choices(config['scenarios'], weights=[s['weight'] for s in config['scenarios']], k=1)[0]
        plays = sample_plays(config, scenario, rng, dispersion, shared_fraction)
        stats = draw(config, rng, scenario_override=scenario, plays_override=plays)
        hits = [hit(stats, leg) for leg in legs]
        counts = [n + passed for n, passed in zip(counts, hits)]
        joint += all(hits)
        volumes.append([plays[t] for t in config['teams']])
    p = joint / samples
    z = 1.96; denominator = 1 + z * z / samples
    center = (p + z * z / (2 * samples)) / denominator
    radius = z * math.sqrt(p * (1 - p) / samples + z * z / (4 * samples * samples)) / denominator
    means = [sum(v[i] for v in volumes) / samples for i in range(2)]
    variance = [sum((v[i] - means[i])**2 for v in volumes) / samples for i in range(2)]
    covariance = sum((v[0] - means[0]) * (v[1] - means[1]) for v in volumes) / samples
    return {'joint_probability': p, 'marginal_probabilities': [n / samples for n in counts],
            'independence_probability': math.prod(n / samples for n in counts),
            'joint_mc_interval95': [max(0., center - radius), min(1., center + radius)],
            'play_means': means, 'play_variances': variance, 'play_covariance': covariance,
            'dispersion': dispersion, 'shared_tempo_fraction': shared_fraction,
            'samples': samples, 'seed': seed}


def run(config, legs, rows, cutoff, penalty, dispersion, correlation_grid, samples, seed):
    validate(config, legs)
    if utc(config['manifest']['prediction_as_of_utc']) != utc(cutoff):
        raise ValueError('NFL fit and simulation cutoffs differ')
    if type(samples) is not int or not 100 <= samples <= 100000 or type(seed) is not int:
        raise ValueError('Bounded simulation count and integer seed required')
    finite(dispersion, 1, 1e6)
    if not correlation_grid or len(set(correlation_grid)) != len(correlation_grid):
        raise ValueError('Distinct shared-tempo sensitivity grid required')
    model = fit_interactions(rows, cutoff, penalty)
    adjusted = adjusted_config(config, model)
    # Original engine output remains the named baseline, with its normal play-volume law.
    baseline = simulate(config, legs, samples=samples, seed=seed)
    poisson_reference = variant(config, legs, samples, seed, None, 0)
    poisson_adjusted = variant(adjusted, legs, samples, seed, None, 0)
    sensitivity = []
    for fraction in correlation_grid:
        sensitivity.append(variant(adjusted, legs, samples, seed, dispersion, fraction))
    return {'baseline': baseline, 'poisson_without_interactions': poisson_reference,
            'poisson_with_interactions': poisson_adjusted, 'challenger': sensitivity,
            'interaction_model': model,
            'sensitivity_joint_range': [min(r['joint_probability'] for r in sensitivity), max(r['joint_probability'] for r in sensitivity)],
            'limitations': ['Shared-tempo fraction is a scenario parameter, not a fitted prop correlation.',
                           'Reception interactions are regularized associations, not causal injury effects.',
                           'Counts are subject to the existing engine coverage assumptions; no NFL score/ML model is added.',
                           'Intervals describe Monte Carlo error only; no scenario is selected using evaluation outcomes.']}
