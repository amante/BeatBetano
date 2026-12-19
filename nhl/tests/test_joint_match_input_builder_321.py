import hashlib
import unittest
from unittest.mock import patch
import nhl.joint_match_input_builder_321 as builder
import nhl.nhlcom_primary_lineup_bridge as lineup_bridge

from nhl import lineup_changes


class LineupDateTests(unittest.TestCase):
    def capture(self, publication, digest=None, captured="2026-12-18T14:01:00Z"):
        raw = f"<p>By NHL.com</p><p>{publication}</p>".encode()
        report = dict(data_kind="source_readiness_only", official_predictions=0,
                      date="2026-12-18", generated_at_utc="2026-12-18T14:00:00Z",
                      games=[dict(game_id="2026020001", home="BOS", away="NYR",
                                  start_utc="2026-12-19T00:00:00Z")])
        observation = dict(source_url=lineup_bridge.NHL_URL, retrieved_at=captured,
                           raw_sha256=digest or hashlib.sha256(raw).hexdigest(),
                           blocks=[{"reported_team_name": "Bruins"}])
        return lineup_bridge.build(
            report, dict(fixture_attested=False, observation=observation),
            dict(rosters=[]), raw, dict(kind=lineup_bridge.ROTOWIRE_KIND,
                                        official=False, probabilities_modified=False, games=[]))

    def test_other_days_are_audit_only(self):
        for day in (17, 19):
            with self.subTest(day=day):
                result = self.capture(f"December {day}, 2026")
                self.assertEqual(result["source"]["publication_date"], f"2026-12-{day}")
                self.assertFalse(result["publication_date_matches"])
                self.assertEqual(result["certainty"], "unavailable")
                self.assertEqual(lineup_bridge.summarize_coverage(result)["unavailable_teams"], 2)
                game, = result["games"]
                self.assertIsNone(game["editorial_source"])
                for team in game["teams"].values():
                    self.assertIsNone(team["lineup_source"])
                    self.assertFalse(any(team["projected"].values()))
                    self.assertFalse(team["projected_skaters_identity_complete"])
                prior = dict(game_id=game["game_id"], teams={t: {"players": [{"player_id": 1}]}
                                                            for t in game["teams"]})
                changes = lineup_changes.build(
                    result, dict(kind="nhl_prior_lineup_reference_v1", games=[prior]),
                    dict(kind="nhl_skater_history_capture_v1"))
                for team in changes["games"][0]["teams"].values():
                    self.assertEqual(team["status"], "blocked")
                    self.assertNotIn("out_of_projection", team)

    def test_same_day_preserves_editorial_provenance(self):
        result = self.capture("December 18, 2026")
        self.assertTrue(result["publication_date_matches"])
        self.assertEqual(result["games"][0]["editorial_source"]["certainty"], "projected")

    def test_invalid_evidence_still_fails(self):
        with self.assertRaisesRegex(ValueError, "publication date"):
            self.capture("unknown")
        with self.assertRaisesRegex(ValueError, "digest"):
            self.capture("December 17, 2026", digest="0" * 64)

    def test_excluded_article_does_not_reopen_started_games(self):
        result = self.capture("December 17, 2026", captured="2026-12-19T00:00:00Z")
        self.assertEqual(result["games"], [])


class BuilderTests(unittest.TestCase):
    def test_out_player_is_removed_from_incoming_lineup_adjustment(self):
        incoming=[{"player_id":1},{"player_id":2}]
        final_lines=[{"unit":"forwards","players":[{"player_id":2},{"player_id":3}]}]
        self.assertEqual(builder.reconcile_incoming_with_modeled_lines(incoming, final_lines),[{"player_id":2}])

    def test_projected_identity_excludes_availability_names(self):
        groups = {"forwards": [[{"name": "Active", "identity_resolved": True, "player_id": 1},
                                {"name": "Unknown", "identity_resolved": False}]],
                  "defense": [[{"name": "Missing ID", "identity_resolved": True}]],
                  "injuries": [{"name": "Injured"}], "scratches": [{"name": "Scratch"}]}
        self.assertEqual(builder.projected_unresolved_names(groups), ["Unknown", "Missing ID"])
        self.assertEqual(builder.projected_unresolved_names({"injuries": groups["injuries"]}), [])

    def test_goalie_identity_uses_position_or_attested_club(self):
        self.assertTrue(builder.is_known_goalie({"position": "G"}, "BOS", [], {}))
        self.assertTrue(builder.is_known_goalie({"player_id": 7}, "BOS", [{"player_id": 7}], {}))
        self.assertTrue(builder.is_known_goalie({"player_id": 7}, "BOS", [], {("7", "BOS"): []}))
        self.assertFalse(builder.is_known_goalie({"player_id": 7}, "BOS", [], {("7", "NYR"): []}))
        self.assertFalse(builder.is_known_goalie({"position": "D"}, "BOS", [], {}))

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
        responses=[({'total':2,'data':[{'playerId':1,'seasonId':20262027},{'playerId':2,'seasonId':20262027}]},{'url':'x','sha256':'a'*64,'retrieved_at_utc':'2026-11-01T00:00:00Z'})]
        with patch.object(builder,'get_json',side_effect=responses) as get:
            rows,sources=builder.stat_rows('skater/summary','20262027','2026-11-03')
        self.assertEqual([r['playerId'] for r in rows],[1,2])
        self.assertEqual(len(sources),1)
        with patch.object(builder,'get_json',side_effect=[({'total':3,'data':[{'playerId':1,'seasonId':20262027},{'playerId':2,'seasonId':20262027}]},responses[0][1]),({'total':3,'data':[]},responses[0][1])]):
            with self.assertRaisesRegex(ValueError,'Incomplete'):
                builder.stat_rows('skater/summary','20262027','2026-11-03')

    def test_nhl_strength_columns_and_short_shifts_use_seconds(self):
        row = builder.normalize_toi(dict(evTimeOnIcePerGame=900, ppTimeOnIcePerGame=45,
                                         shTimeOnIcePerGame=12))
        self.assertEqual(builder.toi(row['evenStrengthTimeOnIcePerGame'], seconds=True), 15)
        self.assertEqual(builder.toi(row['powerPlayTimeOnIcePerGame'], seconds=True), .75)
        self.assertEqual(builder.toi(row['shorthandedTimeOnIcePerGame'], seconds=True), .2)
        self.assertEqual(builder.toi('00:45', seconds=True), .75)

    def test_stats_season_filter_and_mismatched_response(self):
        from urllib.parse import parse_qs, urlsplit
        with patch.object(builder, 'get_json', return_value=({'total':1,'data':[{'seasonId':20252026}]},{})) as get:
            with self.assertRaisesRegex(ValueError,'Wrong NHL Stats season'):
                builder.stat_rows('skater/summary','20262027','2026-12-18')
        query = parse_qs(urlsplit(get.call_args.args[0]).query)
        self.assertEqual(query['cayenneExp'], ['gameTypeId=2 and seasonId<=20262027 and seasonId>=20262027'])


if __name__=='__main__': unittest.main()

class LiveStatsContract(unittest.TestCase):
    def test_live_reports(self):
        import os
        if os.getenv('GITHUB_HEAD_REF') != 'codex/nhl-stats-dated-aggregate' or 'prospective' not in os.getenv('GITHUB_WORKFLOW',''):
            self.skipTest("PR integration check")
        from nhl import special_teams_capture as st
        for resource in ('skater/summary','team/powerplay','goalie/summary','team/summary','skater/timeonice','team/penaltykill','team/penalties'):
            with self.subTest(resource=resource):
                sort='teamId:ASC' if resource.startswith('team/') else 'playerId:ASC'
                rows,src=builder.stat_rows(resource,'20262027','2026-12-18',sort)
                print("LIVE_REPORT",resource,len(rows),len(src),list(rows[0]),flush=True)
                self.assertTrue(rows)
        urls=st.urls("2026-12-17","20262027")
        teams,_=st.parse_counts(*(builder.get_json(urls[k])[0] for k in ('pp','pk')), '20262027')
        print("LIVE_REPORT special",len(teams),flush=True)
        self.assertEqual(len(teams),32)
        from datetime import datetime, timezone
        report=dict(data_kind='source_readiness_only',official_predictions=0,generated_at_utc=datetime.now(timezone.utc).isoformat(),games=[dict(home='BOS',away='NYR')])
        counts,archive=st.collect(report)
        print('LIVE_REPORT verified',counts['effective_day'],list(counts['teams']),flush=True)
