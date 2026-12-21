import copy
import json
import unittest
from pathlib import Path
from nhl.goalie_integrity_659 import state_rate, shadow, supplemental_scenarios, walk_forward, fixture_evidence
from nhl.goalie_strength_state_657 import empty
from nhl.joint_match_engine_320 import run


def evidence():
    e={name:empty() for name in ("recent","season","club","peers","cohort")}
    for key,shots,goals in (("recent",22,1),("season",22,1),("club",522,51),("peers",500,50),("cohort",1000,100)):
        e[key]["5v5"]={"shots":shots,"goals":goals}
    return e


class Integrity(unittest.TestCase):
    def test_small_sample_regularized_against_same_state(self):
        a=state_rate(evidence(),"5v5")
        self.assertAlmostEqual(a["goal_rate"],9/102)
        self.assertGreater(a["factor"],.8)
        self.assertLess(a["factor"],1.)
        self.assertEqual(a["peer_shots"],500)

    def test_prior_season_exposure_capped(self):
        e=evidence();e["prior_edge"]={"shots":1000,"save_pct":.9}
        a=state_rate(e,"5v5")
        self.assertEqual(a["previous_season_effective_shots"],80)
        self.assertAlmostEqual(a["goal_rate"],17/182)

    def test_removes_old_ev_and_pp_factors(self):
        scoring={"components":{"goalie_matchup_factor":.5,"goalie_edge_5v5":{"ev_goalie_factor":.4}},
                 "expected_goals_by_strength":{"EV":.8,"PP":.3,"SH":.1},"expected_goals":1.2}
        result=shadow(scoring,{"goalie_integrity_659":evidence()})
        self.assertAlmostEqual(result["expected_goals_by_strength"]["EV"],2*state_rate(evidence(),"5v5")["factor"])
        self.assertAlmostEqual(result["expected_goals_by_strength"]["PP"],.6)
        self.assertEqual(scoring["expected_goals"],1.2)
        neutral=shadow(scoring,{})
        self.assertAlmostEqual(neutral["expected_goals"],2.8)
        self.assertEqual(neutral["coverage"],"neutral_missing")

    def test_no_information_aggregate_neutral(self):
        self.assertAlmostEqual(shadow({"expected_goals":1.2,"components":{"opponent_goalie_factor":.4}}, {})["expected_goals"],3.)

    def test_supplement_deduplicated_and_pregame(self):
        f={"game_id":"1","home":"AAA","away":"BBB","start_utc":"2026-12-21T23:00:00Z"}
        report={"generated_at_utc":"2026-12-21T20:00:00Z","games":[f]}
        scenarios={"games":[{**f,"goalie_candidates":{"AAA":[{"player_id":1}],"BBB":[]}}]}
        context={"kind":"nhl_pregame_player_evidence_v1","as_of_utc":"2026-12-21T21:00:00Z","games":[{**f,"teams":{"AAA":{"supplemental_goalie_candidates":[{"player_id":1,"name":"A"},{"player_id":2,"name":"B"},{"player_id":2,"name":"B"}]},"BBB":{}}}]}
        result=supplemental_scenarios(report,scenarios,context)
        self.assertEqual([v["player_id"] for v in result["games"][0]["goalie_candidates"]["AAA"]],[2])
        context["as_of_utc"]=f["start_utc"]
        self.assertEqual(supplemental_scenarios(report,scenarios,context)["games"][0]["goalie_candidates"]["AAA"],[])

    def test_same_day_labels_never_enter_walkforward(self):
        def row(pid,gid,date,goals):
            s=empty();s["5v5"]={"shots":20,"goals":goals}
            return {"player_id":pid,"game_id":gid,"date":date,"team":"AAA","season":"20262027","states":s}
        base=[row(1,"1","2026-10-01",2),row(2,"2","2026-10-01",3)]
        self.assertEqual(walk_forward(base)["status"],"insufficient_history")
        next_day=base+[row(1,"3","2026-10-02",0),row(2,"4","2026-10-02",20)]
        self.assertEqual(walk_forward(next_day),walk_forward(list(reversed(next_day))))
        self.assertEqual(walk_forward(next_day)["results"]["5v5"]["shrink_659"]["shots"],40)

    def test_fixture_evidence_requires_reconciled_per_game_rows(self):
        from nhl.tests.test_goalie_strength_state_657 import game, source, record, ASOF, START, GID
        from nhl.goalie_strength_state_657 import parse_game, profiles
        parsed=parse_game(game(),GID,ASOF.date().isoformat())
        profile=profiles("AAA",[10],{10:[record()]},{GID:{"data":parsed,"source":source()}},ASOF,START)[10]
        fixture={"game_id":"2026020999","home":"AAA","away":"BBB","start_utc":START.isoformat()}
        report={"generated_at_utc":ASOF.isoformat(),"games":[fixture]}
        candidate={"player_id":10,"strength_state":profile,"strength_season_658":profile}
        cap={"as_of_utc":ASOF.isoformat(),"odds_used":False,"games":[{**fixture,"teams":{"AAA":[candidate],"BBB":[]}}],
             "strength_reliability_replay_rows":[{"player_id":10,"game_id":GID,"date":parsed["date"],"team":"AAA","season":"20262027","states":parsed["goalies"][10]}]}
        data=fixture_evidence(report,[cap],[],fixture)
        self.assertEqual(data[("AAA",10)]["reconciliation"]["pbp_shots_5v5"],1)
        self.assertEqual(data[("AAA",10)]["reconciliation"]["pbp_by_game"][0]["game_id"],GID)
        cap["strength_reliability_replay_rows"][0]["states"]["5v5"]["shots"]=99
        self.assertEqual(fixture_evidence(report,[cap],[],fixture),{})

    def test_previous_markets_unchanged(self):
        data=json.loads((Path(__file__).resolve().parents[2]/"reports/nhl/integrated-case-COL-CBJ/inputs.json").read_text())
        before=run(data)
        for team in data["teams"].values():
            for goalie in team["goalie_candidates"]:goalie["goalie_integrity_659"]=evidence()
        after=run(data)
        for a,b in zip(before["scenarios"],after["scenarios"]):
            for key in ("markets","goalie_strength_state_shadow","goalie_strength_reliability_658"):
                self.assertEqual(a[key],b[key])
            self.assertEqual(b["goalie_integrity_659"]["status"],"experimental_conditional")

if __name__=="__main__":unittest.main()
