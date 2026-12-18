import unittest
from nhl.goalie_starter_validation import predict, evaluate

class StarterValidationTests(unittest.TestCase):
    def row(self):
        return {"game_id":1,"team":"BOS","start_utc":"2026-12-18T23:00:00Z",
                "captured_at_utc":"2026-12-18T18:00:00Z","candidate_pool_complete":True,
                "actual_starter_id":2,"label_observed_at_utc":"2026-12-19T03:00:00Z",
                "candidates":[dict(player_id=i,season_starts=10,recent_starts=r,rest_hours=h,
                 availability="available",observed_at_utc="2026-12-18T17:00:00Z") for i,r,h in [(1,1,12),(2,4,72)]]}
    def test_rotation(self):
        row=self.row()
        self.assertGreater(predict(row)["2"],.5)
        self.assertAlmostEqual(sum(predict(row).values()),1)
        self.assertLess(evaluate([row])["metrics"]["challenger"]["brier"],evaluate([row])["metrics"]["baseline"]["brier"])
    def test_availability(self):
        row=self.row()
        row["candidates"][0]["availability"]="out"
        self.assertEqual(predict(row),{"1":0,"2":1})
        row["candidate_pool_complete"]=False
        self.assertIsNone(predict(row))
    def test_leakage(self):
        row=self.row()
        row["candidates"][0]["observed_at_utc"]=row["start_utc"]
        with self.assertRaises(ValueError): predict(row)
