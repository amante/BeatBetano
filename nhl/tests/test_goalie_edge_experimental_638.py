import unittest
from copy import deepcopy
from nhl.goalie_edge_experimental_638 import goalie_factor, index_capture
from nhl.pulso_goalie_edge_280 import _canonical_metrics, _profile_metrics, _walk, season_5v5_metrics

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
                "endpoints": {"current_season": {"five_on_five": {"metadata": meta, "numeric_fields": {"savePctg5v5Details.savePctg.value": .914, "savePctg5v5Details.shots.value": 500}}}},
            },
            {
                "player_id": 8480000, "season": "20262027",
                "metrics": {"save_pct_5v5": .897, "save_pct_high_danger": .830, "goals_against_average": 3.1},
                "endpoints": {"current_season": {"five_on_five": {"metadata": {**meta, "url": meta["url"].replace("8479999", "8480000"), "sha256": "b" * 64}, "numeric_fields": {"savePctg5v5Details.savePctg.value": .897, "savePctg5v5Details.shots.value": 400}}}},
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

    def test_real_schema_ignores_single_game_and_close_rate(self):
        # Shape and values observed in run 50878800848 (Binnington).
        raw = {
            "savePctg5v5Last10": [{"savePctg": .9565}, {"savePctg": 1.0}],
            "savePctg5v5Details": {
                "savePctgClose": {"value": .8667},
                "savePctg": {"value": .8729, "leagueAvg": .902645, "percentile": .0833},
                "shots": {"value": 236},
            },
        }
        for payload in (raw, dict(reversed(list(raw.items())))):
            fields = _walk(payload)
            metrics, _ = _profile_metrics({"five_on_five": {"numeric_fields": fields}})
            self.assertEqual(metrics["save_pct_5v5"], .8729)
            self.assertEqual(metrics["save_pct_5v5_close"], .8667)
            self.assertEqual(metrics["shots_5v5"], 236)
        report, capt = evidence()
        profile = capt["profiles"][0]
        profile["metrics"]["save_pct_5v5"] = .9565  # legacy stale extraction
        profile["endpoints"]["current_season"]["five_on_five"]["numeric_fields"] = _walk(raw)
        joined = index_capture(report, capt)[("2026020001", "BOS", 8479999)]
        self.assertEqual(joined["save_pct_5v5"], .8729)
        self.assertEqual(joined["shots_5v5"], 236)
        self.assertEqual(joined["save_pct_5v5_source_field"], "savePctg5v5Details.savePctg")

    def test_direct_historical_payload_and_endpoint_isolation(self):
        raw = {
            "savePctg5v5Last10": [{"savePctg": .75}],
            "savePctg5v5Details": {
                "savePctg": {"value": .9274, "leagueAvg": .914319},
                "shots": {"value": 300},
            },
        }
        fields = _walk(raw)
        self.assertEqual(_canonical_metrics(fields)["save_pct_5v5"], .9274)
        self.assertEqual(_canonical_metrics(fields)["shots_5v5"], 300)
        metrics, _ = _profile_metrics({"goalie_detail": {"numeric_fields": fields}})
        self.assertIsNone(metrics["save_pct_5v5"])
        self.assertIsNone(metrics["shots_5v5"])

    def test_no_fallback_to_last_game_or_league_average(self):
        fields = {"savePctg5v5Last10[0].savePctg": .95,
                  "savePctg5v5Details.savePctg.leagueAvg": .90,
                  "savePctg5v5Details.savePctgClose.value": .93,
                  "savePctg5v5Details.shots.value": 200}
        self.assertIsNone(season_5v5_metrics(fields)["save_pct_5v5"])
        report, capt = evidence()
        capt["profiles"][0]["endpoints"]["current_season"]["five_on_five"]["numeric_fields"] = fields
        joined = index_capture(report, capt)[("2026020001", "BOS", 8479999)]
        self.assertEqual(joined["status"], "unavailable")

    def test_missing_or_conflicting_exposure_does_not_apply(self):
        for fields in ({"savePctg5v5Details.savePctg.value": .91},
                       {"savePctg5v5Details.savePctg.value": .91,
                        "savePctg5v5Details.savePctg": .95,
                        "savePctg5v5Details.shots.value": 200},
                       {"savePctg5v5Details.savePctg.value": .91,
                        "savePctg5v5Details.shots.value": 0}):
            report, capt = evidence()
            capt["profiles"][0]["endpoints"]["current_season"]["five_on_five"]["numeric_fields"] = fields
            self.assertEqual(index_capture(report, capt)[("2026020001", "BOS", 8479999)]["status"], "unavailable")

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

