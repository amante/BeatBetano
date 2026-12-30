import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from nfl_hoy import fixtures,report,elo,utc,MODEL_VERSION

def event(eid,start,state="pre",completed=False):
    return {"id":eid,"date":start,"season":{"type":2},
     "competitions":[{"competitors":[
       {"homeAway":"home","team":{"abbreviation":"KC"}},
       {"homeAway":"away","team":{"abbreviation":"SEA"}}],
       "status":{"type":{"state":state,"completed":completed}}}]}

class Tests(unittest.TestCase):
    def test_only_future_games(self):
        x={"events":[event("1","2026-10-25T20:00:00Z"),event("2","2026-10-25T10:00:00Z")]}
        rows,counts=fixtures(x,"2026-10-25T12:00:00Z")
        self.assertEqual([g["event_id"] for g in rows],["1"])
        self.assertEqual(counts["started"],1)
    def test_empty_slate_safe(self):
        data=report({"events":[]},[],"2026-10-25T12:00:00Z")
        self.assertEqual(data["events"],[])
    def test_elo_candidate_never_final(self):
        x=report({"events":[event("1","2026-10-25T20:00:00Z")]},[],
                 "2026-10-25T12:00:00Z")["events"][0]
        self.assertIsNone(x["final_probability"])
        self.assertEqual(x["historical_elo_candidate"],0.578497)
    def test_reject_duplicate(self):
        x={"events":[event("1","2026-10-25T20:00:00Z")]*2}
        with self.assertRaises(ValueError):fixtures(x,"2026-10-25T12:00:00Z")
    def test_regular_and_postseason_only(self):
        rows=[event(str(i),"2026-10-25T20:00:00Z") for i in range(1,5)]
        for e,i in zip(rows,range(1,5)):e["season"]["type"]=i
        x,_=fixtures({"events":rows},"2026-10-25T12:00:00Z")
        self.assertEqual([g["event_id"] for g in x],["2","3"])
    def test_neutral_forecast(self):
        e=event("1","2026-10-25T20:00:00Z")
        e["competitions"][0]["neutralSite"]=True
        x=report({"events":[e]},[],"2026-10-25T12:00:00Z")["events"][0]
        self.assertEqual(x["historical_elo_candidate"],0.5)
        self.assertEqual(x["model_version"],MODEL_VERSION)
        self.assertIsNone(x["official_baseline"])
    def test_point_in_time_and_deduplication(self):
        e={"events":[event("1","2026-10-25T20:00:00Z")]}
        old=dict(gameday="2026-10-24",season=2026,home_team="KC",away_team="SEA",home_score=28,away_score=14,game_type="REG")
        cutoff="2026-10-25T12:00:00Z"
        future=dict(old,gameday="2026-10-25",home_score=0,away_score=90)
        a=report(e,[old],cutoff)
        b=report(e,[future,old,old],cutoff)
        self.assertEqual(a["events"],b["events"])
        self.assertEqual(a["model_provenance"],b["model_provenance"])
        self.assertEqual(a["historical_games_used"],1)
        self.assertFalse(a["historical_integrity"]["actual_result_availability_verified"])
        self.assertEqual(elo([old],utc("2026-10-25T09:00:00Z"))[1],0)
        with self.assertRaises(ValueError):report(e,[old,dict(old,home_score=25)],cutoff)
    def test_neutral_training_ties_and_aliases(self):
        old=dict(gameday="2026-10-24",season=2026,home_team="LA",away_team="JAC",home_score=21,away_score=21,game_type="REG",location="Neutral")
        ratings,n=elo([old],utc("2026-10-25T12:00:00Z"))
        self.assertEqual((ratings,n),({"LAR":1500.0,"JAX":1500.0},1))
        ratings,n=elo([dict(old,home_score=28)],utc("2026-10-25T12:00:00Z"))
        self.assertEqual(ratings,{"LAR":1510.0,"JAX":1490.0})
    def test_adapter_keeps_version_as_experimental(self):
        from multisport.sport_adapters import adapt
        x=report({"events":[event("1","2026-10-25T20:00:00Z")]},[],"2026-10-25T12:00:00Z")
        adapted=adapt("nfl",x)["events"][0]
        self.assertEqual(adapted["forecast"]["model_version"],MODEL_VERSION)
        self.assertIsNone(adapted["official_baseline"])
        self.assertFalse(adapted["forecast"]["point_in_time_sources_verified"])
    def test_invalid_scores_and_unknown_teams_excluded(self):
        old=dict(gameday="2026-10-24",season=2026,home_team="KC",away_team="SEA",home_score=21,away_score=21)
        invalid=[dict(old,home_score=v) for v in (float("nan"),-1,2.5)]+[dict(old,home_team="UNKNOWN")]
        self.assertEqual(elo(invalid,utc("2026-10-25T12:00:00Z")),({},0))
if __name__=="__main__":unittest.main()
