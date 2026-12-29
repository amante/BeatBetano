import tempfile
from pathlib import Path
from datetime import datetime
import unittest
from soccer.prospective_689 import (VERSION,seal,identify,create_capture,report,key,save_once)
from soccer.prospective_687 import seal as old_seal,VERSION as OLD_VERSION
from soccer.transition_689 import arrival_prior,effects_for
from soccer.identity_688 import effects,replace_effects

def dt(s):return datetime.fromisoformat(s+"+00:00")
NOW=dt("2027-01-01T15:00:00");LATER=dt("2027-01-01T22:00:00")

def model(names):
    return {"teams":{n:i for i,n in enumerate(names)},"coefficients":[0,0]+[0.1]*len(names)+[0.2]*len(names),"trained_through":"2026-05-30"}

def bundle():
    return seal({"version":VERSION,"odds_used":False,"automatic_promotion":False,"created_at_utc":"2026-12-29T00:00:00Z",
                 "models":{s:{"model":model(names),"temperature":1.1,"training_sha256":"sample","last_season_teams":names}
                           for s,names in {"por.1":["SL Benfica","Sporting Clube de Portugal","Casa Pia AC","FC Famalicão"],
                                           "eng.1":["Alpha FC","Bravo FC"],"eng.2":["Hull City AFC","Bravo FC"]}.items()}})

def fixture():
    return {"id":"1","source_event_id":"1","sport":"soccer","competition_id":"por.1","home":"Benfica","away":"Sporting CP",
            "start_utc":"2027-01-01T16:00:00Z","observed_at_utc":"2027-01-01T14:00:00Z","completed":False,"status":"STATUS_SCHEDULED"}

def final():
    return {**fixture(),"completed":True,"status":"STATUS_FULL_TIME","home_score":"2","away_score":"2",
            "observed_at_utc":"2027-01-01T21:00:00Z"}

class NextCohortTests(unittest.TestCase):
    def test_normalized_clubs_and_withheld_cross_division(self):
        b=bundle()
        self.assertEqual(identify("por.1","Benfica",b)[0],"SL Benfica")
        self.assertEqual(identify("por.1","Sporting CP",b)[0],"Sporting Clube de Portugal")
        self.assertEqual(identify("por.1","Casa Pia",b)[0],"Casa Pia AC")
        self.assertEqual(identify("por.1","FC Famalicao",b)[0],"FC Famalicão")
        self.assertEqual(identify("eng.1","Hull City",b),(None,"cross_division_unvalidated"))
        self.assertEqual(identify("eng.2","Lincoln City",b),(None,"team_mapping_unverified"))
        with tempfile.TemporaryDirectory() as d:
            cap,status=create_capture(fixture(),b,d,NOW,legacy_root=d)
            self.assertEqual(status,"captured")
            self.assertFalse(cap["transition_model_enabled"])
            self.assertIsNone(cap["probabilities"]["official_base"])

    def test_separate_legacy_snapshot_and_common_cohort(self):
        b=bundle()
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);legacy=root/"legacy";new=root/"new";g=fixture()
            old=old_seal({"version":OLD_VERSION,"odds_used":False,"automatic_promotion":False,
                "competition_id":"por.1","event_id":"1","participants":["Benfica","Sporting CP"],
                "start_utc":g["start_utc"],"issued_at_utc":"2027-01-01T14:15:00Z",
                "probabilities":{"experimental":[.35,.3,.35]}})
            old_path=legacy/"forecasts"/(key("por.1","1")+".json")
            save_once(old_path,old);before=old_path.read_bytes()
            cap,status=create_capture(g,b,root/"archive",NOW,legacy_root=legacy)
            self.assertEqual(status,"captured")
            self.assertEqual(cap["legacy_snapshot_sha256"],old["sha256"])
            save_once(new/"model.json",b);save_once(new/"forecasts"/(key("por.1","1")+".json"),cap)
            r=report(new,[final()],LATER,{})
            self.assertEqual(r["global"]["paired"]["legacy_687"]["n"],1)
            self.assertEqual(r["global"]["settlements"],{"settled":1})
            self.assertEqual(old_path.read_bytes(),before)
            self.assertEqual(report(new,[],LATER,{})["global"]["settlements"],{"settled":1})

    def test_no_late_emission(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(create_capture(fixture(),bundle(),d,NOW,clock=lambda:LATER,legacy_root=d)[1],"started_during_prediction")

    def test_arrival_prior_not_using_current_destination(self):
        teams=[str(i) for i in range(4)]
        models={("eng.2",2021):model(teams),("eng.1",2021):model(["X"]),("eng.1",2022):model(teams)}
        p=arrival_prior(models,"eng.2","eng.1",2023)
        self.assertEqual(p["n"],4);self.assertEqual(p["latest_destination_year"],2022)
        self.assertAlmostEqual(p["attack"],.4/12)
        models["eng.1",2023]=model(["Y"])
        self.assertEqual(p,arrival_prior(models,"eng.2","eng.1",2023))
        self.assertIsNone(arrival_prior(models,"eng.2","eng.1",2022))
        b=model(["X","Y"]);change=effects_for("arrival_prior",b,["Y","Z"],p)
        self.assertEqual(effects(replace_effects(b,change),"X"),effects(b,"X"))
        self.assertAlmostEqual(change["Z"][0],p["attack"])
        self.assertEqual(effects_for("neutral",b,["Y"],p),{"Y":(0.,0.)})

if __name__=="__main__":unittest.main()
