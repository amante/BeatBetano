import tempfile
import unittest
from pathlib import Path
from nhl import integrated_validation_663 as v

DAY = "2026-12-21"
START = "2026-12-22T02:00:00Z"
ISSUED = "2026-12-22T00:30:00Z"
CAPTURE = "2026-12-22T00:29:00Z"
GID = "2026020588"
ML = {"home": .55, "away": .45}
RT = {"home": .4, "draw": .3, "away": .3}


def fixture(weights=(1,)):
    g = {"game_id": GID, "home": "UTA", "away": "VAN", "start_utc": START,
         "captured_at_utc": CAPTURE, "source_cutoff_exclusive": DAY,
         "odds_used": False, "model_version": "v12", "personnel_integrity_660": {"UTA": {}},
         "scenarios": [{"scenario_weight": w, "markets": {"illustrative_ml": ML, "regulation": RT}}
                       for w in weights]}
    i = {"run_id": "1", "date": DAY, "forecast_completed_at_utc": CAPTURE, "games": [g],
         "official": False, "odds_used": False, "calibrated": False, "public_base_replaced": False}
    pg = {**g, "ml": ML, "rt": RT, "status": "experimental_forecast", "model": "outcome-only-206-rest-context-v1"}
    slate = {"date": DAY, "run_id": "1", "odds_used": False, "official": False, "games": [pg]}
    return i, {"run_id": "1", "date": DAY, "slate": slate, "slate_sha256": v.digest(slate)}


class ValidationTest(unittest.TestCase):
    def test_weighted_and_zero_ignored(self):
        i, p = fixture((1, 0))
        i["games"][0]["scenarios"][1].pop("markets")
        p["slate_sha256"] = v.digest(p["slate"])
        g = v.freeze(i, p, ISSUED, "sha")["games"][0]
        self.assertEqual(set(g["models"]), {"integrated", "public_206"})
        self.assertAlmostEqual(g["models"]["integrated"]["ml"]["home"], .55)

    def test_missing_weights_no_renormalization(self):
        for weights in ((None, None), (.6, .2), (True,), (-1, 2)):
            i, p = fixture(weights)
            g = v.freeze(i, p, ISSUED, "sha")["games"][0]
            self.assertNotIn("integrated", g["models"])
            self.assertIn("public_206", g["models"])

    def test_invalid_probabilities(self):
        self.assertIsNone(v.probabilities({"home": .9, "away": .1}, RT))
        self.assertIsNone(v.probabilities({"home": .5, "away": .6}, RT))
        self.assertIsNone(v.probabilities({"home": float("nan"), "away": .5}, RT))

    def test_late_and_public_hash(self):
        i, p = fixture()
        self.assertEqual(v.freeze(i, p, START, "sha")["games"], [])
        p["slate_sha256"] = "tampered"
        self.assertNotIn("public_206", v.freeze(i, p, ISSUED, "sha")["games"][0]["models"])

    def test_same_run(self):
        i, p = fixture()
        p["run_id"] = "2"
        self.assertNotIn("public_206", v.freeze(i, p, ISSUED, "sha")["games"][0]["models"])

    def test_public_only_in_coverage(self):
        i, p = fixture()
        i["games"] = []
        g = v.freeze(i, p, ISSUED, "sha")["games"][0]
        self.assertEqual(set(g["models"]), {"public_206"})
        self.assertEqual(g["missing"]["integrated"], "integrated_fixture_unavailable")

    def test_immutable(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory)/"file.json"
            v.write_once(p, {"x": 1})
            v.write_once(p, {"x": 1})
            with self.assertRaises(ValueError):
                v.write_once(p, {"x": 2})
            p.write_text('{"payload":{"x":2},"sha256":"invalid"}')
            with self.assertRaises(ValueError):
                v.verified(p)

    def test_official_outcome(self):
        i, p = fixture()
        g = v.freeze(i, p, ISSUED, "sha")["games"][0]
        raw = {"id": int(GID), "gameType": 2, "gameState": "OFF", "season": 20262027,
               "startTimeUTC": START, "homeTeam": {"abbrev": "UTA", "score": 4},
               "awayTeam": {"abbrev": "VAN", "score": 3}, "gameOutcome": {"lastPeriodType": "OT"}}
        received = "2026-12-22T06:00:00Z"
        for stage in ("SO", "OT", "REG"):
            raw["gameOutcome"]["lastPeriodType"] = stage
            o = v.official_outcome(g, raw, received, "source", "sha")
            self.assertEqual(o["ml"], "home")
            self.assertEqual(o["rt"], "home" if stage == "REG" else "draw")
        raw["gameState"] = "LIVE"
        self.assertIsNone(v.official_outcome(g, raw, received, "source", "sha"))
        raw["gameState"] = "OFF"
        raw["homeTeam"]["abbrev"] = "NYR"
        self.assertIsNone(v.official_outcome(g, raw, received, "source", "sha"))

    def test_first_snapshot_fixed_and_paired_gate(self):
        i, p = fixture((None,))
        early = v.freeze(i, p, ISSUED, "sha")
        i, p = fixture()
        late = v.freeze(i, p, "2026-12-22T01:00:00Z", "sha")
        first = v.first_forecasts([late, early])
        self.assertNotIn("integrated", first[GID]["models"])
        g = first[GID]
        o = {**g, "ml": "home", "rt": "draw", "season": "20262027", "settled_at_utc": "2026-12-22T06:00:00Z"}
        result = v.evaluate(first, {GID: o})
        pair = result["pairs"]["public_206__vs__integrated"]
        self.assertEqual(pair["n"], 0)
        self.assertEqual(pair["verdict"], "experiment_insufficient_evidence")
        result = v.evaluate({GID: late["games"][0]}, {GID: o})
        self.assertEqual(result["pairs"]["public_206__vs__integrated"]["n"], 1)
        self.assertEqual(result["pairs"]["public_206__vs__integrated"]["metrics"]["ml"]["brier"]["delta"], 0)

    def test_challenger_cohort_version_and_same_capture(self):
        i,p=fixture()
        old=v.freeze(i,p,ISSUED,"sha")
        i["challenger_664"]={"model_version":v.CHALLENGER_VERSION,"official":False,"calibrated":False,"odds_used":False}
        i["games"][0]["scenarios"][0]["challenger_664"]={
            "model_version":v.CHALLENGER_VERSION,"status":"experimental_conditional",
            "official":False,"calibrated":False,"odds_used":False,
            "captured_at_utc":CAPTURE,"markets":{"illustrative_ml":ML,"regulation":RT}}
        p["slate_sha256"]=v.digest(p["slate"])
        new=v.freeze(i,p,ISSUED,"sha")
        self.assertIn(v.CHALLENGER,new["games"][0]["models"])
        g=new["games"][0]
        o={**g,"ml":"home","rt":"draw","season":"20262027","stage":"OT","home_score":3,"away_score":2,
           "settled_at_utc":"2026-12-22T06:00:00Z"}
        r=v.head_to_head([old,new],{GID:o})
        self.assertEqual(r["frozen"],1)
        self.assertEqual(r["comparison"]["n"],1)
        self.assertEqual(r["daily"][DAY]["paired_settled"],1)
        self.assertAlmostEqual(r["daily"][DAY]["paired_base"]["ml"]["brier"],.45**2)
        self.assertEqual(v.head_to_head([old],{GID:o})["frozen"],0)
        i["games"][0]["scenarios"][0]["scenario_weight"]=None
        p["slate_sha256"]=v.digest(p["slate"])
        missing=v.freeze(i,p,ISSUED,"sha")
        self.assertEqual(v.head_to_head([missing,new],{GID:o})["comparison"]["n"],0)

    def test_walk_forward_excludes_unavailable_results(self):
        i, p = fixture()
        g = v.freeze(i, p, ISSUED, "sha")["games"][0]
        prior = {**g, "date": "2026-12-20"}
        o = {"ml": "home", "settled_at_utc": "2026-12-22T01:00:00Z"}
        target = (g, o)
        self.assertEqual(v.calibrate([(prior, o)]*100+[target], "integrated", "ml")["n"], 0)
        earlier = {**o, "settled_at_utc": "2026-12-21T06:00:00Z"}
        self.assertEqual(v.calibrate([(prior, earlier)]*100+[target], "integrated", "ml")["n"], 1)


if __name__ == "__main__":
    unittest.main()
