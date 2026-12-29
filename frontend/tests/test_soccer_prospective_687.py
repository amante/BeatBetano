import tempfile
from pathlib import Path
from datetime import datetime,timezone
import unittest

from soccer.prospective_687 import (VERSION,seal,check,create_capture,settle,durable_settlement,
                                   summarize,resolve,save_once,report,key)

def dt(s):return datetime.fromisoformat(s+"+00:00")
NOW=dt("2027-01-01T15:00:00")
LATER=dt("2027-01-01T22:00:00")

def bundle():
    return seal({"version":VERSION,"odds_used":False,"automatic_promotion":False,
                 "created_at_utc":"2026-12-29T00:00:00Z","models":{"eng.2":{
                     "model":{"teams":{"Alpha FC":0,"Bravo FC":1},"coefficients":[0,0,0,0,0,0],
                              "trained_through":"2026-05-30"},"temperature":1.1,"training_sha256":"sample"}}})

def fixture():
    return {"id":"1","source_event_id":"1","sport":"soccer","competition_id":"eng.2",
            "home":"Alpha","away":"Bravo","start_utc":"2027-01-01T16:00:00Z",
            "observed_at_utc":"2027-01-01T14:00:00Z","completed":False,"status":"STATUS_SCHEDULED"}

def final():
    return {**fixture(),"completed":True,"status":"STATUS_FULL_TIME","home_score":"2","away_score":"2",
            "observed_at_utc":"2027-01-01T21:00:00Z"}

class ProspectiveTests(unittest.TestCase):
    def test_capture_shadow_not_official_and_normalized(self):
        with tempfile.TemporaryDirectory() as d:
            c,status=create_capture(fixture(),bundle(),d,NOW)
            self.assertEqual(status,"captured")
            self.assertIsNone(c["probabilities"]["official_base"])
            self.assertAlmostEqual(sum(c["probabilities"]["experimental"]),1)
            self.assertEqual(check(c),c)
            p=Path(d)/"model.json";save_once(p,bundle())
            with self.assertRaises(FileExistsError):save_once(p,bundle())

    def test_missing_mapping_stale_started_and_future_bundle(self):
        for patch,status in [({"home":"Unknown"},"team_mapping_unverified"),
                 ({"observed_at_utc":"2026-12-31T14:00:00Z"},"stale_or_started"),
                 ({"competition_id":"chi.1"},"historical_source_pending")]:
            c,s=create_capture({**fixture(),**patch},bundle(),".",NOW)
            self.assertIsNone(c);self.assertEqual(s,status)
        self.assertEqual(create_capture(fixture(),bundle(),".",NOW,clock=lambda:LATER)[1],"started_during_prediction")
        b=bundle();b["created_at_utc"]="2027-01-02T00:00:00Z"
        self.assertEqual(create_capture(fixture(),b,".",NOW)[1],"model_not_available_at_capture")
        self.assertIsNone(resolve("Alpha","eng.2",["Alpha","Alpha FC"]))

    def test_regulation_only_and_conflict(self):
        c,_=create_capture(fixture(),bundle(),".",NOW)
        self.assertEqual(settle(c,[final()],LATER),("settled",{"hg":2,"ag":2}))
        self.assertEqual(settle(c,[{**final(),"status":"STATUS_FINAL_PEN"}],LATER)[0],"excluded_nonstandard")
        self.assertEqual(settle(c,[final(),{**final(),"home_score":"3"}],LATER)[0],"conflict")
        self.assertEqual(settle(c,[{**final(),"competition_id":"eng.1"}],LATER)[0],"conflict")
        self.assertEqual(settle(c,[{**final(),"start_utc":"2027-01-01T17:00:00Z"}],LATER)[0],"identity_or_start_changed")
        self.assertEqual(settle(c,[{**final(),"observed_at_utc":"2027-01-01T23:00:00Z"}],LATER)[0],"pending")

    def test_durable_final_and_persistent_conflict(self):
        c,_=create_capture(fixture(),bundle(),".",NOW)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            self.assertEqual(durable_settlement(root,c,[final()],LATER)[0],"settled")
            self.assertEqual(durable_settlement(root,c,[],LATER)[0],"settled")
            self.assertEqual(durable_settlement(root,c,[{**final(),"home_score":"3"}],LATER)[0],"conflict")
            self.assertEqual(durable_settlement(root,c,[final()],LATER)[0],"conflict")

    def test_report_paired_not_official_and_tamper(self):
        b=bundle();c,_=create_capture(fixture(),b,".",NOW)
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);save_once(root/"model.json",b)
            p=root/"forecasts"/(key("eng.2","1")+".json");save_once(p,c)
            r=report(root,[final()],LATER,{})
            self.assertEqual(r["global"]["paired"]["poisson_reference"]["n"],1)
            self.assertEqual(r["global"]["paired"]["official_base"]["n"],0)
            self.assertIsNone(r["global"]["metrics"]["official_base"]["brier_sum"])
            self.assertEqual(r["global"]["settlements"],{"settled":1})
            p.write_text(p.read_text().replace("Alpha","Tampered"))
            r=report(root,[final()],LATER,{})
            self.assertEqual(r["global"]["games"],0)
            self.assertEqual(len(r["errors"]),1)

if __name__=="__main__":unittest.main()
