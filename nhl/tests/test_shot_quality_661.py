import copy
import unittest
from datetime import date,datetime, timedelta,timezone
from unittest.mock import patch
from nhl.shot_quality_661 import parse,fit,score,matchup,fixture_eligible,PHASES,attach,capture

def label():
    return {"game_id":"2025020001","date":"2025-10-11","home":"BOS","away":"BUF",
            "rt_home_goals":1,"rt_away_goals":0}

def game():
    def e(eid,kind,owner,x,sit,goalie,period="REG"):
        return {"eventId":eid,"typeDescKey":kind,"periodDescriptor":{"periodType":period},
                "homeTeamDefendingSide":"left","situationCode":sit,
                "details":{"eventOwnerTeamId":owner,"xCoord":x,"yCoord":0,"goalieInNetId":goalie}}
    return {"id":2025020001,"gameDate":"2025-10-11","gameState":"OFF","gameType":2,
            "homeTeam":{"id":1,"abbrev":"BOS"},"awayTeam":{"id":2,"abbrev":"BUF"},
            "rosterSpots":[{"playerId":7,"teamId":1,"positionCode":"G"},{"playerId":8,"teamId":2,"positionCode":"G"}],
            "plays":[e(1,"goal",1,85,"1451",8),e(2,"shot-on-goal",2,-60,"1551",7),
                     e(3,"missed-shot",1,55,"1551",None),e(4,"goal",2,-82,"1331",7,"OT"),
                     e(5,"shot-on-goal",1,85,"0561",None)]}

class ShotQualityTests(unittest.TestCase):
    def test_pbp_direction_strength_and_cutoff_label(self):
        rows=parse(game(),label())
        self.assertEqual(len(rows),4)
        self.assertEqual(rows[0]["phase"],"PP")
        self.assertEqual(rows[0]["bin"][1],0)
        self.assertEqual(rows[1]["bin"][1],1)
        self.assertEqual(rows[3]["phase"],"EN")
        self.assertIsNone(rows[2]["goalie_id"])
        self.assertEqual(rows[0]["goalie_id"],8)
    def test_reject_bad_score_and_duplicate_event(self):
        bad=game();bad["plays"][0]["details"]["xCoord"]=None
        with self.assertRaises(ValueError):parse(bad,label())
        bad=game();bad["plays"][1]["eventId"]=1
        with self.assertRaises(ValueError):parse(bad,label())
    def test_chronological_fit_and_baseline_metrics(self):
        events=[]
        for i in range(600):
            close=i<300
            events.append({"phase":"EV","bin":("EV",int(not close),0,5,5),"goal":int(i% (4 if close else 30)==0),"on_target":True})
        predict,base=fit(events)
        self.assertGreater(predict(events[0]),predict(events[-1]))
        held=copy.deepcopy(events)
        metric=score(held,predict,base)
        self.assertLess(metric["model"]["brier"],metric["constant_training_conversion"]["brier"])
        self.assertEqual(sum(r["n"] for r in metric["reliability"]),600)
        self.assertEqual(predict.parameters["phase_counts"]["EV"][0],600)
    def test_goalie_adjustment_once_and_missing_is_neutral(self):
        team={"status":"observed","attack_xg_per_game":dict.fromkeys(PHASES,1.),
              "defense_xg_per_game":dict.fromkeys(PHASES,1.),"goalies":{"9":{"EV":{"shots":100,"goals":5,"on_target_xg":10.}}}}
        r=matchup(team,team,9)
        self.assertAlmostEqual(r["phases"]["EV"]["goalie_factor"],.75)
        self.assertAlmostEqual(r["expected_goals"],len(PHASES)-.25)
        self.assertEqual(r["phases"]["PP"]["goalie_factor"],1.)
        self.assertEqual(r["phases"]["EN"]["goalie_factor"],1.)
        self.assertEqual(matchup(team,team,123)["expected_goals"],len(PHASES))
        self.assertIsNone(matchup({},team,9))
    def test_capture_timestamp_and_chronology(self):
        e={"status":"observed","cutoff_exclusive":"2026-12-21","training_latest_date":"2026-02-01",
           "holdout_earliest_date":"2026-03-01","sources":[{"date":"2026-12-20","retrieved_at_utc":"2026-12-21T18:00:00Z"}]}
        cap=datetime(2026,12,21,18,1,tzinfo=timezone.utc)
        start=datetime(2026,12,21,19,tzinfo=timezone.utc)
        self.assertTrue(fixture_eligible(e,"2026-12-21",cap,start))
        e["sources"][0]["date"]="2026-12-21"
        self.assertFalse(fixture_eligible(e,"2026-12-21",cap,start))
    def test_capture_training_holdout_current_strictly_disjoint(self):
        def row(year,i,day):
            return {"game_id":f"{year}02{i:04d}","date":day.isoformat(),"home":"BOS","away":"BUF",
                    "data_class":"POSTGAME_LABELS_NOT_PREGAME_FEATURES"}
        past=[row(2025,i,date(2025,10,1)+timedelta(days=i)) for i in range(100)]
        current=[row(2026,i,date(2026,12,10)+timedelta(days=i)) for i in range(12)]
        requested=[]
        def fetcher(gid):
            requested.append(gid)
            return {},{"url":f"https://api-web.nhle.com/v1/gamecenter/{gid}/play-by-play","sha256":"a"*64,
                       "retrieved_at_utc":"2026-12-21T18:00:00Z"}
        def parse_stub(payload,label):
            return [{"attack":"BOS" if i%2 else "BUF","defense":"BUF" if i%2 else "BOS","phase":"EV",
                     "bin":("EV",i%2,0,5,5),"goal":int(i%7==0),"on_target":True,"goalie_id":1}
                    for i in range(40)]
        with patch("nhl.shot_quality_661.parse",side_effect=parse_stub),patch("nhl.shot_quality_661.time.sleep"):
            out=capture(past+current,[{"home":"BOS","away":"BUF"}],"2026-12-21",fetcher)
        self.assertEqual(out["status"],"observed")
        self.assertEqual(len(out["training_game_ids"]),48)
        self.assertEqual(len(out["holdout_game_ids"]),16)
        self.assertFalse(set(out["training_game_ids"]) & set(out["holdout_game_ids"]))
        self.assertLess(out["training_latest_date"],out["holdout_earliest_date"])
        self.assertNotIn(current[-1]["game_id"],requested)
        self.assertEqual(out["teams"]["BOS"]["games"],8)
        self.assertEqual(len(requested),len(set(requested)))
    def test_attach_preserves_baseline_and_incomplete_weights(self):
        team={"status":"observed","attack_xg_per_game":{"EV":2.,"PP":.5,"SH":.1,"EA":.1,"EN":.1},
              "defense_xg_per_game":{"EV":2.,"PP":.5,"SH":.1,"EA":.1,"EN":.1},"goalies":{}}
        f={"game_id":"1","home":"BOS","away":"BUF","start_utc":"2026-12-21T19:00:00Z"}
        batch={"date":"2026-12-21","games":[f],"shot_quality_history_661":{"status":"complete","rows":[]}}
        s={"home_goalie":{"id":1},"away_goalie":{"id":2},"scenario_weight":None,"markets":{"sentinel":123}}
        original={"date":"2026-12-21","games":[dict(f,scenarios=[s])]}
        evidence={"status":"observed","cutoff_exclusive":"2026-12-21","training_latest_date":"2026-02-01",
           "holdout_earliest_date":"2026-03-01","sources":[{"date":"2026-12-20","retrieved_at_utc":"2026-12-21T18:00:00Z"}],
           "teams":{"BOS":team,"BUF":team}}
        with patch("nhl.shot_quality_661.capture",return_value=evidence):
            result=attach(batch,original,now=lambda:datetime(2026,12,21,18,1,tzinfo=timezone.utc))
        self.assertEqual(s["markets"],{"sentinel":123})
        self.assertEqual(s["shot_quality_661"]["status"],"experimental_conditional")
        self.assertNotIn("shot_quality_weighted_661",result["games"][0])
        self.assertAlmostEqual(s["shot_quality_661"]["with_goalie"]["expected_goals"]["home"],2.8)

if __name__=="__main__":unittest.main()
