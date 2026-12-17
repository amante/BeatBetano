import unittest

from nhl.pulso_goalie_edge_280 import _canonical_metrics, _walk
from nhl.pulso_historical_edge_281 import EDGE_TRACKING_START, prior_season


class HistoricalEdgeCoverageTests(unittest.TestCase):
    def test_historical_season_cutoff_includes_edge_2021_22(self):
        self.assertEqual(EDGE_TRACKING_START, 2021)
        self.assertEqual(prior_season("2022-11-01"), "20212022")
        self.assertEqual(prior_season("2023-11-01"), "20222023")

    def test_location_code_high_maps_to_high_danger_save_percentage(self):
        payload = {
            "shotLocationSummary": [
                {"locationCode": "all", "savePctg": 0.918919},
                {"locationCode": "high", "savePctg": 0.875389},
                {"locationCode": "mid", "savePctg": 0.879765},
            ],
            "savePctg5v5Details": {
                "savePctg": {"value": 0.9274, "leagueAvg": 0.914319}
            },
            "stats": {
                "goalsAgainstAvg": {"value": 2.32671}
            },
        }
        metrics = _canonical_metrics(_walk(payload))
        self.assertEqual(metrics["save_pct_high_danger"], 0.875389)
        self.assertEqual(metrics["save_pct_5v5"], 0.9274)
        self.assertEqual(metrics["goals_against_average"], 2.32671)


if __name__ == "__main__":
    unittest.main()
