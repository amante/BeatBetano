import unittest
from datetime import datetime, timedelta, timezone

from nhl.goalie_rest_markets import histories, markets, mixtures, score


class RestMarketsTests(unittest.TestCase):
    def records(self, hours=24):
        start = datetime(2025, 1, 1, tzinfo=timezone.utc)
        for i in range(22):
            pid = str(1 + i % 2)
            yield ((start + timedelta(hours=i * hours), pid, {pid}), i, 3, 3,
                   [dict(playerId=int(pid), shotsAgainst=30, saves=26+i%2)])

    def test_snapshot_excludes_current_outcome(self):
        rows = list(self.records())
        cutoff = rows[19][0][0].date()
        before = histories(rows, cutoff)
        rows[20] = (rows[20][0], 20, 10, 1, [dict(playerId=1, shotsAgainst=30, saves=29)])
        after = histories(rows, cutoff)
        self.assertEqual(set(before), {20, 21})
        self.assertEqual(before[20], after[20])
        self.assertNotEqual(before[21]["rates"], after[21]["rates"])

    def test_gate_and_mixture(self):
        for gap in (24, 30, 48):
            rows = list(self.records(gap))
            team = histories(rows, rows[19][0][0].date())[20]
            self.assertEqual(team["short_only"], team["rest" if gap < 30 else "baseline"])
            self.assertNotEqual(team["rest"], team["baseline"])
            for p in mixtures(team, team).values():
                self.assertAlmostEqual(sum(p), 1)
                result = markets(p, p)
                self.assertAlmostEqual(result["ML"]["home"], .5)
                self.assertAlmostEqual(sum(result["RT"].values()), 1)

    def test_draw_and_binary_scoring(self):
        result = markets([1., 0.], [1., 0.])
        self.assertEqual(score(result["RT"], "draw"), (0., 0.))
        self.assertEqual(score(result["ML"], "away")[0], .25)
