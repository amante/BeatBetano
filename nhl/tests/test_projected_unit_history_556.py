import unittest

from nhl.projected_unit_history_556 import build


class ProjectedUnitHistoryTests(unittest.TestCase):
    def setUp(self):
        self.rotowire = {
            "kind": "nhl_rotowire_reconciled_pregame_v475",
            "official": False, "probabilities_modified": False,
            "games": [{
                "game_id": "2026020001", "away": "AAA", "home": "BBB",
                "start_utc": "2026-12-04T23:00:00Z",
                "source": {"captured_at_utc": "2026-12-04T18:00:00Z"},
                "teams": {
                    "AAA": {"status": "observed", "players": [
                        {"player_id": 1, "name": "A", "resolved_name": "A", "position_group": "forward", "projected_line_number": 1},
                        {"player_id": 2, "name": "B", "resolved_name": "B", "position_group": "forward", "projected_line_number": 1},
                        {"player_id": 3, "name": "C", "resolved_name": "C", "position_group": "forward", "projected_line_number": 1},
                        {"player_id": 4, "name": "D", "resolved_name": "D", "position_group": "defense", "projected_pair_number": 1},
                        {"player_id": 5, "name": "E", "resolved_name": "E", "position_group": "defense", "projected_pair_number": 1},
                        {"player_id": 6, "name": "F", "resolved_name": "F", "position_group": "defense", "projected_pair_number": 1},
                    ]},
                    "BBB": {"status": "unavailable", "players": []},
                },
            }],
        }
        self.history = {
            "kind": "nhl_gamecenter_opponent_style_source_audit_v1",
            "created_at_utc": "2026-12-04T17:00:00Z",
            "line_pair_history": {"same_day_outcomes_excluded": True},
            "games": [
                {"game_id": "past", "date": "2026-12-03", "away": "AAA", "home": "CCC",
                 "unit_deployment": {"status": "measured", "units": [
                     {"team_side": "away", "unit_type": "forward_trio", "player_ids": ["1", "2", "3"],
                      "toi_seconds": 1800, "goals_for": 2, "goals_against": 1,
                      "shot_attempts_for": 10, "shot_attempts_against": 7},
                     {"team_side": "away", "unit_type": "defensive_pair", "player_ids": ["4", "5"],
                      "toi_seconds": 900, "goals_for": 0, "goals_against": 1,
                      "shot_attempts_for": 3, "shot_attempts_against": 4},
                 ]}},
                {"game_id": "same-day", "date": "2026-12-04", "away": "AAA", "home": "DDD",
                 "unit_deployment": {"status": "measured", "units": [
                     {"team_side": "away", "unit_type": "forward_trio", "player_ids": ["1", "2", "3"],
                      "toi_seconds": 3600, "goals_for": 20, "goals_against": 0},
                 ]}},
            ],
        }

    def test_joins_exact_prior_units_and_excludes_same_day(self):
        result = build(self.rotowire, self.history, "2026-12-04T18:30:00Z")
        game = result["games"][0]
        away = game["teams"]["AAA"]["units"]
        trio = next(row for row in away if row["unit_type"] == "forward_trio")
        pair = next(row for row in away if row["unit_type"] == "defensive_pair")
        incomplete_pair = next(row for row in away if row["unit_number"] == 2)
        self.assertEqual(trio["historical_evidence"]["prior_game_ids"], ["past"])
        self.assertEqual(trio["historical_evidence"]["goals_for"], 2)
        self.assertEqual(pair["historical_evidence"]["toi_seconds"], 900)
        self.assertEqual(incomplete_pair["complete"], False)
        self.assertEqual(result["probability_effect"], False)
        self.assertEqual(game["probability_effect"], False)

    def test_rejects_future_history_capture(self):
        with self.assertRaisesRegex(ValueError, "after forecast cutoff"):
            build(self.rotowire, self.history, "2026-12-04T16:00:00Z")


if __name__ == "__main__":
    unittest.main()
