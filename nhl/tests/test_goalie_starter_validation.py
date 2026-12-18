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

    def test_unlisted_actual_is_scored(self):
        import math
        result = evaluate([dict(self.row(), actual_starter_id=3)])
        self.assertEqual(result["missing_starter"], 1)
        self.assertEqual(result["excluded"], 0)
        self.assertEqual(result["metrics"]["baseline"]["brier"], 1.5)
        self.assertAlmostEqual(result["metrics"]["challenger"]["log_loss"], -math.log(1e-15))

    def test_segments_and_wrong_confirmation(self):
        row = dict(self.row(), season="20262027")
        row["candidates"][0]["provider_confirmed"] = True
        result = evaluate([row, dict(self.row(), game_id=2)])
        confirmed = result["by_confirmation"]["confirmed"]["metrics"]["challenger"]
        self.assertEqual(confirmed["brier"], 2)
        self.assertEqual(confirmed["reliability"], [
            {"lower": 0.9, "n": 1, "confidence": 1, "accuracy": 0}])
        self.assertEqual(result["by_confirmation"]["unconfirmed"]["eligible"], 1)
        self.assertEqual(result["by_season"]["20262027"]["eligible"], 1)

    def test_invalid_snapshot_and_label(self):
        row = self.row()
        row["candidates"][0].update(provider_confirmed=True, availability="out")
        self.assertEqual(evaluate([row])["excluded"], 1)
        self.assertIsNone(predict(dict(self.row(), candidate_pool_complete="false")))
        with self.assertRaises(ValueError):
            evaluate([dict(self.row(), actual_starter_id=None)])
        with self.assertRaises(ValueError):
            evaluate([self.row(), dict(self.row(), game_id="1", team="bos")])
