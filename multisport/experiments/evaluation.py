"""Season/league-separated retrospective walk-forward audit of package B inputs.

Every predictor is refitted using its own strictly prior and available history.
Results never establish a genuinely pregame emission or independent certification.
"""
import argparse
import json
import math
from collections import defaultdict
from pathlib import Path
from datetime import datetime, timezone
from multisport.data_lineage import digest, utc
from multisport.experiments.runner import run


def metrics(rows, name):
    categories = list(rows[0]['probabilities'][name])
    if set(categories) == {'home', 'draw', 'away'}:
        categories = ['away', 'draw', 'home']
    brier = log_loss = rps = 0.
    bins = {c: [[] for _ in range(10)] for c in categories}
    for row in rows:
        probabilities, actual = row['probabilities'][name], row['outcome']
        if set(probabilities) != set(categories) or actual not in probabilities:
            raise ValueError('Evaluation target differs from probability categories')
        brier += sum((p - int(c == actual))**2 for c, p in probabilities.items())
        log_loss -= math.log(max(1e-15, probabilities[actual]))
        if len(categories) == 3:
            cp = cy = 0.
            for c in categories[:-1]:
                cp += probabilities[c]; cy += int(c == actual)
                rps += (cp - cy)**2 / 2
        for c in categories:
            p = probabilities[c]
            bins[c][min(9, int(p * 10))].append((p, int(c == actual)))
    calibration = {}
    for c, groups in bins.items():
        calibration[c] = [{'bin': i, 'n': len(group),
                           'mean_probability': sum(p for p, _ in group) / len(group) if group else None,
                           'observed_frequency': sum(y for _, y in group) / len(group) if group else None}
                          for i, group in enumerate(groups)]
    n = len(rows)
    return {'n': n, 'brier_sum': brier / n, 'log_loss': log_loss / n,
            'rps': rps / n if len(categories) == 3 else None, 'calibration': calibration}


def evaluate(payload):
    protocol = payload['evaluation_protocol']
    seasons = protocol['holdout_seasons']
    minimum = protocol['minimum_games_per_season']
    if (not seasons or len(set(seasons)) != len(seasons) or type(minimum) is not int or minimum < 1):
        raise ValueError('Explicit holdout seasons and positive minimum sample required')
    locked = utc(protocol['locked_at_utc'])
    if any(locked >= utc(e['manifest']['prediction_as_of_utc']) for e in payload['events']):
        raise ValueError('Evaluation protocol must precede all test cutoffs')
    for e in payload['events']:
        if protocol['parameters_sha256_by_sport'].get(e['sport']) != digest(e['parameters']):
            raise ValueError('Experiment parameters differ from locked evaluation protocol')
        if utc(e['settled_at_utc']) > datetime.now(timezone.utc):
            raise ValueError('Evaluation outcome is not yet settled')
        if not e.get('league') or not e.get('season'):
            raise ValueError('League and season required; do not pool incompatible competitions')
        if utc(e['settled_at_utc']) < utc(e['manifest']['event_start_utc']):
            raise ValueError('Outcome settled before start')
    forecasts = run(payload)
    by_identity = {(e['sport'], e['event_id']): e for e in payload['events']}
    grouped = defaultdict(list)
    excluded = []
    for row in forecasts['events']:
        event = by_identity[(row['sport'], row['event_id'])]
        if event['season'] not in seasons:
            continue
        if row['status'] != 'research_only':
            excluded.append({'sport': row['sport'], 'event_id': row['event_id'], 'reason': row['blocked_reason']})
            continue
        labels = {name: values for name, values in row['probabilities'].items()}
        baseline = row['baseline_snapshot']
        if baseline:
            labels['external_frozen_baseline:' + baseline['model_version']] = baseline['probabilities']
        if any(event['outcome'] not in values for values in labels.values()):
            raise ValueError('Outcome class not in prediction target')
        grouped[(row['sport'], event['league'], event['season'])].append({'outcome': event['outcome'], 'probabilities': labels})
    groups = []
    for (sport, league, season), rows in sorted(grouped.items()):
        # Score only variants present for every paired fixture in this group.
        names = set.intersection(*(set(r['probabilities']) for r in rows))
        measured = {name: metrics(rows, name) for name in sorted(names)}
        groups.append({'sport': sport, 'league': league, 'season': season,
                       'paired_games': len(rows), 'sample_sufficient': len(rows) >= minimum,
                       'metrics': measured,
                       'delta_vs_research_baseline': {name: {k: result[k] - measured['baseline'][k] for k in ('brier_sum', 'log_loss')}
                                                      for name, result in measured.items() if name != 'baseline'},
                       'unpaired_variant_names': sorted(set.union(*(set(r['probabilities']) for r in rows)) - names)})
    coverage = []
    for sport, league in sorted({(e['sport'], e['league']) for e in payload['events']}):
        for season in seasons:
            n = len(grouped.get((sport, league, season), []))
            coverage.append({'sport': sport, 'league': league, 'season': season, 'paired_games': n, 'sample_sufficient': n >= minimum})
    report = {'protocol': protocol, 'coverage': coverage, 'groups': groups, 'excluded_events': excluded,
              'forecast_report_sha256': forecasts['content_sha256'], 'input_sha256': digest(payload),
              'evidence_kind': 'retrospective_reconstruction_not_independent_pregame_validation',
              'two_holdout_seasons_requested': len(seasons) >= 2,
              'production_approved': False, 'automatic_promotion_allowed': False,
              'empirically_validated': False,
              'limitations': ['Reported paired deltas are descriptive; no best sensitivity variant is selected.',
                             'Hyperparameters and holdout lock timestamps are caller-declared, not independently authenticated.',
                             'No significance or improvement claim follows from unit tests or a reconstructed backtest.']}
    return {**report, 'content_sha256': digest(report)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    report = evaluate(json.loads(args.input.read_text()))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x') as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
    print(json.dumps({'groups': len(report['groups']), 'excluded': len(report['excluded_events']), 'production_approved': False}))


if __name__ == '__main__':
    main()
