import unittest
from collections import Counter
from datetime import datetime, timedelta, timezone

from nhl.goalie_rest_holdout import windows


class RestHoldoutTests(unittest.TestCase):
    def setUp(self):
        start = datetime(2025, 10, 1, tzinfo=timezone.utc)
        self.games = [(start + timedelta(days=i), str(i % 2 + 1), {str(i % 2 + 1)})
                      for i in range(82)]
        self.cutoff = self.games[22][0].date()

    def test_league_cutoff_and_pilot_are_distinct(self):
        counts = Counter(k for k, _ in windows(reversed(self.games), self.cutoff))
        self.assertEqual(counts, dict(full=77, after_20=62, holdout=59, under_30h=59))

    def test_unseen_starter_does_not_enter_same_game(self):
        def first():
            return next(p for k, p in windows(self.games, self.cutoff) if k == "holdout")
        reference = first()
        self.games[23] = (self.games[23][0], "3", {"3"})
        self.assertEqual(first()["challenger"], reference["challenger"])
        self.assertNotIn("3", first()["baseline"])
        self.assertEqual(first()["actual"], "3")

    def test_rest_only_and_cap(self):
        games = [(t + timedelta(days=4*i), a, p) for i, (t, a, p) in enumerate(self.games)]
        for name, pair in windows(games, self.cutoff):
            if name == "holdout":
                self.assertAlmostEqual(pair["baseline"]["1"], pair["challenger"]["1"])

    def test_incomplete_season(self):
        with self.assertRaises(ValueError):
            list(windows(self.games[:-1], self.cutoff))
