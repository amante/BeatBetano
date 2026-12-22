import json
import sys
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from prospective_tracking_670 import (VERSION, EVENTS, collect, issue, load_cohort,
    load_outcomes, metrics, seal, summarize)
from nba.pulso_publication import build
from plus20_trajectory import _clock_seconds, parse_game


def date(days=0,hours=0):
    return (datetime(2026,10,20,tzinfo=timezone.utc)+timedelta(days=days,hours=hours)).isoformat()


def fixture(gid="1",day=0):
    return {"game_id":gid,"tipoff_utc":date(day,20),"home_team":"BOS","away_team":"NYK",
            "elo_p_home":.55,"challenger_p_home":.65,"hybrid_p_home":.6}


def packet(run, at, joint=False):
    f=fixture()
    snapshot=seal({"created_at_utc":date(0,10),"predictions":[f]})
    pub=build(snapshot,run)
    if joint:
        p={"home_ml":.55,"away_ml":.45,"home_plus20":.4,"away_plus20":.3,"either_plus20":.6,
           "both_plus20":.1,"home_ml_and_home_plus20":.3,"away_ml_and_away_plus20":.2}
        j={"method":"synthetic_max_entropy_joint_score_path_669_v1","status":"synthetic_research_only",
           "calibrated":False,"production_approved":False,"no_odds_input":True,"model_probability_input":False,
           "includes_overtime":True,"input_snapshot_at_utc":date(0,10),"computed_at_utc":date(0,11),
           "game_id":"1","tipoff_utc":f["tipoff_utc"],"probabilities":p}
        pub["predictions"][0]["joint_score_research"]=j
        pub["probability_traces"]["1"]["joint_score_research"]=j
    pub["tracking_issue_670"]=issue(snapshot,pub,at)
    return snapshot,pub


class TrackingTests(unittest.TestCase):
    def test_first_issue_not_later_more_complete(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            p=root/"predictions";t=root/"traces";p.mkdir();t.mkdir()
            for run,at,has_joint in (("3",date(0,15),True),("2",date(0,12),False),
                                     ("4",date(0,21),True)):
                s,b=packet(run,at,has_joint)
                (p/f"run-{run}.json").write_text(json.dumps(s))
                (t/f"run-{run}.json").write_text(json.dumps(b))
            (t/"run-1.json").write_text("{}")
            cohort,d=load_cohort(p,t,date(2))
            self.assertEqual(cohort["1"]["run_id"],"2")
            self.assertIsNone(cohort["1"]["joint"])
            self.assertEqual(d["legacy_archives_excluded"],1)
            self.assertEqual(d["repeat_issues_excluded"],1)
            self.assertFalse(d["rejected"])

    def test_reject_corrupt_seal_and_late_issue(self):
        s,p=packet("1",date(0,21),True)
        self.assertEqual(p["tracking_issue_670"]["games"],[])
        with TemporaryDirectory() as folder:
            root=Path(folder);p["tracking_issue_670"]["games"]=[{"fabricated":True}]
            (root/"run-1.json").write_text(json.dumps(p))
            cohort,d=load_cohort(root,root,date(2))
            self.assertEqual(cohort,{})
            self.assertEqual(len(d["rejected"]),1)

    def test_metrics_endpoints_and_empty(self):
        self.assertEqual(metrics([])["n"],0)
        r=metrics([(1.,0),(0.,1),(.5,1)])
        self.assertAlmostEqual(r["brier"],.75)
        self.assertEqual(r["reliability_bins"][-1]["n"],1)
        self.assertEqual(r["reliability_bins"][0]["n"],1)
        self.assertGreater(r["log_loss"],9)

    def test_paired_and_joint_plus20_outcomes(self):
        _,p=packet("1",date(0,15),True)
        r=p["tracking_issue_670"]["games"][0]
        r["run_id"]="1"
        final={**fixture(),"season":2027,"home_points":101,"away_points":100,"observed_at_utc":date(1)}
        path={**final,"home_plus20":False,"away_plus20":True,"observed_at_utc":date(1,2)}
        out=summarize({"1":r},{"1":final},{"1":path},set(),date(2),{})
        self.assertEqual(out["settled_games"],1)
        self.assertEqual(out["overall"]["joint_vs_base"]["paired_games"],1)
        self.assertEqual(out["plus20"]["away_plus20"]["observed_rate"],1)
        self.assertEqual(out["plus20"]["away_ml_and_away_plus20"]["observed_rate"],0)
        self.assertEqual(out["overall"]["calibration_replay"]["base"]["raw"]["n"],0)
        self.assertFalse(out["production_approved"])
        no_path=summarize({"1":r},{"1":final},{},set(),date(2),{})
        self.assertEqual(no_path["verified_plus20_games"],0)
        self.assertIsNone(no_path["plus20"]["away_plus20"]["brier"])

    def test_recalibration_does_not_use_late_outcomes(self):
        cohort={};results={}
        for i in range(102):
            f=fixture(str(i),i)
            cohort[str(i)]={**f,"base":.6,"sporting":.61,"joint":None,"sporting_stages":[],
                            "issue_at_utc":date(i,10)}
            results[str(i)]={**f,"season":2027,"home_points":105,"away_points":99,
                             "observed_at_utc":date(i+1)}
        results["0"]["observed_at_utc"]=date(101,12)
        out=summarize(cohort,results,{},set(),date(105),{})
        self.assertIsNone(out["games"][100]["base_calibrated_replay"])
        self.assertGreater(out["games"][101]["base_calibrated_replay"],.6)
        self.assertEqual(out["overall"]["calibration_replay"]["base"]["raw"]["n"],1)

    def test_conflicting_results_are_excluded(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            a={**fixture(),"season":2027,"home_points":110,"away_points":95,"observed_at_utc":date(1)}
            b={**a,"home_points":111}
            for i,row in enumerate((a,b)):
                data=seal({"kind":VERSION,"observed_at_utc":date(2),"outcomes":[row],"paths":[]})
                (root/f"run-{i}.json").write_text(json.dumps(data))
            results,paths,conflicts=load_outcomes(root,date(3))
            self.assertEqual(results,{})
            self.assertEqual(conflicts,{"1"})

    def test_capture_uses_scoreboard_and_rejects_path_wrong_score(self):
        _,p=packet("1",date(0,15),True)
        r=p["tracking_issue_670"]["games"][0]
        final={**fixture(),"season":2027,"home_points":105,"away_points":99}
        fake=lambda row,game:[{**row,"play_by_play_status":"verified_against_settled_score",
                               "final_score":{"home":106,"away":99}}]
        with patch("prospective_tracking_670.clock",return_value=date(1,1)):
            captured=collect({"1":r},{},{},set(),date(1),lambda d,t:{"completed_games":[final]},fake)
        self.assertEqual(len(captured["outcomes"]),1)
        self.assertEqual(captured["paths"],[])
        self.assertTrue(captured["errors"])

    def test_strict_path_disallows_missing_periods_and_score_jumps(self):
        self.assertEqual(_clock_seconds("0.0"),0)
        fixture_row=fixture()
        payload={"header":{"competitions":[{"id":"1","competitors":[{"homeAway":"home","score":"5"},{"homeAway":"away","score":"0"}]}]},
                 "plays":[{"period":{"number":p},"clock":{"displayValue":"0.0"},"homeScore":5 if p>=2 else 0,"awayScore":0} for p in range(1,5)]}
        with self.assertRaisesRegex(ValueError,"discontinuous"):
            parse_game(payload,fixture_row,1,"abc",date(1),strict=True)
        payload["plays"].pop(2)
        with self.assertRaisesRegex(ValueError,"period_coverage"):
            parse_game(payload,fixture_row,1,"abc",date(1),strict=True)


if __name__=="__main__":unittest.main()
