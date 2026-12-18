import unittest
from nhl.goalie_league_replay import schedule, paired_summary, reliability, aggregate


class LeagueTests(unittest.TestCase):
    def rows(self):
        return [dict(game_id=f"{year}02{day*16+i:04}", date=f"{year}-10-{day+1:02}",
                     home=str(2*i), away=str(2*i+1))
                for year in (2024, 2025) for day in range(21) for i in range(16)]

    def test_team_specific_cutoff(self):
        rows = self.rows()
        groups = schedule(reversed(rows))
        self.assertEqual(len(groups), 64)
        self.assertEqual(groups["2024", "0"][-1]["date"], "2024-10-20")
        self.assertEqual(groups["2025", "31"][0]["date"], "2025-10-01")
        with self.assertRaises(ValueError):
            schedule(rows + rows[:1])
        with self.assertRaises(ValueError):
            schedule(rows[:-17])

    def test_weighted_reliability(self):
        def result(n, accuracy):
            return {"metrics": {"baseline": {"reliability": [
                dict(n=n, lower=.7, accuracy=accuracy, confidence=.76)]}}}
        curve = reliability([result(3, 1), result(1, 0)], "baseline")
        self.assertEqual(curve[0]["accuracy"], .75)
        self.assertEqual(curve[0]["n"], 4)

    def test_paired_direction(self):
        by_team = {t: {"baseline": dict(brier=.5, log_loss=.7),
                       "challenger": dict(brier=.25, log_loss=.75)} for t in range(32)}
        stats = paired_summary(by_team)
        self.assertEqual(stats["brier"]["team_bootstrap_95"], [-.25, -.25])
        self.assertEqual(stats["log_loss"]["improved"], 0)
        with self.assertRaises(ValueError):
            aggregate([{"eligible": 14}])
