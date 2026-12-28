import tempfile
import gzip
import io
import json
from urllib.error import HTTPError
from unittest.mock import patch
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

    def test_joint_temperature_coherence(self):
        for t in v.TEMPERATURES:
            q=v.joint_temperature({"ml":ML,"rt":RT},t)
            self.assertIsNotNone(v.probabilities(q["ml"],q["rt"]))
            self.assertGreaterEqual(q["ml"]["home"],q["rt"]["home"])
            self.assertLessEqual(q["ml"]["home"],q["rt"]["home"]+q["rt"]["draw"]+1e-12)
        identity=v.joint_temperature({"ml":ML,"rt":RT},1.0)
        self.assertAlmostEqual(identity["ml"]["home"],ML["home"])
        self.assertAlmostEqual(identity["rt"]["draw"],RT["draw"])

    def test_prospective_four_versions_threshold_and_no_leakage(self):
        import copy
        i,p=fixture()
        i["challenger_664"]={"model_version":v.CHALLENGER_VERSION,"official":False,"calibrated":False,"odds_used":False}
        i["games"][0]["scenarios"][0]["challenger_664"]={
            "model_version":v.CHALLENGER_VERSION,"status":"experimental_conditional",
            "official":False,"calibrated":False,"odds_used":False,"captured_at_utc":CAPTURE,
            "markets":{"illustrative_ml":ML,"regulation":RT}}
        p["slate_sha256"]=v.digest(p["slate"])
        current=v.freeze(i,p,ISSUED,"sha")
        g=current["games"][0]
        history=copy.deepcopy(current)
        history["run_id"]="0"
        history["issued_at_utc"]="2026-12-20T10:00:00Z"
        history["games"]=[]
        observed={}
        for idx in range(100):
            gid=f"202602{idx:04d}"
            h={**copy.deepcopy(g),"game_id":gid,"date":"2026-12-20",
               "start_utc":"2026-12-20T20:00:00Z","issued_at_utc":"2026-12-20T10:00:00Z"}
            history["games"].append(h)
            observed[gid]={**h,"ml":"home","rt":"home","stage":"REG","home_score":3,"away_score":2,
                           "season":"20262027","settled_at_utc":"2026-12-20T23:00:00Z"}
        # Exactly 99 available results: a future-observed outcome cannot help.
        late=copy.deepcopy(observed)
        late["2026020000"]["settled_at_utc"]="2026-12-22T01:00:00Z"
        warm=copy.deepcopy(current)
        v.freeze_calibrated(warm,[history],late)
        self.assertNotIn("public_206_calibrated",warm["games"][0]["models"])
        self.assertEqual(warm["games"][0]["calibration"]["public_206_calibrated"]["training_n"],99)
        # Baseline and challenger each get independent, version-specific frozen fits.
        v.freeze_calibrated(current,[history],observed)
        g=current["games"][0]
        for name in v.FOUR_MODELS:
            self.assertIn(name,g["models"])
        for name in v.CALIBRATED_NAMES.values():
            self.assertEqual(g["calibration"][name]["training_n"],100)
            self.assertEqual(g["calibration"][name]["status"],"fitted_research")
            self.assertIsNotNone(v.probabilities(g["models"][name]["ml"],g["models"][name]["rt"]))
        original=copy.deepcopy(history)
        official={**g,"ml":"home","rt":"draw","stage":"OT","home_score":3,"away_score":2,
                  "season":"20262027","settled_at_utc":"2026-12-22T06:00:00Z"}
        report=v.head_to_head([history,current],{**observed,GID:official})
        self.assertEqual(report["four_way"]["common_n"],1)
        self.assertEqual(report["daily"][DAY]["four_common_n"],1)
        self.assertEqual(history,original)  # replay must never write historical calibrated predictions
        self.assertEqual(report["four_way"]["pairs"]["public_206__vs__public_206_calibrated"]["n"],1)

    def test_calibrator_version_and_duplicate_gate(self):
        import copy
        raw={"ml":ML,"rt":RT}
        g={"game_id":"2026020001","home":"UTA","away":"VAN","date":"2026-12-20",
           "start_utc":"2026-12-20T20:00:00Z","issued_at_utc":"2026-12-20T10:00:00Z",
           "model_version":"old","models":{"public_206":raw,v.CHALLENGER:raw}}
        snap={"run_id":"1","issued_at_utc":g["issued_at_utc"],"games":[g],
              "challenger_version":v.CHALLENGER_VERSION}
        out={g["game_id"]:{**g,"ml":"away","rt":"draw","settled_at_utc":"2026-12-20T23:00:00Z"}}
        target={**g,"date":DAY,"issued_at_utc":ISSUED,"model_version":"new"}
        base=v.fit_prospective([snap,copy.deepcopy(snap)],out,target,"public_206",min_results=2)
        self.assertEqual(base["training_n"],1)
        ch=v.fit_prospective([snap],out,target,v.CHALLENGER,min_results=1)
        self.assertEqual(ch["training_n"],0)
        target["date"]=g["date"]
        self.assertEqual(v.fit_prospective([snap],out,target,"public_206",min_results=1)["training_n"],0)

    def test_walk_forward_excludes_unavailable_results(self):
        i, p = fixture()
        g = v.freeze(i, p, ISSUED, "sha")["games"][0]
        prior = {**g, "date": "2026-12-20"}
        o = {"ml": "home", "settled_at_utc": "2026-12-22T01:00:00Z"}
        target = (g, o)
        self.assertEqual(v.calibrate([(prior, o)]*100+[target], "integrated", "ml")["n"], 0)
        earlier = {**o, "settled_at_utc": "2026-12-21T06:00:00Z"}
        self.assertEqual(v.calibrate([(prior, earlier)]*100+[target], "integrated", "ml")["n"], 1)


class SettlementRecoveryTest(unittest.TestCase):
    received = "2026-12-27T14:00:00Z"

    def setUp(self):
        i, p = fixture()
        self.forecast = v.freeze(i, p, ISSUED, "sha")["games"][0]
        self.forecasts = {GID: self.forecast}
        self.raw = {"id": int(GID), "gameType": 2, "gameState": "OFF",
                    "season": 20262027, "startTimeUTC": START,
                    "homeTeam": {"abbrev": "UTA", "score": 4},
                    "awayTeam": {"abbrev": "VAN", "score": 3},
                    "gameOutcome": {"lastPeriodType": "OT"}}
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name)
        self.archive = self.repo / "ledger"
        self.outcomes = {}
        clock = patch.object(v, "now", return_value=self.received)
        clock.start()
        self.addCleanup(clock.stop)

    def run_settlement(self):
        return v.settle(self.forecasts, self.outcomes, self.archive,
                        "2026-12-27", repo=self.repo)

    def response(self, payload):
        return io.BytesIO(json.dumps(payload).encode())

    def forbidden(self, request):
        return HTTPError(request.full_url, 403, "Forbidden", {}, None)

    def archive_score(self, payload, corrupt=False):
        url = v.NHL_API + "score/" + DAY
        data = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                          ensure_ascii=False).encode()
        core = {"date": DAY, "source_hashes": {url: v.postmortem_digest(payload)}}
        revision = v.postmortem_digest(core)
        relative = Path("reports/nhl/daily") / DAY / "revisions" / revision
        report = {**core, "revision_sha256": revision, "archive_path": str(relative),
                  "generated_at_utc": "2026-12-22T08:00:00Z"}
        public = self.repo / "frontend/data/nhl-postmortems" / (DAY + ".json")
        public.parent.mkdir(parents=True)
        public.write_text(json.dumps(report))
        evidence = self.repo / relative / "evidence" / (v.postmortem_digest(url) + ".json.gz")
        evidence.parent.mkdir(parents=True)
        evidence.write_bytes(gzip.compress(data if not corrupt else b"{}"))
        return evidence

    def test_primary_score_and_immutable_idempotency(self):
        with patch.object(v, "urlopen", return_value=self.response({"games": [self.raw]})) as fetch:
            self.assertEqual(self.run_settlement(), {})
            request = fetch.call_args.args[0]
            self.assertIn("/score/", request.full_url)
            self.assertEqual(request.get_header("User-agent"), "PULSO-NHL-Postmortem/1.0")
            self.assertEqual(fetch.call_count, 1)
        result = self.outcomes[GID]
        self.assertEqual((result["ml"], result["rt"]), ("home", "draw"))
        self.assertEqual(result["settled_at_utc"], self.received)
        path = self.archive / "outcomes" / f"game-{GID}.json"
        self.assertEqual(v.verified(path), result)
        original = path.read_bytes()
        with patch.object(v, "urlopen") as fetch:
            self.assertEqual(self.run_settlement(), {})
            fetch.assert_not_called()
        self.assertEqual(path.read_bytes(), original)

    def test_schedule_fallback_after_http_error(self):
        def fetch(request, **kwargs):
            if "/score/" in request.full_url:
                raise self.forbidden(request)
            return self.response({"gameWeek": [{"games": [self.raw]}]})
        with patch.object(v, "urlopen", side_effect=fetch):
            self.assertEqual(self.run_settlement(), {})
        self.assertIn("/schedule/", self.outcomes[GID]["source"])

    def test_boxscore_fallback_and_overtime_descriptor(self):
        self.raw.pop("gameOutcome")
        self.raw["periodDescriptor"] = {"periodType": "SO"}
        def fetch(request, **kwargs):
            if "/score/" in request.full_url:
                return self.response({"games": []})
            if "/schedule/" in request.full_url:
                raise self.forbidden(request)
            return self.response(self.raw)
        with patch.object(v, "urlopen", side_effect=fetch):
            self.assertEqual(self.run_settlement(), {})
        self.assertEqual(self.outcomes[GID]["stage"], "SO")
        self.assertEqual(self.outcomes[GID]["rt"], "draw")

    def test_archive_recovers_verified_raw_evidence_without_backdating(self):
        evidence = self.archive_score({"games": [self.raw]})
        with patch.object(v, "urlopen", side_effect=lambda req, **kw: (_ for _ in ()).throw(self.forbidden(req))) as fetch:
            self.assertEqual(self.run_settlement(), {})
            self.assertEqual(fetch.call_count, 1)
        outcome = self.outcomes[GID]
        self.assertEqual(outcome["source_archive_path"], evidence.relative_to(self.repo).as_posix())
        self.assertEqual(outcome["settled_at_utc"], self.received)

    def test_corrupt_archive_and_all_sources_fail_remain_retryable(self):
        self.archive_score({"games": [self.raw]}, corrupt=True)
        def fetch(request, **kwargs):
            raise self.forbidden(request)
        with patch.object(v, "urlopen", side_effect=fetch):
            errors = self.run_settlement()
        self.assertIn("HTTPError(403)", errors[DAY])
        self.assertIn("unresolved:" + GID, errors[DAY])
        self.assertEqual(self.outcomes, {})
        with patch.object(v, "urlopen", return_value=self.response({"games": [self.raw]})):
            self.assertEqual(self.run_settlement(), {})

    def test_invalid_results_never_settle(self):
        for changes in ({"gameState": "LIVE"}, {"gameType": 3},
                        {"startTimeUTC": "2026-12-22T03:00:00Z"},
                        {"gameOutcome": {}}, {"periodDescriptor": {"periodType": "REG"}},
                        {"homeTeam": {"abbrev": "UTA", "score": 5}}):
            payload = {**self.raw, **changes}
            with self.subTest(changes=changes):
                self.assertIsNone(v.official_outcome(self.forecast, payload, self.received, "source", "hash"))
        late = {**self.forecast, "issued_at_utc": START}
        self.assertIsNone(v.official_outcome(late, self.raw, self.received, "source", "hash"))


if __name__ == "__main__":
    unittest.main()
