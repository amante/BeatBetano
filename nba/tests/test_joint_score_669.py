import math
import unittest
import sys
from pathlib import Path
from datetime import datetime, timezone

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from joint_score_669 import build_game, dual_screen, possession_distribution, simulate
from nba.pulso_publication import build, digest


def team(pts=1.1, poss=100):
    return {"matchup_points_per_possession":pts,"possessions_projected":poss}


class JointScore669Tests(unittest.TestCase):
    def test_distribution_conserves_mean(self):
        for ppp in (.4,1.1,1.35,2.2):
            p = possession_distribution(ppp)
            self.assertAlmostEqual(sum(p),1)
            self.assertAlmostEqual(sum(i*x for i,x in enumerate(p)),ppp)

    def test_joint_identities_and_reproducibility(self):
        a = simulate(team(1.14,100.2),team(1.03,99.8),3000,17)
        self.assertEqual(a,simulate(team(1.14,100.2),team(1.03,99.8),3000,17))
        p=a["probabilities"]
        self.assertAlmostEqual(p["home_ml"]+p["away_ml"],1)
        self.assertAlmostEqual(p["home_plus20"]+p["away_plus20"]-p["both_plus20"],p["either_plus20"])
        self.assertLessEqual(p["home_ml_and_home_plus20"],min(p["home_ml"],p["home_plus20"]))
        self.assertLessEqual(p["away_ml_and_away_plus20"],min(p["away_ml"],p["away_plus20"]))
        self.assertAlmostEqual(a["mean_regulation_points"]["home"],100.2*1.14,delta=1)
        self.assertAlmostEqual(a["mean_regulation_points"]["away"],99.8*1.03,delta=1)
        self.assertGreater(a["overtime_games"],0)
        self.assertTrue(a["includes_overtime"])
        self.assertGreater(p["home_ml"],.6)

    def test_dual_boundary_never_authorizes(self):
        self.assertTrue(dual_screen(.53,.47)["necessary_balance_met"])
        self.assertFalse(dual_screen(.53001,.46999)["necessary_balance_met"])
        self.assertFalse(dual_screen(.5,.5)["authorized"])

    def test_reject_inconsistent_inputs(self):
        with self.assertRaises(ValueError):
            simulate(team(poss=120),team(poss=90),100)
        with self.assertRaises(ValueError):
            simulate(team(float("nan")),team(),100)

    def setUp(self):
        self.created="2026-11-03T15:00:00Z"
        self.fixture={"game_id":"1","tipoff_utc":"2026-11-04T00:00:00Z",
                      "home_team":"BOS","away_team":"NYK","elo_p_home":.58,
                      "challenger_p_home":.55,"hybrid_p_home":.58}
        self.eff={"projection_basis":"espn_recent_paired_boxscores",
                  "probability_adjustment_authorized":False,
                  "projections":{"BOS":team(),"NYK":team()}}
        self.clock=lambda:datetime(2026,11,3,16,tzinfo=timezone.utc)

    def test_missing_inputs_and_late_are_null(self):
        self.assertIsNone(build_game(self.fixture,{},self.created,clock=self.clock)["probabilities"])
        late=lambda:datetime(2026,11,4,1,tzinfo=timezone.utc)
        self.assertIsNone(build_game(self.fixture,self.eff,self.created,clock=late)["probabilities"])
        values=iter([self.clock(),late()])
        self.assertIsNone(build_game(self.fixture,self.eff,self.created,simulations=100,clock=lambda:next(values))["probabilities"])

    def test_shadow_publication_preserves_base(self):
        sim=build_game(self.fixture,self.eff,self.created,simulations=100,clock=self.clock)
        self.assertEqual(sim["status"],"synthetic_research_only")
        self.assertFalse(sim["calibrated"])
        self.assertIsNone(sim["observed_scoring_possession_rate"])
        snapshot={"created_at_utc":self.created,"predictions":[self.fixture]}
        snapshot["content_sha256"]=digest(snapshot)
        module={"snapshot_sha256":snapshot["content_sha256"],"games":{"1":{
            "joint_score_669":{"connected":True,"entered_prediction":False,
                               "affects_prediction":False,"status":"available_not_used","data":sim}}}}
        module["content_sha256"]=digest(module)
        # A rejected optional legacy score audit must not block publication.
        published=build(snapshot,"669",module,score_audit={"games":[]})
        row=published["predictions"][0]
        self.assertEqual(row["statistical_baseline_p_home"],.58)
        self.assertEqual(row["joint_score_research"],sim)
        self.assertEqual(published["score_audit_status"],"skipped_incompatible")
        self.assertEqual(published["probability_traces"]["1"]["selected_for_display_and_scoring"]["home_probability"],.58)
