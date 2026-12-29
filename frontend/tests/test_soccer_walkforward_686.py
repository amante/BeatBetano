import copy
import unittest
from unittest.mock import patch

from soccer.walkforward_686 import evaluate,calibrate,fit_calibrator,SOURCES,season_label


def sample():
    rows=[]; reports=[]
    for y in range(2021,2026):
        s=season_label(y)
        reports.append({"competition_id":"eng.1","season":s,"status":"complete_candidate"})
        for i,(h,a) in enumerate((("X","Y"),("Y","X"))):
            rows.append({"competition_id":"eng.1","season":s,"date":f"{y}-08-0{i+1}",
                         "home":h,"away":a,"hg":2,"ag":0})
    return {"sources":reports,"odds_used":False,"model_activated":False},rows


def fake_fit(rows):
    return {"trained_through":max(r["date"] for r in rows)}


def fake_predict(model,home,away,day):
    if day<=model["trained_through"]:
        raise AssertionError("leakage")
    return {"probabilities":[.5,.25,.25],"unknown_teams":[]}


class WalkForwardTests(unittest.TestCase):
    def run_eval(self,manifest,rows):
        with patch.dict(SOURCES,{"eng.1":("en.1",("Test",),2)},clear=True):
            with patch("soccer.walkforward_686.MIN_CALIBRATION",1):
                return evaluate(manifest,rows,fake_fit,fake_predict)

    def test_seed_and_prior_only_calibration(self):
        m,r=sample()
        report,records=self.run_eval(m,r)
        self.assertEqual(report["evaluation"]["development"]["games"],4)
        self.assertEqual(report["evaluation"]["holdout"]["games"],2)
        folds=[f for f in report["folds"] if f["status"]=="evaluated"]
        self.assertEqual([f["calibration_temperature"]["n"] for f in folds],[0,2,4,6])
        self.assertEqual([f["training_games"] for f in folds],[2,4,6,8])
        for f in folds:
            self.assertEqual(sum(b["n"] for b in f["metrics"]["poisson_raw"]["reliability"] if b["class"]=="draw"),2)
        self.assertTrue(all(x["training_through"]<x["result"]["date"] for x in records))
        self.assertFalse(report["model_activated"])

    def test_holdout_labels_cannot_affect_own_forecasts(self):
        m,r=sample()
        _,a=self.run_eval(m,r)
        changed=copy.deepcopy(r)
        for row in changed:
            if row["season"]=="2025-26":
                row["hg"],row["ag"]=0,3
        _,b=self.run_eval(m,changed)
        self.assertEqual([x["probabilities"] for x in a],[x["probabilities"] for x in b])

    def test_missing_season_breaks_contiguous_training(self):
        m,r=sample()
        m["sources"][2]["status"]="incomplete"
        r=[x for x in r if x["season"]!="2023-24"]
        report,_=self.run_eval(m,r)
        self.assertEqual(report["evaluation"]["holdout"]["games"],0)
        self.assertEqual(report["folds"][-1]["status"],"skipped_noncontiguous_training")

    def test_unapproved_results_and_duplicate_blocks_fail(self):
        m,r=sample()
        m["sources"][0]["status"]="incomplete"
        with self.assertRaises(ValueError):
            self.run_eval(m,r)
        m,r=sample()
        r.append(dict(r[0]))
        with self.assertRaises(ValueError):
            self.run_eval(m,r)

    def test_calibration_normalization_and_identity(self):
        self.assertAlmostEqual(sum(calibrate([.5,.3,.2],1.2,.15)),1)
        for a,b in zip(calibrate([.5,.3,.2],1,0),[.5,.3,.2]):
            self.assertAlmostEqual(a,b)
        self.assertEqual(fit_calibrator([],True)["status"],"identity_insufficient_sample")

if __name__=="__main__":unittest.main()
