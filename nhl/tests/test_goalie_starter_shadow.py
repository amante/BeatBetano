import unittest
from nhl.goalie_starter_shadow import candidate_distribution

class StarterShadowTests(unittest.TestCase):
    def test_partial(self):
        c=[{"player_id":1,"games_started_before_cutoff":6},{"player_id":2,"games_started_before_cutoff":2}]
        r=candidate_distribution(c,10)
        self.assertEqual(r["status"],"conditional_on_listed_candidates")
        self.assertEqual(r["weights"],{"1":.75,"2":.25})
        self.assertAlmostEqual(r["unrepresented_historical_share"],.2)
        self.assertEqual(candidate_distribution(c,10,2)["weights"],{"1":0.,"2":1.})
        self.assertEqual(candidate_distribution(c,8)["status"],"complete_historical_share")
        self.assertIsNone(candidate_distribution(c,7)["weights"])
        self.assertIsNone(candidate_distribution(c+c,20)["weights"])
