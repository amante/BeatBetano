import unittest
from copy import deepcopy
from nhl.goalie_edge_experimental_638 import goalie_factor, index_capture

ASOF = "2026-12-16T17:00:00Z"
START = "2026-12-16T23:00:00Z"


def evidence():
    report = {
        "generated_at_utc": ASOF,
        "games": [{"game_id": "2026020001", "home": "BOS", "away": "NYR", "start_utc": START}],
    }
    meta = {
        "http_status": 200,
        "url": "https://api-web.nhle.com/v1/edge/goalie-5v5-detail/8479999/20262027/2",
        "sha256": "a" * 64,
        "retrieved_at_utc": "2026-12-16T17:01:00Z",
    }
    capture = {
        "kind": "nhl_edge_goalie_observations_280",
        "as_of_utc": ASOF,
        "captured_at_utc": "2026-12-16T17:02:00Z",
        "official_predictions": 0,
        "probability_impact": "none",
        "odds_used": False,
        "calibrated": False,
        "games": [{
            "game_id": "2026020001", "home": "BOS", "away": "NYR",
            "teams": {
                "BOS": [{"player_id": 8479999, "profile_status": "observed", "season": "20262027"}],
                "NYR": [{"player_id": 8480000, "profile_status": "observed", "season": "20262027"}],
            },
        }],
        "profiles": [
            {
                "player_id": 8479999, "season": "20262027",
                "metrics": {"save_pct_5v5": .914, "save_pct_high_danger": .865, "goals_against_average": 2.4},
                "endpoints": {"current_season": {"five_on_five": {"metadata": meta}}},
            },
            {
                "player_id": 8480000, "season": "20262027",
                "metrics": {"save_pct_5v5": .897, "save_pct_high_danger": .830, "goals_against_average": 3.1},
                "endpoints": {"current_season": {"five_on_five": {"metadata": {**meta, "url": meta["url"].replace("8479999", "8480000"), "sha256": "b" * 64}}}},
            },
        ],
    }
    return report, capture


class GoalieEdgeExperimental638Tests(unittest.TestCase):
    def test_source_attested_metrics_join_to_same_fixture_and_goalie(self):
        report, capture = evidence()
        rows = index_capture(report, capture)
        first = rows[("2026020001", "BOS", 8479999)]
        self.assertEqual(first["status"], "observed")
        self.assertEqual(first["save_pct_5v5"], .914)
        self.assertEqual(first["save_pct_high_danger"], .865)
        self.assertEqual(first["goals_against_average"], 2.4)
        self.assertEqual(first["provider"], "NHL EDGE")
        self.assertFalse(first["applied_to_experimental_probability"])

    def test_wrong_source_identity_or_season(self):
        for bad in ("8480000/20262027/2", "8479999/20252026/2"):
            report, capture = evidence()
            meta = capture["profiles"][0]["endpoints"]["current_season"]["five_on_five"]["metadata"]
            meta["url"] = meta["url"].replace("8479999/20262027/2", bad)
            self.assertEqual(index_capture(report, capture)[("2026020001","BOS",8479999)]["status"],"unavailable")

    def test_fixture_or_capture_time_mismatch_is_rejected(self):
        report, capture = evidence()
        broken = deepcopy(capture)
        broken["games"][0]["away"] = "TOR"
        with self.assertRaises(ValueError):
            index_capture(report, broken)
        broken = deepcopy(capture)
        broken["as_of_utc"] = "2026-12-16T16:00:00Z"
        with self.assertRaises(ValueError):
            index_capture(report, broken)

    def test_late_or_unattested_metric_is_blocked_and_does_not_join(self):
        report, capture = evidence()
        capture["profiles"][0]["endpoints"]["current_season"]["five_on_five"]["metadata"]["retrieved_at_utc"] = START
        rows = index_capture(report, capture)
        self.assertEqual(rows[("2026020001", "BOS", 8479999)]["status"], "unavailable")
        self.assertIsNone(rows[("2026020001", "BOS", 8479999)]["save_pct_5v5"])

    def test_edge_five_on_five_changes_only_even_strength_goalie_factor(self):
        baseline = {"save_pct": .900}
        better = {"save_pct": .900, "edge_goalie_metrics": {
            "status": "observed", "save_pct_5v5": .920, "source_url": "nhl-edge",
            "source_sha256": "a" * 64, "retrieved_at_utc": ASOF}}
        overall0, ev0, _ = goalie_factor(baseline, .10)
        overall1, ev1, audit = goalie_factor(better, .10)
        self.assertEqual(overall0, overall1)
        self.assertAlmostEqual(overall1, 1.0)
        self.assertAlmostEqual(ev0, 1.0)
        self.assertAlmostEqual(ev1, .8)
        self.assertEqual(audit["status"], "applied_experimental")
        self.assertFalse(audit["official"])
        self.assertFalse(audit["calibrated"])

    def test_missing_edge_falls_back_without_changing_existing_factor(self):
        goalie = {"save_pct": .905, "edge_goalie_metrics": {"status": "unavailable", "reason": "missing"}}
        overall, ev, audit = goalie_factor(goalie, .10)
        self.assertEqual(overall, ev)
        self.assertAlmostEqual(overall, .95)
        self.assertEqual(audit["status"], "not_applied")


if __name__ == "__main__":
    unittest.main()
