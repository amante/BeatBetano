import copy
import math
import random
import unittest
from datetime import datetime, timedelta, timezone
from multisport.data_lineage import digest
from multisport.experiments.common import count_distribution, prior_rows
from multisport.experiments import nhl, soccer, tennis, nba, nfl
from multisport.experiments.runner import run, dispatch
from nfl.tests.test_betbuilder_joint import config, leg

CUTOFF = '2026-10-01T12:00:00Z'
START = '2026-10-01T20:00:00Z'


def stamp(i):
    return (datetime(2026, 9, 1, tzinfo=timezone.utc) + timedelta(days=i)).isoformat()


def history_row(i, **kwargs):
    return {'event_id': str(i), 'feature_as_of_utc': stamp(i - 1), 'start_utc': stamp(i),
            'settled_at_utc': stamp(i + .1), 'available_at_utc': stamp(i + .2), **kwargs}


def manifest():
    return {'prediction_as_of_utc': CUTOFF, 'event_start_utc': START, 'odds_used_in_model': False,
            'sources': [{'source_id': 'synthetic-unit-test', 'observed_at_utc': CUTOFF, 'content_sha256': 'a' * 64}]}


def hockey_rows():
    return [history_row(i, side=side, attack_team=attack, defense_team=defense, goalie_id=defense + str(i % 2),
                        goals=(i + (side == 'home')) % 5, minutes=60)
            for i in range(12) for side, attack, defense in [('home', 'A', 'B'), ('away', 'B', 'A')]]


def tennis_rows():
    return [history_row(i, side=p, player_id=p, tournament_id='OLD' if i < 4 else 'CURRENT', tournament_level='ATP250', surface='hard',
                        indoor=False, won=int((p == 'A') != (i % 3 == 0)), opponent_pregame_rating=1500 + i * 10,
                        opponent_quality_weight=1., retired=False, physical_issue=False)
            for p in ('A', 'B') for i in range(5)]


def tennis_parameters():
    return {'ctl_half_life_days': 60, 'tas_half_life_days': 5, 'elo_scale': 400, 'performance_step': 200,
            'tas_cap_rating': 30, 'cross_indoor_weight': .5, 'minimum_ctl_matches': 2, 'retirement_recovery_matches': 3, 'tournament_level_weights': {'ATP250': 1.}}


def nba_config(ppp=1.1):
    blocks = [[0, 0, 0, 0], [1, 1, 1, 1], [2, 2, 2, 2], [3, 3, 3, 3]]
    teams = [{'team': t, 'players': [{'player_id': t + str(i), 'minutes': 30} for i in range(8)],
              'possessions': 95, 'ppp': ppp, 'points': 95 * ppp} for t in ('A', 'B')]
    kernel = {'ppp': ppp, 'turnover_rate': .1, 'transition_bonus': .1, 'non_turnover_blocks': blocks}
    return {'teams': teams, 'combined_possessions': 190, 'home': copy.deepcopy(kernel), 'away': copy.deepcopy(kernel)}


def nfl_rows():
    return [history_row(i, targets=20, receptions=10 + i % 4, baseline_catch_rate=.75,
                        availability_features={'own_receivers_out': i % 3, 'own_blockers_out': i % 2, 'opponent_defenders_out': i % 4})
            for i in range(10)]


class PackageBTests(unittest.TestCase):
    def test_negative_binomial_mean_variance_and_poisson_limit(self):
        for k in (None, 2, 100000):
            values = count_distribution(3, k)
            self.assertAlmostEqual(sum(values), 1, places=8)
            mean = sum(i * p for i, p in enumerate(values))
            variance = sum((i - mean)**2 * p for i, p in enumerate(values))
            self.assertAlmostEqual(mean, 3, places=7)
            self.assertAlmostEqual(variance, 3 if k is None else 3 + 9 / k, places=6)
        for value in (float('nan'), True, -1):
            with self.assertRaises(ValueError): count_distribution(value)

    def test_chronology_rejects_future_and_duplicate_settlements(self):
        row = history_row(1)
        self.assertEqual(prior_rows([row], CUTOFF), [row])
        for field in ('feature_as_of_utc', 'available_at_utc', 'settled_at_utc'):
            bad = dict(row); bad[field] = START
            with self.assertRaises(ValueError): prior_rows([bad], CUTOFF)
        with self.assertRaises(ValueError): prior_rows([row, row], CUTOFF)

    def test_nhl_fits_separate_regularized_components_and_refit_ablation(self):
        rows = hockey_rows()
        fitted = nhl.fit(rows, CUTOFF, 4, 8)
        baseline = nhl.fit(rows, CUTOFF, 4, 8, include_goalies=False)
        self.assertTrue(fitted['converged'])
        self.assertTrue(all(w == 0 for w in baseline['weights'][1 + 2 * len(baseline['teams']):]))
        result = nhl.predict(fitted, 'A', 'B', 'A0', 'B0')
        self.assertAlmostEqual(sum(result['ml'].values()), 1)
        self.assertAlmostEqual(sum(result['regulation']['probabilities'].values()), 1)
        pooled = nhl.predict(fitted, 'A', 'B', 'UNSEEN', 'B0')
        self.assertEqual(pooled['unseen_goalies_shrunk_to_league_prior'], ['UNSEEN'])
        rows = [dict(r, goalie_id=r['defense_team'] + '0') for r in rows]
        with self.assertRaisesRegex(ValueError, 'rotation'): nhl.fit(rows, CUTOFF, 4, 8)

    def test_soccer_selection_uses_only_prior_counts(self):
        rows = [history_row(i, home='A' if i % 2 else 'B', away='B' if i % 2 else 'A', hg=i % 4, ag=(i + 1) % 3) for i in range(12)]
        result = soccer.run(rows, CUTOFF, {'home': 'A', 'away': 'B', 'start_utc': START}, .01, [1, 3, 1000])
        self.assertIn(result['selected_dispersion'], (1, 3, 1000))
        self.assertAlmostEqual(sum(result['challenger']['probabilities'].values()), 1)
        for side in ('home', 'away'):
            self.assertGreater(result['challenger']['count_variance'][side], result['challenger']['expected_goals'][side])
        rows[-1]['available_at_utc'] = START
        with self.assertRaises(ValueError): soccer.run(rows, CUTOFF, {'home': 'A', 'away': 'B', 'start_utc': START}, .01, [1, 3])

    def test_tennis_temporal_separation_surface_and_return_gate(self):
        fixture = {'home_player_id': 'A', 'away_player_id': 'B', 'tournament_id': 'CURRENT', 'tournament_level': 'ATP250', 'surface': 'hard', 'indoor': False}
        rows = tennis_rows(); params = tennis_parameters()
        result = tennis.run(rows, CUTOFF, fixture, params)
        self.assertEqual(result['players']['A']['ctl_matches'], 4)
        self.assertEqual(result['players']['A']['tas_matches'], 1)
        self.assertLessEqual(abs(result['players']['A']['tas_adjustment']), 30)
        self.assertAlmostEqual(sum(result['challenger']['probabilities'].values()), 1)
        rows[-1]['retired'] = True
        with self.assertRaisesRegex(ValueError, 'return'): tennis.run(rows, CUTOFF, fixture, params)
        with self.assertRaisesRegex(ValueError, 'surface CTL'): tennis.run(tennis_rows(), CUTOFF, dict(fixture, surface='clay'), params)
        params['tas_half_life_days'] = 90
        with self.assertRaises(ValueError): tennis.run(tennis_rows(), CUTOFF, fixture, params)

    def test_nba_paths_conserve_probability_and_minute_scenarios(self):
        baseline = nba_config()
        scenarios = [{**nba_config(), 'weight': 1, 'name': 'same'}]
        result = nba.run(baseline, scenarios, 100, 42)
        self.assertEqual(result['baseline']['probabilities'], result['challenger']['probabilities'])
        p = result['challenger']['probabilities']
        self.assertAlmostEqual(p['home_ml'] + p['away_ml'], 1)
        self.assertAlmostEqual(p['either_plus20'], p['home_plus20'] + p['away_plus20'] - p['both_plus20'])
        self.assertEqual(result['dual_screen'], result['dual_gap_pp'] <= 6 + 1e-10)
        bad = copy.deepcopy(scenarios); bad[0]['teams'][0]['players'][0]['minutes'] = 29
        with self.assertRaisesRegex(ValueError, '240'): nba.run(baseline, bad, 100, 42)

    def test_nfl_shared_tempo_overdispersion_and_joint_opportunity_budgets(self):
        c = config(); c['manifest'] = manifest()
        for scenario in c['scenarios']:
            scenario.update(pace_factor=1., weather_factor=1., plays={'A': 65, 'B': 65})
        c['availability_features'] = {t: {'own_receivers_out': 2, 'own_blockers_out': 1, 'opponent_defenders_out': 1} for t in c['teams']}
        model = nfl.fit_interactions(nfl_rows(), CUTOFF, .1)
        self.assertTrue(all(math.isfinite(w) for w in model['weights']))
        updated = nfl.adjusted_config(c, model)
        self.assertEqual(c['players'][1]['catch_rate'], .8)
        rng = random.Random(42)
        volumes = [nfl.sample_plays(c, c['scenarios'][0], rng, 30, 1) for _ in range(1500)]
        ma = sum(v['A'] for v in volumes) / len(volumes)
        var = sum((v['A'] - ma)**2 for v in volumes) / len(volumes)
        self.assertGreater(var, ma * 1.5)
        from nfl.betbuilder_joint import draw
        stats = draw(updated, random.Random(1), scenario_override=c['scenarios'][0], plays_override={'A': 80, 'B': 70})
        for team in c['teams']:
            self.assertAlmostEqual(stats[team + 'QB']['pass_yards'], sum(stats[team + pos]['receiving_yards'] for pos in ('WR', 'TE', 'RB')))
            for pos in ('WR', 'TE', 'RB'):
                self.assertLessEqual(stats[team + pos]['receptions'], stats[team + pos]['targets'])
        result = nfl.run(c, [leg(value=40), leg(value=80)], nfl_rows(), CUTOFF, .1, 30, [0, 1], 100, 42)
        for variant in result['challenger']:
            self.assertEqual(variant['joint_probability'], variant['marginal_probabilities'][1])
        self.assertEqual(result, nfl.run(c, [leg(value=40), leg(value=80)], nfl_rows(), CUTOFF, .1, 30, [0, 1], 100, 42))

    def test_runner_isolates_missing_data_and_fingerprints_every_event(self):
        event = {'sport': 'tennis', 'event_id': '1', 'manifest': manifest(),
                 'fixture': {'home': 'A', 'away': 'B', 'home_player_id': 'A', 'away_player_id': 'B',
                             'start_utc': START, 'tournament_id': 'CURRENT', 'tournament_level': 'ATP250', 'surface': 'hard', 'indoor': False},
                 'inputs': {'history': tennis_rows()}, 'parameters': tennis_parameters()}
        bad = dict(event, event_id='2', inputs={})
        payload = {'events': [event, bad]}; before = digest(payload)
        report = run(payload)
        self.assertEqual(report['research_events'], 1)
        self.assertEqual(report['blocked_events'], 1)
        self.assertEqual(report['events'][0]['emission_kind'], 'retrospective_reconstruction')
        self.assertFalse(report['production_approved'])
        self.assertFalse(report['empirically_validated'])
        self.assertEqual(before, digest(payload))
        self.assertEqual(report['events'][0]['input_sha256'], digest(event))
        changed = copy.deepcopy(event); changed['fixture']['start_utc'] = CUTOFF
        with self.assertRaisesRegex(ValueError, 'mismatch'): dispatch(changed)


class EvaluationTests(unittest.TestCase):
    def event(self):
        return {'sport': 'tennis', 'event_id': 'eval1', 'manifest': manifest(), 'league': 'ATP-hard', 'season': '2026',
                'outcome': 'home', 'settled_at_utc': '2026-10-02T00:00:00Z',
                'fixture': {'home': 'A', 'away': 'B', 'home_player_id': 'A', 'away_player_id': 'B',
                            'start_utc': START, 'tournament_id': 'CURRENT', 'tournament_level': 'ATP250', 'surface': 'hard', 'indoor': False},
                'inputs': {'history': tennis_rows()}, 'parameters': tennis_parameters()}

    def payload(self):
        return {'events': [self.event()], 'evaluation_protocol': {
            'holdout_seasons': ['2025', '2026'], 'minimum_games_per_season': 50,
            'locked_at_utc': '2026-01-01T00:00:00Z',
            'parameters_sha256_by_sport': {'tennis': digest(tennis_parameters())}}}

    def test_season_coverage_missing_holdout_and_no_promotion(self):
        from multisport.experiments.evaluation import evaluate
        report = evaluate(self.payload())
        self.assertEqual(len(report['groups']), 1)
        self.assertEqual([r['paired_games'] for r in report['coverage']], [0, 1])
        self.assertTrue(all(not r['sample_sufficient'] for r in report['coverage']))
        metrics = report['groups'][0]['metrics']
        self.assertEqual(metrics['baseline']['n'], 1)
        self.assertIsNone(metrics['baseline']['rps'])
        self.assertFalse(report['production_approved'])
        self.assertFalse(report['empirically_validated'])

    def test_no_target_outcome_reaches_predictor(self):
        payload = self.payload()
        first = run(payload)['events'][0]['probabilities']
        payload['events'][0]['outcome'] = 'away'
        second = run(payload)['events'][0]['probabilities']
        self.assertEqual(first, second)

    def test_locked_parameters_and_outcome_validation(self):
        from multisport.experiments.evaluation import evaluate
        for mutation in ('parameters', 'locked', 'class', 'settled'):
            with self.subTest(mutation=mutation):
                p = self.payload()
                if mutation == 'parameters': p['events'][0]['parameters']['ctl_half_life_days'] = 90
                if mutation == 'locked': p['evaluation_protocol']['locked_at_utc'] = START
                if mutation == 'class': p['events'][0]['outcome'] = 'draw'
                if mutation == 'settled': p['events'][0]['settled_at_utc'] = CUTOFF
                with self.assertRaises(ValueError): evaluate(p)

    def test_multiclass_rps_and_empty_calibration_bins(self):
        from multisport.experiments.evaluation import metrics
        rows = [{'outcome': 'home', 'probabilities': {'x': {'home': .7, 'draw': .2, 'away': .1}}}]
        score = metrics(rows, 'x')
        self.assertAlmostEqual(score['brier_sum'], .14)
        self.assertAlmostEqual(score['rps'], .05)
        self.assertTrue(any(b['mean_probability'] is None for b in score['calibration']['home']))

    def test_frozen_external_baseline_and_identity(self):
        from multisport.forecast_revisions import snapshot
        from multisport.sport_adapters import adapt
        from multisport.experiments.runner import external_baseline
        from unittest.mock import patch
        e = self.event()
        source = {'as_of_utc': '2026-10-01T11:00:00Z', 'odds_used': False, 'events': [
            {'event_id': 'eval1', 'start_utc': START, 'home_team': 'A', 'away_team': 'B', 'p_home': .6}]}
        # Mock only the emission clock to test a genuinely pregame-sealed baseline.
        with patch('multisport.forecast_revisions.datetime') as clock:
            clock.now.return_value = datetime(2026, 10, 1, 11, 1, tzinfo=timezone.utc)
            e['baseline_snapshot'] = snapshot(adapt('tennis', source, revision='research-reference'))
        baseline = external_baseline(e)
        self.assertEqual(baseline['model_version'], 'research-reference')
        self.assertFalse(baseline['calibration_certified'])
        result = run({'events': [e]})
        self.assertIsNotNone(result['events'][0]['delta_vs_external_baseline_pp'])
        e['fixture']['home'] = 'OTHER'
        with self.assertRaisesRegex(ValueError, 'identity'): external_baseline(e)


class RunnerIntegrationTests(unittest.TestCase):
    def events(self):
        common = {'manifest': manifest(), 'fixture': {'home': 'A', 'away': 'B', 'start_utc': START}}
        hockey = {**copy.deepcopy(common), 'sport': 'nhl', 'event_id': 'nhl',
                  'inputs': {'history': hockey_rows()}, 'parameters': {'team_penalty': 4, 'goalie_penalty': 8}}
        hockey['fixture'].update(home_goalie='A0', away_goalie='B0')
        football = {**copy.deepcopy(common), 'sport': 'soccer', 'event_id': 'soccer',
                    'inputs': {'history': [history_row(i, home='A' if i % 2 else 'B', away='B' if i % 2 else 'A', hg=i % 4, ag=(i + 1) % 3) for i in range(12)]},
                    'parameters': {'penalty': .01, 'dispersion_grid': [1, 3, 1000]}}
        basketball = {**copy.deepcopy(common), 'sport': 'nba', 'event_id': 'nba',
                      'inputs': {'baseline': nba_config(), 'scenarios': [{**nba_config(1.15), 'name': 'alternative', 'weight': 1}]},
                      'parameters': {'samples': 100, 'seed': 42}}
        c = config(); c['manifest'] = manifest()
        c['availability_features'] = {t: {'own_receivers_out': 2, 'own_blockers_out': 1, 'opponent_defenders_out': 1} for t in c['teams']}
        american = {**copy.deepcopy(common), 'sport': 'nfl', 'event_id': 'nfl',
                    'inputs': {'config': c, 'legs': [leg(value=40)], 'history': nfl_rows()},
                    'parameters': {'interaction_penalty': .1, 'dispersion': 30, 'shared_tempo_grid': [0, 1], 'samples': 100, 'seed': 42}}
        return [hockey, football, basketball, american, EvaluationTests().event()]

    def test_all_five_dispatches_and_sealed_code_provenance(self):
        payload = {'events': self.events()}
        report = run(payload)
        self.assertEqual(report['research_events'], 5, [r.get('blocked_reason') for r in report['events']])
        self.assertEqual(report['blocked_events'], 0)
        body = {k: v for k, v in report.items() if k != 'content_sha256'}
        self.assertEqual(report['content_sha256'], digest(body))
        self.assertIn('nba/score_path.py', report['model_code_components'])
        self.assertIn('nfl/betbuilder_joint.py', report['model_code_components'])
        self.assertTrue(all(r['baseline_snapshot'] is None for r in report['events']))
        self.assertFalse(report['automatic_promotion_allowed'])

    def test_cli_writes_once_and_never_modifies_source(self):
        import json
        import subprocess
        import sys
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            source, output = Path(directory) / 'input.json', Path(directory) / 'output.json'
            source.write_text(json.dumps({'events': [EvaluationTests().event()]}))
            before = source.read_bytes()
            command = [sys.executable, '-m', 'multisport.experiments.runner', '--input', str(source), '--output', str(output)]
            first = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(first.returncode, 0, first.stderr)
            saved = output.read_bytes()
            self.assertEqual(json.loads(saved)['research_events'], 1)
            second = subprocess.run(command, capture_output=True, text=True)
            self.assertNotEqual(second.returncode, 0)
            self.assertEqual(saved, output.read_bytes())
            self.assertEqual(before, source.read_bytes())

    def test_no_market_odds_or_cross_fixture_inputs(self):
        events = self.events()
        for event in events:
            event['manifest']['odds_used_in_model'] = True
        report = run({'events': events})
        self.assertEqual(report['blocked_events'], 5)
        e = self.events()[2]
        e['inputs']['scenarios'][0]['teams'][0]['team'] = 'OTHER'
        self.assertEqual(run({'events': [e]})['blocked_events'], 1)



if __name__ == '__main__':
    unittest.main()
