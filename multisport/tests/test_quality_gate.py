import copy
import tempfile
import unittest
from multisport.quality_gate import assess, market_probabilities, nba_integrity, nfl_integrity
from multisport.contract import validate_report
from multisport.daily_forecasts import publish, latest, _directory

STAMP = '2026-11-06T10:00:00Z'
START = '2026-11-06T20:00:00Z'


def evidence(sport='soccer'):
    data = {
        'required_inputs': {'lineups': 3600},
        'observations': [{'input_id': 'lineups', 'observed_at_utc': STAMP, 'available_at_utc': STAMP,
                          'source_ref': 'https://example.com/fixture/1', 'content_sha256': 'a' * 64}],
        'score_distribution': [{'home_score': 2, 'away_score': 0, 'probability': .5},
                               {'home_score': 1, 'away_score': 1, 'probability': .3},
                               {'home_score': 0, 'away_score': 1, 'probability': .2}],
        'markets': {'ML': {'kind': 'home_win', 'probability': .5}, 'away': {'kind': 'away_win'},
                    'draw': {'kind': 'draw'}, '1X': {'kind': 'home_or_draw', 'probability': .8}},
        'scenario_probabilities': [.45, .55],
    }
    if sport == 'nba':
        data['teams'] = [{'team': t, 'players': [{'player_id': t + str(i), 'minutes': 30} for i in range(8)],
                          'possessions': poss, 'ppp': 1.1, 'points': poss * 1.1} for t, poss in [('A', 99), ('B', 101)]]
        data['combined_possessions'] = 200
    if sport == 'nfl':
        data['teams'] = [{'team': t, 'pass_attempts': 30, 'completions': 20,
                          'players': [{'player_id': t + 'WR', 'targets': 15, 'receptions': 10}]} for t in ('A', 'B')]
    return data


def context():
    return {'source_input_declares_no_odds': True, 'expected_event_ids': ['1'], 'actual_event_ids': ['1']}


def event(sport='soccer'):
    return {'event_id': '1', 'start_utc': START, 'participants': ['A', 'B'], 'quality_evidence': evidence(sport),
            'official_baseline': .5, 'challenger': .55, 'final_probability': None}


class QualityTests(unittest.TestCase):
    def test_evidence_is_not_certification_and_comparison_is_explicit(self):
        result = assess('soccer', event(), STAMP, context())
        self.assertEqual(result['status'], 'ready_for_review')
        self.assertAlmostEqual(result['scenario_sensitivity']['range_pp'], 10)
        self.assertAlmostEqual(result['model_comparison']['difference_pp'], 5)
        self.assertFalse(result['calibration_certified'])
        self.assertFalse(result['selection_approved'])

    def test_missing_is_not_zero_or_approval(self):
        e = event(); e['quality_evidence'] = {}
        result = assess('soccer', e, STAMP, {})
        self.assertEqual(result['status'], 'incomplete')
        self.assertIsNone(result['scenario_sensitivity'])
        self.assertIsNone(result['coverage_expected'])

    def test_coverage_and_inputs_fail_closed(self):
        cases = [('available_at_utc', '2026-11-06T10:01:00Z', 'future_input:lineups'),
                 ('observed_at_utc', '2026-11-06T10:01:00Z', 'future_input:lineups'),
                 ('content_sha256', 'bad', 'input_provenance:lineups')]
        for key, value, reason in cases:
            with self.subTest(key=key):
                e = event(); e['quality_evidence']['observations'][0][key] = value
                r = assess('soccer', e, STAMP, context())
                self.assertIn(reason, r['missing'] + r['contradictions'])
        e = event(); e['quality_evidence']['observations'][0]['available_at_utc'] = '2026-11-05T10:00:00Z'
        self.assertIn('stale_input:lineups', assess('soccer', e, STAMP, context())['missing'])
        c = context(); c['expected_event_ids'].append('2')
        self.assertIn('schedule_coverage_mismatch', assess('soccer', event(), STAMP, c)['contradictions'])
        e = event(); e['quality_evidence']['observations'] *= 2
        self.assertEqual(assess('soccer', e, STAMP, context())['status'], 'contradiction')

    def test_common_distribution_double_chance_totals_spread_and_push(self):
        data = evidence()
        markets = {**data['markets'], 'over2': {'kind': 'over', 'line': 2},
                   'under2': {'kind': 'under', 'line': 2}, 'cover': {'kind': 'home_cover', 'line': -1}}
        result = market_probabilities(data['score_distribution'], markets)
        self.assertAlmostEqual(result['1X']['probability'], .8)
        self.assertAlmostEqual(result['over2']['push_probability'], .8)
        self.assertAlmostEqual(result['under2']['probability'], .2)
        self.assertAlmostEqual(result['cover']['probability'], .5)
        markets['1X']['probability'] = .9
        with self.assertRaisesRegex(ValueError, 'contradicts'):
            market_probabilities(data['score_distribution'], markets)

    def test_invalid_distribution_not_normalized(self):
        data = evidence()
        for value in (float('nan'), True, -.1, 1.2):
            rows = copy.deepcopy(data['score_distribution']); rows[0]['probability'] = value
            with self.assertRaises(ValueError):
                market_probabilities(rows, data['markets'])

    def test_nba_team_specific_possessions_minutes_and_ppp(self):
        e = event('nba'); data = e['quality_evidence']
        self.assertEqual(assess('nba', e, STAMP, context())['status'], 'ready_for_review')
        for field, value in [('points', 130), ('possessions', 100)]:
            changed = copy.deepcopy(data); changed['teams'][0][field] = value
            with self.assertRaises(ValueError): nba_integrity(changed['teams'], 200)
        data['teams'][0]['players'][0]['minutes'] = 29
        with self.assertRaisesRegex(ValueError, '240'): nba_integrity(data['teams'], 200)

    def test_nfl_joint_budgets_and_identity(self):
        e = event('nfl'); data = e['quality_evidence']
        self.assertEqual(assess('nfl', e, STAMP, context())['status'], 'ready_for_review')
        for targets, receptions in [(31, 10), (15, 16), (25, 21), (float('nan'), 5)]:
            changed = copy.deepcopy(data['teams'])
            changed[0]['players'][0].update(targets=targets, receptions=receptions)
            with self.assertRaises(ValueError): nfl_integrity(changed)
        data['teams'][0]['team'] = 'OTHER'
        self.assertIn('sport_projection_team_identity_mismatch', assess('nfl', e, STAMP, context())['contradictions'])

    def test_final_recomputes_gate_and_requires_same_distribution(self):
        e = event(); e.update(final_probability=.5, away_probability=.2, draw_probability=.3,
                             all_inputs_verified=True, independent_validation_passed=True, validation_report_ref='validation.json')
        r = {'sport': 'soccer', 'as_of_utc': STAMP, 'odds_used_in_sport_model': False,
             'events': [e], 'quality_context': context()}
        self.assertEqual(validate_report(r)['verified_probabilities'], 1)
        e['quality_gate'] = {'status': 'ready_for_review'}
        e['quality_evidence']['observations'] = []
        with self.assertRaisesRegex(ValueError, 'data quality gate'): validate_report(r)
        e['quality_evidence'] = evidence(); e.update(final_probability=.6, away_probability=.1)
        with self.assertRaisesRegex(ValueError, 'distribution_mismatch'): validate_report(r)

    def test_publisher_seals_audit_and_preserves_prior_on_contradiction(self):
        raw = {'event_id': '1', 'start_utc': START, 'home_team': 'A', 'away_team': 'B',
               'probabilities': [.5, .3, .2], 'quality_evidence': evidence()}
        source = {'as_of_utc': STAMP, 'odds_used': False, 'expected_event_ids': ['1'], 'events': [raw]}
        with tempfile.TemporaryDirectory() as directory:
            published = publish('soccer', source, directory)
            self.assertEqual(published['quality_summary']['1']['status'], 'ready_for_review')
            original = latest(_directory(directory, 'soccer', '1'))
            self.assertIn('quality_gate', original['events'][0])
            source['as_of_utc'] = '2026-11-06T10:10:00Z'
            raw['quality_evidence']['markets']['ML']['probability'] = .7
            with self.assertRaisesRegex(ValueError, 'contradiction'): publish('soccer', source, directory)
            self.assertEqual(latest(_directory(directory, 'soccer', '1'))['content_sha256'], original['content_sha256'])

    def test_explicit_away_probability_is_not_silently_complemented(self):
        from multisport.sport_adapters import adapt
        s = {'as_of_utc': STAMP, 'events': [{'event_id': '1', 'start_utc': START,
             'home_team': 'A', 'away_team': 'B', 'statistical_p_home': .6, 'statistical_p_away': .6}]}
        with self.assertRaisesRegex(ValueError, 'contradict'): adapt('nhl', s)

    def test_quality_context_cannot_change_at_identical_cutoff(self):
        s = {'as_of_utc': STAMP, 'odds_used': False, 'events': [{'event_id': '1', 'start_utc': START,
             'home_team': 'A', 'away_team': 'B', 'probabilities': [.5, .3, .2]}]}
        with tempfile.TemporaryDirectory() as directory:
            publish('soccer', s, directory)
            s['expected_event_ids'] = ['1']
            with self.assertRaisesRegex(ValueError, 'identical'): publish('soccer', s, directory)

    def test_no_odds_and_missing_forecast_still_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            source = {'as_of_utc': STAMP, 'events': [{'event_id': '1', 'start_utc': START,
                       'home_team': 'A', 'away_team': 'B'}]}
            result = publish('soccer', source, directory)
            self.assertEqual(result['events'][0]['status'], 'no_source_probability')
            self.assertIn('explicit_no_odds_declaration', result['quality_summary']['1']['missing'])


if __name__ == '__main__':
    unittest.main()
