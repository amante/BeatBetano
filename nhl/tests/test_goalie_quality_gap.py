import unittest

from nhl.goalie_quality_gap import classify, prepare, compare


class QualityGapTests(unittest.TestCase):
    def team(self):
        return {"season": {"goals_for_per_game": 3, "goals_against_per_game": 3,
                           "shots_against_per_game": 30},
                "baseline": {"2": .3, "1": .6, "3": .1},
                "short_only": {"1": .5, "2": .4, "3": .1},
                "rest": {"1": .5, "2": .4, "3": .1},
                "rates": {"1": .915, "2": .9, "3": .86},
                "shots": {"1": 500, "2": 200, "3": 100}, "short": True}

    def test_boundaries_and_direction(self):
        t = self.team()
        self.assertEqual(classify(t), ("primary_better", ["1", "2"]))
        t["rates"]["1"] = .88
        self.assertEqual(classify(t)[0], "secondary_better")
        t["shots"]["2"] = 199
        self.assertEqual(classify(t)[0], "unknown")

    def test_pooled_mean_and_third_unchanged(self):
        t = self.team()
        _, pooled, selected = prepare(t)
        self.assertAlmostEqual(pooled["rates"]["1"], .91)
        self.assertEqual(pooled["rates"]["2"], pooled["rates"]["1"])
        self.assertEqual(pooled["rates"]["3"], .86)
        self.assertEqual(t["rates"]["1"], .915)
        self.assertEqual(selected["short_only"], t["short_only"])

    def test_no_activation_across_opponents(self):
        home, away = self.team(), self.team()
        home["short"] = False
        away["rates"]["1"] = .91
        tags, forecasts = compare(home, away)
        self.assertEqual(tags, ("primary_better", "small"))
        self.assertEqual(forecasts["quality"], forecasts["selective_rest"])

    def test_absent_evidence_neutral(self):
        t = self.team()
        t["shots"] = {}
        _, forecasts = compare(t, t)
        self.assertEqual(forecasts["quality"], forecasts["pooled"])
        self.assertEqual(forecasts["quality"], forecasts["selective_rest"])
