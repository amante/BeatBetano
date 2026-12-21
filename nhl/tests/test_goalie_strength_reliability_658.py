import copy
import json
from pathlib import Path
import unittest
from tempfile import TemporaryDirectory
from nhl.goalie_strength_match_validation_658 import score

from nhl.goalie_strength_state_657 import empty, prior_records
from nhl.goalie_strength_reliability_658 import estimate, factors, reliability_shadow, walk_forward
from nhl.joint_match_engine_320 import run
from nhl.tests.test_goalie_strength_state_657 import profile_fixture


def pair(n=2, k=0, older_n=0, older_k=0):
    recent = {"status":"observed", "game_ids":["a"], "states":empty(), "team_reference_states":empty()}
    season = copy.deepcopy(recent)
    season["game_ids"] = ["a", "b"]
    recent["states"]["4v5"] = {"shots":n,"goals":k}
    season["states"]["4v5"] = {"shots":n+older_n,"goals":k+older_k}
    for p in (recent,season):
        p["team_reference_states"]["4v5"] = {"shots":100,"goals":15}
    return recent,season


class ReliabilityTests(unittest.TestCase):
    def test_two_saves_are_not_perfect_skill(self):
        r,s = pair()
        audit=factors(r,s)["PP"]
        self.assertAlmostEqual(audit["factor"],40/42)
        self.assertAlmostEqual(audit["states"][0]["data_weight"],2/42)
        self.assertGreater(audit["states"][0]["goal_rate"],0)

    def test_more_shots_more_weight_and_disjoint_old_exposure(self):
        r,s = pair(40,4,100,20)
        a=factors(r,s)["PP"]["states"][0]
        self.assertEqual(a["effective_shots"],90)
        self.assertEqual(a["older_shots"],100)
        self.assertAlmostEqual(a["goal_rate"],(4+10+6)/130)

    def test_missing_or_zero_reference_never_invents_factor(self):
        r,s=pair()
        s["team_reference_states"]["4v5"]["goals"]=0
        self.assertIsNone(factors(r,s)["PP"]["factor"])
        self.assertEqual(factors(r,None),{})
        r["game_ids"]=["not-in-season"]
        self.assertEqual(factors(r,s),{})

    def test_invalid_nonoverlap_rejected(self):
        r,s=pair(40,20)
        s["states"]["4v5"]={"shots":41,"goals":22}
        self.assertEqual(factors(r,s),{})

    def test_positive_no_double_application_ev_preserved(self):
        r,s=pair()
        baseline={"expected_goals":4.,"expected_goals_by_strength":{"EV":2.8,"PP":1.,"SH":.2},
                  "components":{"goalie_matchup_factor":1.25}}
        adjusted=reliability_shadow(baseline,{"strength_state":r,"strength_season_658":s})
        self.assertAlmostEqual(adjusted["expected_goals_by_strength"]["PP"],.8*40/42)
        self.assertEqual(adjusted["expected_goals_by_strength"]["SH"],.2)
        self.assertEqual(adjusted["expected_goals_by_strength"]["EV"],2.8)
        self.assertEqual(baseline["expected_goals_by_strength"]["PP"],1.)
        self.assertIsNone(reliability_shadow(baseline,{"strength_state":r}))

    def test_walk_forward_strict_dates_equal_denominators_and_duplicates(self):
        def row(pid,gid,date,k):
            counts=empty()
            counts["4v5"]={"shots":10,"goals":k}
            return {"player_id":pid,"game_id":gid,"date":date,"season":"20262027","team":"AAA","states":counts}
        a=row(1,"a","2026-10-01",2)
        b=row(1,"b","2026-10-02",0)
        c=row(2,"c","2026-10-02",10)
        d=row(1,"d","2026-10-03",2)
        self.assertEqual(walk_forward([b,c])["status"],"insufficient_history")
        first=walk_forward([a,b,c])
        self.assertEqual(first["scored_dates"],1)
        for x in first["results"]["all"].values():
            self.assertEqual(x["shots"],10)
        combined=walk_forward([a,b,c,d,a])
        self.assertEqual(combined["distinct_goalie_games"],4)
        self.assertEqual(combined["scored_dates"],2)
        self.assertEqual(combined,walk_forward([a,b,c,d]))
        self.assertEqual(combined,walk_forward([d,c,b,a]))
        self.assertTrue(all(x["shots"]==20 for x in combined["results"]["all"].values()))

    def test_season_records_preserve_recent_window(self):
        rows=[{"gameId":2026020000+i,"gameDate":f"2026-10-{i:02}","shotsAgainst":10,"goalsAgainst":2} for i in range(1,16)]
        season=prior_records({"gameLog":rows},"2026-11-01",limit=None)
        self.assertEqual(len(season),15)
        self.assertEqual(prior_records({"gameLog":rows},"2026-11-01"),season[-12:])

    def test_old_shadow_and_v12_exactly_preserved(self):
        fixture=Path(__file__).resolve().parents[2]/"reports/nhl/integrated-case-COL-CBJ/inputs.json"
        data=json.loads(fixture.read_text())
        for team in data["teams"].values():
            for goalie in team["goalie_candidates"]:
                goalie["strength_state"],season=pair(10,2,10,1)
        before=run(data)
        for team in data["teams"].values():
            for goalie in team["goalie_candidates"]:
                goalie["strength_season_658"]=season
        after=run(data)
        for a,b in zip(before["scenarios"],after["scenarios"]):
            self.assertEqual(a["markets"],b["markets"])
            self.assertEqual(a["goalie_strength_state_shadow"],b["goalie_strength_state_shadow"])
            self.assertEqual(b["goalie_strength_reliability_658"]["status"],"experimental_conditional")
            self.assertFalse(b["goalie_strength_reliability_658"]["calibrated"])

    def test_prospective_match_scores_only_complete_pregame_paired_mass(self):
        market={"official":False,"illustrative_ml":{"home":.6,"away":.4},
                "regulation":{"home":.5,"away":.3,"draw":.2}}
        shadow={"official":False,"status":"experimental_conditional","markets":market}
        scenario={"scenario_weight":1.,"markets":market,"goalie_strength_state_shadow":shadow,
                  "goalie_strength_reliability_658":shadow}
        g={"game_id":"2026020001","start_utc":"2026-12-21T23:00:00Z","captured_at_utc":"2026-12-21T20:00:00Z",
           "home":"AAA","away":"BBB","official":False,"odds_used":False,"scenarios":[scenario]}
        batch={"kind":"nhl_joint_match_daily_runs_v322","official":False,"odds_used":False,
               "generated_at_utc":"2026-12-21T20:01:00Z","forecast_completed_at_utc":"2026-12-21T20:02:00Z","games":[g]}
        box={"id":2026020001,"startTimeUTC":g["start_utc"],"gameState":"OFF",
             "homeTeam":{"abbrev":"AAA","score":3},"awayTeam":{"abbrev":"BBB","score":2},
             "gameOutcome":{"lastPeriodType":"OT"}}
        with TemporaryDirectory() as tmp:
            path=Path(tmp)
            (path/"2026020001.json").write_text(json.dumps(box))
            result=score([batch],path)
            self.assertEqual(result["counts"]["paired_games"],1)
            self.assertAlmostEqual(result["results_by_season"]["2026"]["shrink_658"]["ML"]["brier"],.16)
            self.assertAlmostEqual(result["results_by_season"]["2026"]["shrink_658"]["RT"]["brier"],.98)
            scenario["scenario_weight"]=None
            self.assertEqual(score([batch],path)["counts"]["unpaired_or_incomplete_scenarios"],1)
            batch["forecast_completed_at_utc"]=g["start_utc"]
            self.assertEqual(score([batch],path)["counts"]["rejected_late_or_nonresearch"],1)


if __name__=="__main__":
    unittest.main()
