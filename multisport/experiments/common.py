"""Small numerical and point-in-time primitives for explicitly opted-in research."""
import math
from multisport.data_lineage import utc


def finite(x, low=-math.inf, high=math.inf):
    if type(x) not in (int, float) or not math.isfinite(x) or not low <= x <= high:
        raise ValueError('Finite sporting parameter outside supported range')
    return x


def prior_rows(rows, cutoff):
    if not isinstance(rows, list) or not rows:
        raise ValueError('Prior observations required')
    end = utc(cutoff)
    seen = set()
    for row in rows:
        key = (str(row['event_id']), str(row.get('side', row.get('player_id', ''))))
        if key in seen:
            raise ValueError('Duplicate training observation')
        seen.add(key)
        if not utc(row['feature_as_of_utc']) < utc(row['start_utc']) <= utc(row['settled_at_utc']) < end:
            raise ValueError('Training chronology leakage')
        if utc(row['available_at_utc']) >= end or utc(row['available_at_utc']) < utc(row['settled_at_utc']):
            raise ValueError('Training observation not available at cutoff')
    return rows


def count_distribution(mean, dispersion=None, tolerance=1e-10):
    """Poisson, or NB2 with Var = mean + mean**2 / dispersion; retain tail audit."""
    finite(mean, .001, 150)
    if dispersion is not None:
        finite(dispersion, .05, 1e6)
    p = math.exp(-mean) if dispersion is None else (dispersion / (dispersion + mean)) ** dispersion
    values = [p]
    cumulative = p
    for n in range(1, 20000):
        if 1 - cumulative <= tolerance:
            return values
        p *= mean / n if dispersion is None else (n - 1 + dispersion) / n * mean / (mean + dispersion)
        values.append(p)
        cumulative += p
    raise ValueError('Count distribution tail exceeds supported numerical budget')


def score_law(home_mean, away_mean, dispersion=None):
    h = count_distribution(home_mean, dispersion)
    a = count_distribution(away_mean, dispersion)
    if len(h) * len(a) > 2000000:
        raise ValueError('Score-law support exceeds numerical budget')
    mass = math.fsum(h) * math.fsum(a)
    probabilities = {'home': 0., 'draw': 0., 'away': 0.}
    for i, ph in enumerate(h):
        for j, pa in enumerate(a):
            probabilities['home' if i > j else 'draw' if i == j else 'away'] += ph * pa / mass
    return {'probabilities': probabilities, 'omitted_mass': max(0., 1 - mass),
            'expected_goals': {'home': home_mean, 'away': away_mean},
            'count_variance': {'home': home_mean if dispersion is None else home_mean + home_mean**2 / dispersion,
                               'away': away_mean if dispersion is None else away_mean + away_mean**2 / dispersion}}


def sigmoid(z):
    return 1 / (1 + math.exp(-max(-40., min(40., z))))


def logit(p):
    finite(p, 1e-8, 1 - 1e-8)
    return math.log(p / (1 - p))
