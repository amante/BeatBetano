"""Regression tests for pregame inputs. No network or production snapshots."""
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import Mock
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from official_injury_pdf import CURRENT_INDEX, INDEX, discover, index_reports, official_pdf
from possession_intelligence import build, capture
from sporting_archive import team_observation, official_report_module_state

CUTOFF = "2026-12-21T15:00:00Z"
TIP = "2026-12-22T02:00:00Z"
PDF = "https://official.nba.com/referee/injury/Injury-Report_2026-12-21_08_00AM.pdf"


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = dict(created_at_utc=CUTOFF, content_sha256="test", predictions=[
            dict(game_id="next", home_team="GSW", away_team="BOS", tipoff_utc=TIP)])
        self.history = []
        self.rows = []
        for day in (15, 17, 19):
            game = dict(game_id=str(day), home_team="GS", away_team="BOS",
                        home_points=110, away_points=105, tipoff_utc=f"2026-12-{day}T01:00:00Z")
            self.history.append(game)
            for team, opp, points in (("GSW", "BOS", 110), ("BOS", "GS", 105)):
                self.rows.append(dict(game_id=str(day), team=team, opponent=opp, points=points,
                                      tipoff_utc=game["tipoff_utc"], possessions_estimated=100,
                                      observed_at_utc=f"2026-12-{day}T04:00:00Z"))

    def report(self):
        return build(self.snapshot, self.history, dict(postgame_history_only=True, games=self.rows))

    def test_alias_and_duplicate_do_not_inflate_sample(self):
        self.rows.append(dict(self.rows[0], team="GS"))
        result = self.report()
        self.assertEqual(result["duplicates_removed"], 1)
        self.assertEqual(result["games"]["next"]["teams"]["GSW"]["sample_games"], 3)

    def test_conflicting_observations_rejected(self):
        self.rows.append(dict(self.rows[0], possessions_estimated=98))
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            self.report()

    def test_opponent_mismatch(self):
        self.rows[0]["opponent"] = "DEN"
        with self.assertRaisesRegex(ValueError, "identity"):
            self.report()

    def test_late_and_unknown_sources_exclude_both_sides(self):
        for timestamp in (None, "2026-12-21T16:00:00Z", "2026-12-14T16:00:00Z"):
            self.rows[0]["observed_at_utc"] = timestamp
            result = self.report()
            self.assertIn("15", result["excluded_history"])
            for t in result["games"]["next"]["teams"].values():
                self.assertEqual(t["sample_games"], 2)
                self.assertIsNone(t["offensive_rating"])

    def test_missing_score_and_incomplete_pair(self):
        self.history[0]["home_points"] = None
        self.rows.pop()
        self.assertEqual(set(self.report()["excluded_history"]), {"15", "19"})

    def test_capture_records_time_only_for_final(self):
        session = Mock()
        def team(code, points):
            stats = dict(fga=90, fta=18, offensiveRebounds=8, turnovers=10, points=points)
            return dict(team=dict(abbreviation=code), statistics=[
                dict(name=k, value=v) for k, v in stats.items()])
        item = dict(id="15", status=dict(type=dict(completed=True)))
        session.get.return_value.json.return_value = dict(header=dict(competitions=[item]),
            boxscore=dict(teams=[team("GSW",110), team("BOS",105)]))
        rows = capture(self.history[:1], session=session)["games"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["observed_at_utc"], rows[1]["observed_at_utc"])
        item["status"]["type"]["completed"] = False
        self.assertEqual(capture(self.history[:1], session=session)["games"], [])

    def test_official_domains_and_index_recovery(self):
        html = f'<a href="{PDF}">Report</a>' * 2
        self.assertEqual(len(discover(html)), 1)
        for bad in (PDF.replace("https:", "http:"), PDF.replace(".com/", ".com.evil/")):
            self.assertFalse(official_pdf(bad))
        session = Mock()
        session.get.side_effect = [requests.HTTPError("403"), Mock(text=html)]
        source, rows, errors = index_reports(session, datetime(2026,12,21,15,tzinfo=timezone.utc))
        self.assertEqual((source, rows[0]["url"], errors[0]["index"]), (INDEX, PDF, CURRENT_INDEX))
        self.assertEqual(official_report_module_state(
            {"captured_at_utc":"2026-12-21T03:00:00Z"}, {"error_type":"HTTPError"})["status"], "failed")

    def test_partial_official_coverage_and_late_claim(self):
        claim = dict(url=PDF, reported_at_utc="2026-12-21T13:00:00Z", observed_at_utc=CUTOFF,
                     confidence="official_nba_injury_report_unique_roster_match", status="out")
        team = dict(roster_complete=True, observed_at_utc=CUTOFF, players=[
            dict(player_id="1", player="A", status="out", status_sources=[claim]),
            dict(player_id="2", player="B", status="unknown", status_sources=[])])
        record = dict(ref="test", availability={"games":{"g":{"teams":{"GS":team}}}}, lineups={})
        def read():
            return team_observation([record],"g","GS",TIP,CUTOFF)
        self.assertEqual(read()["official_verified_players"], 1)
        self.assertFalse(read()["official_injury_status_verified"])
        claim["observed_at_utc"] = TIP
        self.assertIsNone(read())
