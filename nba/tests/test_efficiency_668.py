import copy
import math
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from team_efficiency_668 import aggregate, project, boxscore_counts
from possession_intelligence import build, extract, select_games
from travel_probability import _future_features, _bounded_delta, _metrics, MAX_LOG_ODDS_DELTA
from travel_context import utc, completed_before
from player_workload_668 import build as workload

ISSUE="2026-12-21T18:00:00Z"
TIP="2026-12-22T00:00:00Z"

def sample(poss,points,duration,counts):
    return {"possessions_estimated":poss,"points":points,"duration_minutes":duration,"boxscore_counts":counts}

def scenario():
    counts=boxscore_counts(90,20,10,12,40,10,20,30)
    opp=boxscore_counts(88,22,9,14,39,10,17,32)
    return [(sample(90,110,48,counts),sample(92,105,48,opp)),
            (sample(110,110,53,counts),sample(108,105,53,opp)),
            (sample(100,110,48,counts),sample(98,105,48,opp))]

def snapshot():
    return {"content_sha256":"hash","created_at_utc":ISSUE,"predictions":[
        {"game_id":"future","home_team":"BOS","away_team":"NY","tipoff_utc":TIP}]}

def official():
    return {"status":"observed_unvalidated","no_odds_input":True,"captured_at_utc":"2026-12-21T17:00:00Z",
        "cutoff_date":"2026-12-20","season":"2026-27","source_url":"https://stats.nba.com/stats/leaguedashteamstats",
        "teams":[{"TEAM_ID":1610612738,"GP":20,"PACE":102,"OFF_RATING":115,"DEF_RATING":110},
                 {"TEAM_ID":1610612752,"GP":20,"PACE":100,"OFF_RATING":112,"DEF_RATING":108}]}

def history():
    return [
        {"game_id":"1","season":2027,"home_team":"CHI","away_team":"BOS","home_points":105,"away_points":110,
         "tipoff_utc":"2026-12-19T00:00:00Z"},
        {"game_id":"2","season":2027,"home_team":"NY","away_team":"MIA","home_points":105,"away_points":110,
         "tipoff_utc":"2026-12-20T00:00:00Z"}]


class Efficiency668(unittest.TestCase):
    def test_weighted_ratings_and_overtime_regulation(self):
        rows=scenario()
        a=aggregate(rows)
        self.assertAlmostEqual(a["offensive_rating"],100*330/300)
        self.assertAlmostEqual(a["defensive_rating"],100*315/298)
        self.assertAlmostEqual(a["regulation_pace"],48*299/149)
        self.assertIsNone(a["scoring_possession_rate_pct"])
        self.assertAlmostEqual(a["net_rating"],a["offensive_rating"]-a["defensive_rating"])

    def test_four_factors_distinct_exposures(self):
        f=aggregate(scenario())["four_factors"]
        self.assertAlmostEqual(f["offense"]["effective_fg_pct"]["value"],.5)
        self.assertAlmostEqual(f["offense"]["turnover_per_possession"]["value"],.12)
        self.assertAlmostEqual(f["offense"]["offensive_rebound_pct"]["value"],10/42,places=6)
        self.assertAlmostEqual(f["offense"]["free_throw_attempt_rate"]["value"],20/90,places=6)
        self.assertAlmostEqual(f["defense_allowed"]["effective_fg_pct"]["value"],.5,places=6)

    def test_no_fake_duration_and_no_imputation(self):
        rows=scenario()
        rows[0][0]["duration_minutes"]=None
        rows[0][0]["boxscore_counts"]["fgm"]=None
        data=aggregate(rows)
        self.assertIsNone(data["regulation_pace"])
        self.assertIsNotNone(data["offensive_rating"])
        self.assertIsNone(data["four_factors"]["offense"]["effective_fg_pct"]["value"])

    def test_side_count_conservation_and_swap_symmetry(self):
        rows=scenario()
        h,a=aggregate(rows),aggregate([(b,x) for x,b in rows])
        pace,pp=project(h,a)
        other,rev=project(a,h)
        self.assertAlmostEqual(pace,other)
        self.assertAlmostEqual(sum(r["possessions_projected"] for r in pp),2*pace,places=2)
        self.assertEqual(pp,rev[::-1])
        self.assertLessEqual(abs(pp[0]["possessions_projected"]-pp[1]["possessions_projected"]),2)
        self.assertNotEqual(pp[0]["possessions_projected"],pp[1]["possessions_projected"])

    def test_official_fallback_pair_not_mixed_and_late_rejected(self):
        empty={"postgame_history_only":True,"games":[]}
        g=build(snapshot(),[],empty,official=official())["games"]["future"]
        self.assertEqual(g["projection_basis"],"nba_official_season_aggregate_fallback")
        self.assertAlmostEqual(g["projections"]["BOS"]["projected_points"],101*223/200,places=3)
        self.assertIsNone(g["teams"]["BOS"]["offensive_rating"])
        bad=official();bad["captured_at_utc"]="2026-12-21T19:00:00Z"
        self.assertEqual(build(snapshot(),[],empty,official=bad)["games"]["future"]["projection_basis"],"unavailable")
        bad=official();bad["teams"].pop()
        self.assertEqual(build(snapshot(),[],empty,official=bad)["games"]["future"]["projection_basis"],"unavailable")

    def test_extract_espn_counts_and_ot(self):
        stats={"fieldGoalsMade-fieldGoalsAttempted":"40-90","freeThrowsMade-freeThrowsAttempted":"20-20",
               "threePointFieldGoalsMade-threePointFieldGoalsAttempted":"10-30","offensiveRebounds":10,
               "defensiveRebounds":30,"totalTurnovers":12,"points":110}
        def team(code,pts):
            return {"team":{"abbreviation":code},"statistics":[{"name":k,"displayValue":str(v)} for k,v in {**stats,"points":pts}.items()]}
        g={"game_id":"1","home_team":"BOS","away_team":"NY"}
        raw={"header":{"competitions":[{"id":"1","status":{"period":5,"type":{"completed":True}}}]},
             "boxscore":{"teams":[team("BOS",110),team("NY",105)]}}
        r=extract(raw,g)["BOS"]
        self.assertEqual(r["duration_minutes"],53)
        self.assertEqual(r["boxscore_counts"]["three_pm"],10)
        self.assertEqual(r["boxscore_counts"]["drb"],30)

    def test_selection_per_team_preserves_underrepresented(self):
        rows=history()+[dict(history()[0],game_id=str(i+10),tipoff_utc=f"2026-12-{10+i:02d}T00:00:00Z") for i in range(8)]
        got=select_games(rows,1,per_team=2)
        self.assertIn("2",{g["game_id"] for g in got})
        self.assertGreaterEqual(sum(g["away_team"]=="BOS" for g in got),2)

    def test_travel_future_never_resets_or_counts_unplayed(self):
        rows=history()
        future=snapshot()["predictions"][0]
        earlier={**future,"game_id":"fake","tipoff_utc":"2026-12-21T20:00:00Z"}
        a=_future_features([future],rows,utc(ISSUE))
        b=_future_features([earlier,future],rows,utc(ISSUE))
        self.assertIn("future",a)
        self.assertEqual(a["future"],b["future"])
        self.assertEqual(a["future"]["games_last_4_days_imbalance"],0)
        late=dict(rows[0],observed_at_utc="2026-12-21T20:00:00Z")
        self.assertEqual(len(completed_before([late,rows[1],rows[1]],utc(ISSUE))),1)

    def test_holdout_applies_production_cap(self):
        self.assertEqual(_bounded_delta([3],[100]),MAX_LOG_ODDS_DELTA)
        expected=1/(1+math.exp(-MAX_LOG_ODDS_DELTA))
        metrics=_metrics([(0.,1)],{"fit":{"coefficients_standardized":[3]},"holdout_x":[[100]]})
        self.assertAlmostEqual(metrics["travel_brier"],(1-expected)**2)

    def test_workload_actual_prior_appearances_not_zero(self):
        s=snapshot();h=history()
        r={"snapshot_sha256":"hash","games":{"future":{"teams":{"BOS":{"roster_complete":True,
            "source_url":"https://espn.com/roster","observed_at_utc":ISSUE,
            "players":[{"player_id":"1"},{"player_id":"2"}]}}}}}
        rows={"players":[{"game_id":"1","player_id":"1","team":"BOS","tipoff_utc":h[0]["tipoff_utc"],
              "observed_at_utc":"2026-12-19T05:00:00Z","minutes_played":35}]}
        players=workload(s,h,rows,r)["future"]["teams"]["BOS"]["players"]
        self.assertEqual(players[0]["observed_minutes_last_96h"],35)
        self.assertIsNone(players[0]["observed_minutes_last_48h"])
        self.assertIsNone(players[1]["observed_minutes_last_96h"])

    def test_final_bundle_publishes_efficiency_once_without_changing_base(self):
        from datetime import datetime
        from unittest.mock import patch
        from prospective import generate
        from pregame_module_bundle import build as bundle
        from pulso_publication import build as publish
        h=history()
        fixture={**snapshot()["predictions"][0],"season":2027}
        seed=generate(h,[fixture],"2026-12-21T16:00:00Z")
        empty={"snapshot_sha256":seed["content_sha256"],"games":{}}
        with patch("pregame_module_bundle.datetime", wraps=datetime) as clock:
            clock.now.return_value=utc(ISSUE)
            issued,data=bundle(seed,h,{"future_fixtures":[fixture]},"2026-12-21",
                               empty,empty,empty,{},{"players":[]},
                               team_boxscores={"postgame_history_only":True,"games":[]},
                               official_pace=official())
        self.assertEqual(issued["predictions"][0]["hybrid_p_home"],seed["predictions"][0]["hybrid_p_home"])
        self.assertEqual(data["efficiency"]["snapshot_sha256"],issued["content_sha256"])
        module=data["context"]["games"]["future"]["team_efficiency_668"]
        self.assertEqual(module["data"],data["efficiency"]["games"]["future"])
        self.assertFalse(module["affects_prediction"])
        output=publish(issued,"unit",data["context"])
        self.assertEqual(output["predictions"][0]["supporting_modules"]["team_efficiency_668"]["data"],module["data"])
        self.assertFalse(output["modules_change_probabilities"])

    def test_scoring_possession_pct_is_binary_not_ppp(self):
        from possession_path_features import extract as paths
        games=[]
        for i in range(3):
            possessions=[{"sequence":j,"team":team,"points":points,"turnover":turnover}
                         for j,(team,points,turnover) in enumerate([
                             ("BOS",2,False),("NY",0,True),("BOS",0,True),("NY",1,False)])]
            games.append({"game_id":str(i),"tipoff_utc":f"2026-12-1{i}T00:00:00Z",
                          "completed_at_utc":f"2026-12-1{i}T03:00:00Z","complete":True,
                          "home_team":"BOS","away_team":"NY","home_points":2,"away_points":1,
                          "duration_minutes":48,"possessions":possessions,
                          "evidence":{"verified":True,"source_url":"https://example.test/synthetic",
                          "source_sha256":"a"*64,"available_at_utc":f"2026-12-1{i}T04:00:00Z",
                          "observed_at_utc":f"2026-12-1{i}T05:00:00Z"}})
        result=paths({"games":games},ISSUE,TIP)["scoring_possession_rates"]["BOS"]
        self.assertEqual(result["possessions"],6)
        self.assertEqual(result["scoring_possession_rate_pct"],50)
        self.assertEqual(result["opponent_scoring_possession_rate_pct"],50)
