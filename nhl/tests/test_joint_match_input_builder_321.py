import unittest
from unittest.mock import patch
import nhl.joint_match_input_builder_321 as builder
import nhl.nhlcom_primary_lineup_bridge as lineup_bridge

class BuilderTests(unittest.TestCase):
    def test_expected_missing_lineups_are_labeled_separately_from_other_gaps(self):
        self.assertEqual(builder.blocker_category('BOS lineup evidence incomplete'),'lineup_not_confirmed')
        self.assertEqual(builder.blocker_category('BOS projected lines projections incomplete'),'lineup_not_confirmed')
        self.assertEqual(builder.blocker_category('BOS missing official prior player/TOI stats'),'other_input_unavailable')

    def test_multi_team_history_uses_safe_team_aggregate_fallback(self):
        self.assertTrue(builder.aggregate_fallback_required(False, 18, 1))
        self.assertFalse(builder.aggregate_fallback_required(False, 18, 0))
        self.assertTrue(builder.aggregate_fallback_required(True, 18, 0))

    def test_bridge_coverage_counts_partial_teams_as_present(self):
        report = {"games": [{"teams": {
            "BOS": {"status": "observed", "projected_skaters_identity_coverage": {"resolved": 18}},
            "MTL": {"status": "partial", "projected_skaters_identity_coverage": {"resolved": 15}},
            "NYR": {"status": "unavailable", "projected_skaters_identity_coverage": {"resolved": 0}},
        }}]}
        coverage = lineup_bridge.summarize_coverage(report)
        self.assertEqual(coverage["teams_with_lineup"], 2)
        self.assertEqual(coverage["complete_teams"], 1)
        self.assertEqual(coverage["partial_teams"], 1)
        self.assertEqual(coverage["unavailable_teams"], 1)
        self.assertEqual(coverage["resolved_skaters"], 33)

    def test_season_uses_nhl_season_boundary(self):
        self.assertEqual(builder.season_for('2026-11-03'),'20262027')
        self.assertEqual(builder.season_for('2027-03-01'),'20262027')
        self.assertEqual(builder.season_for('2027-07-01'),'20272028')

    def test_toi_parses_official_clock_and_seconds(self):
        self.assertAlmostEqual(builder.toi('17:30'),17.5)
        self.assertAlmostEqual(builder.toi(1050),17.5)
        with self.assertRaises(ValueError): builder.toi('17:60')

    def test_paginated_stats_requires_exact_total(self):
        responses=[({'total':2,'data':[{'playerId':1},{'playerId':2}]},{'url':'x','sha256':'a'*64,'retrieved_at_utc':'2026-11-01T00:00:00Z'})]
        with patch.object(builder,'get_json',side_effect=responses) as get:
            rows,sources=builder.stat_rows('skater/summary','20262027','2026-11-03')
        self.assertEqual([r['playerId'] for r in rows],[1,2])
        self.assertEqual(len(sources),1)
        with patch.object(builder,'get_json',side_effect=[({'total':3,'data':[{'playerId':1},{'playerId':2}]},responses[0][1]),({'total':3,'data':[]},responses[0][1])]):
            with self.assertRaisesRegex(ValueError,'Incomplete'):
                builder.stat_rows('skater/summary','20262027','2026-11-03')

if __name__=='__main__': unittest.main()
