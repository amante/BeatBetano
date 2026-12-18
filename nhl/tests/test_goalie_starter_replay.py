import unittest
from datetime import datetime, timedelta, timezone

from nhl.goalie_starter_replay import replay


def game(i, starter=1, season=20242025):
    start = datetime(2024, 10, 1, tzinfo=timezone.utc) + timedelta(days=i)
    return {"id": i, "season": season, "gameState": "OFF", "gameType": 2,
            "startTimeUTC": start.isoformat(), "homeTeam": {"abbrev": "BOS"},
            "awayTeam": {"abbrev": "BUF"}, "playerByGameStats": {"homeTeam": {
                "goalies": [{"playerId": starter, "starter": True, "toi": "60:00"},
                            {"playerId": 9, "starter": False, "toi": "00:00"}]}}}


class ReplayTests(unittest.TestCase):
    def test_unseen_starter_and_season_reset(self):
        boxes = [game(i) for i in range(5)] + [game(5, 2), game(6, 3, 20252026)]
        result = replay(reversed(boxes), "BOS")["seasons"]
        self.assertEqual(result["20252026"]["eligible"], 0)
        self.assertEqual(result["20242025"]["missing_starter"], 1)
        self.assertEqual(result["20242025"]["metrics"]["challenger"]["brier"], 2)

    def test_invalid_games(self):
        with self.assertRaises(ValueError):
            replay([game(0), game(0)], "BOS")
        with self.assertRaises(ValueError):
            replay([dict(game(0), gameState="LIVE")], "BOS")
        box = game(0)
        box["playerByGameStats"]["homeTeam"]["goalies"][1]["starter"] = True
        with self.assertRaises(ValueError):
            replay([box], "BOS")
