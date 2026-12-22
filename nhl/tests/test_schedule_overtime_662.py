import copy
import csv
import unittest
from pathlib import Path
from datetime import date,datetime,timezone
from nhl.schedule_overtime_662 import labels,side,vector,chronological,research,adjust,scenario_result,ot_prior,fixture_features,combined_candidate,CHALLENGER_VERSION
from nhl.rivalry_history_660 import _label

def label(gid,day,h="BOS",a="BUF",hg=3,ag=2,winner="home",so=False):
    return {"game_id":gid,"date":day,"home":h,"away":a,"rt_home_goals":hg,"rt_away_goals":ag,
            "ml_winner":winner,"shootout":so,"data_class":"POSTGAME_LABELS_NOT_PREGAME_FEATURES"}

class Tests(unittest.TestCase):
    def test_prior_starts_no_same_day_leakage(self):
        raw=[label("2026020001","2026-10-01"),label("2026020002","2026-10-02","BUF","BOS"),
             label("2026020003","2026-10-04"),label("2026020004","2026-10-05")]
        rows=labels(raw,"2026-10-05")
        self.assertEqual(len(rows),3)
        sides=[side([r for r in rows if r["day"]<date(2026,10,4)],t,date(2026,10,4),"BOS") for t in ("BOS","BUF")]
        self.assertEqual(sides[0]["rest_days"],1)
        self.assertTrue(sides[0]["three_in_four"])
        self.assertTrue(sides[0]["nominal_host_change"])
        self.assertEqual(vector(*sides)[0],1)
        self.assertEqual(len(chronological(rows)),2)
    def test_duplicate_and_wrong_outcome(self):
        r=label("2026020001","2026-10-01")
        with self.assertRaises(ValueError):labels([r,r],"2026-10-02")
        r["ml_winner"]="away"
        with self.assertRaises(ValueError):labels([r],"2026-10-02")
    def test_supplemented_ot_result_not_lost(self):
        g={"gameType":2,"gameState":"OFF","id":2026020001,"homeTeam":{"abbrev":"BOS","score":3},
           "awayTeam":{"abbrev":"BUF","score":4},"gameOutcome":{"lastPeriodType":"SO"}}
        row=_label(g,"2026-10-03")
        self.assertEqual((row["rt_home_goals"],row["rt_away_goals"],row["ml_winner"],row["shootout"]),(3,3,"away",True))
        self.assertEqual(labels([row],"2026-10-04")[0]["phase"],"SO")
    def test_ot_conditional_probability_mass_and_total_preserved(self):
        rows=labels([label("2026020001","2026-10-01",hg=2,ag=2)],"2026-10-02")
        ot=ot_prior(rows,"BOS","BUF")
        self.assertEqual(ot["games"],1)
        x,y,delta=adjust(3,2,[1,2,0,0,0],[2,2,0,0,0])
        self.assertAlmostEqual(x+y,5);self.assertAlmostEqual(delta,.6)
        r=scenario_result(3,2,[1,0,0,0,0],[.1,0,0,0,0],ot)
        m=r["markets"];self.assertAlmostEqual(m["illustrative_ml"]["home"],m["regulation"]["home"]+m["regulation"]["draw"]*ot["home_given_tie"])
        self.assertAlmostEqual(sum(m["illustrative_ml"].values()),1)
        self.assertNotIn("comeback_after_two_goal_deficit",m)
    def test_source_gate_conflicting_prior_and_late(self):
        rows=labels([label("2026020001","2026-10-01")],"2026-10-02")
        s={"status":"observed_schedule_context","previous_game_id":"2026020001","rest_days_before_game":0,
           "source":{"retrieved_at":"2026-10-02T10:00:00Z","sha256":"a"*64,"url":"https://api-web.nhle.com/v1/club-schedule-season/BOS/20262027"}}
        f={"home":"BOS","away":"BUF","start_utc":"2026-10-02T20:00:00Z","teams":{"BOS":{"schedule":s},"BUF":{"schedule":copy.deepcopy(s)}}}
        f["teams"]["BUF"]["schedule"]["source"]["url"]="https://api-web.nhle.com/v1/club-schedule-season/BUF/20262027"
        now=datetime(2026,10,2,15,tzinfo=timezone.utc)
        self.assertIsNotNone(fixture_features(f,rows,"2026-10-02",now))
        f["teams"]["BUF"]["schedule"]["previous_game_id"]="wrong"
        self.assertIsNone(fixture_features(f,rows,"2026-10-02",now))
    def test_combined_candidate_once_and_fail_closed(self):
        captured=datetime(2026,10,2,15,tzinfo=timezone.utc)
        flags={"status":"experimental_conditional","official":False,"calibrated":False}
        scenario={"goalie_integrity_659":{**flags,"expected_goals":{"home":4,"away":2}},
                  "shot_quality_661":{**flags,"captured_at_utc":captured.isoformat(),
                   "with_goalie":{"expected_goals":{"home":2,"away":4}}}}
        original=copy.deepcopy(scenario)
        v,beta,ot=[1,0,0,0,0],[.2,0,0,0,0],{"home_given_tie":.55}
        c=combined_candidate(scenario,v,beta,ot,captured)
        self.assertEqual(c["model_version"],CHALLENGER_VERSION)
        self.assertEqual(c["goal_rates_before_schedule"],{"home":3,"away":3})
        self.assertEqual(c["markets"],scenario_result(3,3,v,beta,ot)["markets"])
        self.assertEqual(scenario,original)
        scenario.pop("shot_quality_661")
        self.assertEqual(combined_candidate(scenario,v,beta,ot,captured)["status"],"unavailable")

    def test_real_chronological_holdout(self):
        path=Path(__file__).resolve().parents[2]/"reports/nhl/goalie-candidate-2026-11-02/evidence/labels.csv"
        if not path.exists():self.skipTest("repository historical evidence unavailable")
        with path.open() as f:r=list(csv.DictReader(f))
        result,_=research(r,"2026-12-21")
        self.assertEqual(result["status"],"observed")
        self.assertEqual(result["training_seasons"],["2024"])
        self.assertEqual(result["holdout_seasons"],["2025"])
        self.assertGreater(result["holdout_games"],1000)
        self.assertEqual(result["validation"]["rt"]["all"]["n"],result["holdout_games"])
        self.assertEqual(result["validation"]["ml"]["neutral"]["even_ot"]["n"],result["validation"]["ml"]["all"]["team_stage_ot"]["n"])

if __name__=="__main__":unittest.main()
