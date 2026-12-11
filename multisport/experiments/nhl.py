"""League -> team offense/defense and goalie-residual Poisson partial pooling.

Fixed positive penalties are experimental hyperparameters, not fitted priors.
Goalie residuals are regularized conditional associations, not causal attribution.
"""
import math
from multisport.experiments.common import finite, prior_rows, score_law


def fit(rows, cutoff, team_penalty, goalie_penalty, steps=3000, include_goalies=True):
    prior_rows(rows, cutoff)
    identities = [(r['event_id'], r['attack_team']) for r in rows]
    if len(identities) != len(set(identities)):
        raise ValueError('Duplicate sporting training identity')
    finite(team_penalty, .001, 1e6); finite(goalie_penalty, .001, 1e6)
    if type(steps) is not int or not 100 <= steps <= 10000:
        raise ValueError('Invalid optimization budget')
    teams = sorted({r[k] for r in rows for k in ('attack_team', 'defense_team')})
    goalies = sorted({r['goalie_id'] for r in rows})
    if len(teams) < 2 or not all(isinstance(t, str) and t for t in teams + goalies):
        raise ValueError('Team and goalie identities required')
    ti, gi = {t: i for i, t in enumerate(teams)}, {g: i for i, g in enumerate(goalies)}
    n, k = len(rows), len(teams)
    samples = []
    goalie_teams = {}
    for r in rows:
        if r['attack_team'] == r['defense_team'] or type(r['goals']) is not int or not 0 <= r['goals'] <= 30:
            raise ValueError('Invalid regulation goal observation')
        finite(r['minutes'], 1, 60)
        samples.append((ti[r['attack_team']], ti[r['defense_team']], gi[r['goalie_id']], r['goals'], r['minutes'] / 60))
        goalie_teams.setdefault(r['defense_team'], set()).add(r['goalie_id'])
    if include_goalies and not any(len(gs) >= 2 for gs in goalie_teams.values()):
        raise ValueError('Goalie rotation evidence required to separate defense and goalie')
    weights = [math.log(max(sum(r['goals'] for r in rows) / sum(r['minutes'] / 60 for r in rows), .01))] + [0.] * (2 * k + len(goalies))
    penalties = [0.] + [team_penalty] * (2 * k) + [goalie_penalty] * len(goalies)
    def objective(w):
        grad = [penalties[i] * w[i] / n for i in range(len(w))]
        loss = sum(p * v * v for p, v in zip(penalties, w)) / (2 * n)
        for attack, defense, goalie, goals, exposure in samples:
            ids = (0, 1 + attack, 1 + k + defense)
            if include_goalies:
                ids += (1 + 2 * k + goalie,)
            eta = sum(w[i] for i in ids)
            if not -30 < eta < 10:
                return math.inf, grad
            mean = exposure * math.exp(eta)
            loss += (mean - goals * eta) / n
            for i in ids:
                grad[i] += (mean - goals) / n
        return loss, grad
    converged = False
    for _ in range(steps):
        loss, grad = objective(weights)
        norm = sum(g * g for g in grad)
        if norm < 1e-10:
            converged = True
            break
        rate = 1.
        for __ in range(40):
            candidate = [v - rate * g for v, g in zip(weights, grad)]
            if objective(candidate)[0] <= loss - 1e-4 * rate * norm:
                break
            rate /= 2
        else:
            raise ValueError('Hierarchical optimizer failed')
        weights = candidate
    if not converged:
        raise ValueError('Hierarchical optimizer did not converge')
    return {'weights': weights, 'teams': ti, 'goalies': gi, 'training_n': n,
            'team_penalty': team_penalty, 'goalie_penalty': goalie_penalty,
            'goalie_rotations_by_team': {t: len(gs) for t, gs in goalie_teams.items()},
            'training_cutoff_utc': cutoff, 'converged': True, 'include_goalies': include_goalies}


def predict(model, home, away, home_goalie, away_goalie):
    k, w = len(model['teams']), model['weights']
    if home == away or any(t not in model['teams'] for t in (home, away)):
        raise ValueError('Known, distinct teams required')
    if any(not isinstance(g, str) or not g.strip() for g in (home_goalie, away_goalie)) or home_goalie == away_goalie:
        raise ValueError('Distinct projected goalie identities required')
    def rate(attack, defense, goalie, include_goalie=True):
        index = model['goalies'].get(goalie)
        residual = w[1 + 2 * k + index] if index is not None and include_goalie else 0.
        return math.exp(w[0] + w[1 + model['teams'][attack]] + w[1 + k + model['teams'][defense]] + residual)
    h, a = rate(home, away, away_goalie), rate(away, home, home_goalie)
    law = score_law(h, a)
    no_goalie = score_law(rate(home, away, away_goalie, False), rate(away, home, home_goalie, False))
    def ml(result):
        probs = result['probabilities']
        return {'home': probs['home'] + .5 * probs['draw'], 'away': probs['away'] + .5 * probs['draw']}
    return {'regulation': law, 'ml': ml(law), 'without_goalie_residual': {'regulation': no_goalie, 'ml': ml(no_goalie)},
            'unseen_goalies_shrunk_to_league_prior': [g for g in (home_goalie, away_goalie) if g not in model['goalies']],
            'overtime_home_win_assumption': .5, 'home_advantage_modeled': False}
