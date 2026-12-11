"""Run five-sport package B in isolation; seal new artifacts and never promote.

python -m multisport.experiments.runner --input experiments.json --output report.json
Top-level payload: {events: [{sport,event_id,manifest,fixture,inputs,parameters}]}.
Missing or invalid evidence produces a per-event blocked row, never a fallback pick.
"""
import argparse
import copy
import json
from datetime import datetime, timezone
from pathlib import Path
from multisport.data_lineage import verify_manifest, digest, utc
from multisport.forecast_revisions import verify_snapshot
from multisport.experiments.common import finite

VERSION = '2026-27.1-package-B-v1'


def dispatch(event):
    verify_manifest(event['manifest'])
    fixture, inputs, params, sport = event['fixture'], event['inputs'], event['parameters'], event['sport']
    cutoff = event['manifest']['prediction_as_of_utc']
    if utc(fixture['start_utc']) != utc(event['manifest']['event_start_utc']):
        raise ValueError('Fixture and source-manifest start mismatch')
    if any(not isinstance(fixture[k], str) or not fixture[k].strip() for k in ('home', 'away')) or fixture['home'] == fixture['away']:
        raise ValueError('Distinct participants required')
    if not str(event['event_id']).strip():
        raise ValueError('Event identity required')
    if sport == 'nhl':
        from multisport.experiments.nhl import fit, predict
        kwargs = {'team_penalty': params['team_penalty'], 'goalie_penalty': params['goalie_penalty']}
        trained = fit(inputs['history'], cutoff, **kwargs)
        base = fit(inputs['history'], cutoff, include_goalies=False, **kwargs)
        args = [fixture[k] for k in ('home', 'away', 'home_goalie', 'away_goalie')]
        return {'baseline': predict(base, *args), 'challenger': predict(trained, *args),
                'model': trained, 'baseline_model': base,
                'baseline_definition': 'Team-only refit without goalie effects; research ablation, not official model.'}
    if sport == 'soccer':
        from multisport.experiments.soccer import run
        return run(inputs['history'], cutoff, fixture, params['penalty'], params['dispersion_grid'])
    if sport == 'tennis':
        from multisport.experiments.tennis import run
        if [fixture['home_player_id'], fixture['away_player_id']] != [fixture['home'], fixture['away']]:
            raise ValueError('Tennis fixture participants must use stable player IDs')
        return run(inputs['history'], cutoff, fixture, params)
    if sport == 'nba':
        from multisport.experiments.nba import run
        for config in [inputs['baseline'], *inputs['scenarios']]:
            if [t['team'] for t in config['teams']] != [fixture['home'], fixture['away']]:
                raise ValueError('NBA projection identity mismatch')
        return run(inputs['baseline'], inputs['scenarios'], params['samples'], params['seed'])
    if sport == 'nfl':
        from multisport.experiments.nfl import run
        config = inputs['config']
        if digest(config['manifest']) != digest(event['manifest']) or config['teams'] != [fixture['home'], fixture['away']]:
            raise ValueError('NFL simulation identity/cutoff mismatch')
        return run(config, inputs['legs'], inputs['history'], cutoff, params['interaction_penalty'],
                   params['dispersion'], params['shared_tempo_grid'], params['samples'], params['seed'])
    raise ValueError('Unsupported experiment sport')


def variants(sport, result):
    if sport == 'nhl':
        return {k: result[k]['ml'] for k in ('baseline', 'challenger')}
    if sport == 'nba':
        return {k: {'home': result[k]['probabilities']['home_ml'], 'away': result[k]['probabilities']['away_ml']} for k in ('baseline', 'challenger')}
    if sport == 'nfl':
        names = {'baseline': result['baseline'], 'poisson_without_interactions': result['poisson_without_interactions'],
                 'poisson_with_interactions': result['poisson_with_interactions']}
        names.update({'nb_shared_' + str(r['shared_tempo_fraction']): r for r in result['challenger']})
        return {name: {'hit': r['joint_probability'], 'miss': 1 - r['joint_probability']} for name, r in names.items()}
    return {k: result[k]['probabilities'] for k in ('baseline', 'challenger')}


def external_baseline(event):
    snap = event.get('baseline_snapshot')
    if snap is None:
        return None
    verify_snapshot(snap)
    if snap.get('emission_kind') != 'pregame' or utc(snap['emitted_at_utc']) >= utc(event['fixture']['start_utc']):
        raise ValueError('External baseline was not emitted pregame')
    if utc(snap['as_of_utc']) > utc(event['manifest']['prediction_as_of_utc']):
        raise ValueError('Baseline follows experiment cutoff')
    if snap['sport'] != event['sport']:
        raise ValueError('External baseline sport mismatch')
    row = next((r for r in snap['events'] if r['event_id'] == str(event['event_id'])), None)
    if (not row or row['participants'] != [event['fixture']['home'], event['fixture']['away']]
            or utc(row['start_utc']) != utc(event['fixture']['start_utc'])):
        raise ValueError('External baseline fixture identity mismatch')
    if row.get('forecast') is None:
        raise ValueError('External baseline has no frozen forecast')
    return {'snapshot_sha256': snap['content_sha256'], 'model_version': row['forecast']['model_version'],
            'probabilities': row['forecast']['probabilities'],
            'classification': row['forecast'].get('source_classification', 'unverified_model_classification'),
            'calibration_certified': row['forecast'].get('calibration_certified') is True}


def run(payload):
    events = payload['events']
    if not isinstance(events, list):
        raise ValueError('Experiment event list required')
    rows, seen = [], set()
    now = datetime.now(timezone.utc)
    for event in events:
        key = (event.get('sport'), event.get('event_id'))
        if key in seen:
            raise ValueError('Duplicate experiment event')
        seen.add(key)
        row = {'sport': key[0], 'event_id': key[1], 'status': 'blocked', 'result': None,
               'model_version': VERSION, 'input_sha256': digest(event), 'baseline_snapshot': None}
        try:
            if utc(event['manifest']['prediction_as_of_utc']) > now:
                raise ValueError('Experiment cutoff cannot be in the future')
            # Never send settlement labels/metadata to the predictor.
            clean = {k: copy.deepcopy(event[k]) for k in ('sport', 'event_id', 'fixture', 'manifest', 'inputs', 'parameters')}
            result = dispatch(clean)
            probabilities = variants(event['sport'], result)
            for values in probabilities.values():
                if not values or abs(sum(finite(p, 0, 1) for p in values.values()) - 1) > 1e-6:
                    raise ValueError('Invalid experiment probability vector')
            baseline = external_baseline(event)
            deltas = None
            if baseline:
                categories = set(next(iter(probabilities.values())))
                if set(baseline['probabilities']) != categories:
                    raise ValueError('Baseline market differs from experimental target')
                deltas = {name: {k: 100 * (values[k] - baseline['probabilities'][k]) for k in categories}
                          for name, values in probabilities.items()}
            row.update(status='research_only', result=result, probabilities=probabilities,
                       manifest=copy.deepcopy(event['manifest']), baseline_snapshot=baseline, delta_vs_external_baseline_pp=deltas,
                       emission_kind='pregame' if now < utc(event['fixture']['start_utc']) else 'retrospective_reconstruction')
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            row['blocked_reason'] = str(exc)
        rows.append(row)
    sources = sorted(Path(__file__).parent.glob('*.py'))
    model_code = {p.name: digest(p.read_text()) for p in sources}
    for relative in ('nba/score_path.py', 'nfl/betbuilder_joint.py', 'soccer/poisson.py', 'multisport/quality_gate.py',
                     'multisport/data_lineage.py', 'multisport/contract.py', 'multisport/forecast_revisions.py',
                     'multisport/calibration_audit.py'):
        model_code[relative] = digest((Path(__file__).resolve().parents[2] / relative).read_text())
    report = {'model_version': VERSION, 'emitted_at_utc': now.isoformat(), 'events': rows,
              'research_events': sum(r['status'] == 'research_only' for r in rows),
              'blocked_events': sum(r['status'] == 'blocked' for r in rows),
              'input_sha256': digest(payload), 'model_code_sha256': digest(model_code),
              'model_code_components': model_code, 'odds_used': False, 'production_approved': False,
              'automatic_promotion_allowed': False, 'empirically_validated': False,
              'source_authenticity_independently_verified': False}
    return {**report, 'content_sha256': digest(report)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    report = run(json.loads(args.input.read_text()))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x') as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
    print(json.dumps({k: report[k] for k in ('model_version', 'research_events', 'blocked_events', 'production_approved')}))


if __name__ == '__main__':
    main()
