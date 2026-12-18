import json
import unittest
from pathlib import Path

from nhl.goal_process import calculate
from nhl.joint_validation import overtime, check, form_split, audit_scenario, replay
from nhl.joint_match_engine_320 import run


class NHLValidation(unittest.TestCase):
    def test_disjoint_form(self):
        split = form_split(90, 100, dict(shots_against=20, saves=16))
        self.assertEqual(split["previous_sv"], 74/80)
        self.assertEqual(split["pooled_sv"], .9)
        self.assertIsNone(form_split(90,100,dict(shots_against=20,saves=5)))

    def test_ot_cutoff_and_duplicate(self):
        row = dict(data_class="POSTGAME_LABELS_NOT_PREGAME_FEATURES",game_id="2026020001",
                   date="2026-10-10",rt_result="draw",ml_winner="home",rt_home_goals=2,rt_away_goals=2)
        self.assertEqual(overtime([row],"2026-10-10")["games"],0)
        with self.assertRaises(ValueError):
            overtime([row,row],"2026-10-11")
        history = overtime([row],"2026-10-11")
        history["source_sha256"]="a"*64
        m = calculate(3,3)
        ot = audit_scenario(m,history,"2026-10-11")["ot"]
        self.assertAlmostEqual(ot["ml_home"],m["double_chance_regulation"]["home"],places=4)
        with self.assertRaises(ValueError):
            audit_scenario(m,history,"2026-10-10")

    def test_coherence(self):
        for key in ("double_chance_regulation","first_to_three_goal_lead","strong_win_regulation","illustrative_ml"):
            m = calculate(3,3)
            check(m)
            m[key]["home"] = 1
            with self.assertRaises(ValueError):
                check(m)

    def test_real_case_and_rivalry(self):
        path = Path(__file__).resolve().parents[2]/"reports/nhl/integrated-case-COL-CBJ/inputs.json"
        data = json.loads(path.read_text())
        data["division_rivalry"] = dict(status="applied",expected_goal_differential_delta=.1)
        scenarios = run(data)["scenarios"]
        self.assertEqual(len(scenarios),4)
        for s in scenarios:
            self.assertFalse(s["experimental_audit"]["official"])
            delta = s["experimental_audit"]["delta_pp"]
            self.assertGreater(delta["without_rivalry"]["illustrative_ml"]["home"],0)
            self.assertIn("without_both",delta)

    def test_same_day_held_out(self):
        row = dict(game_id="2026020001",home="BOS",away="NYR",date="2026-10-10",
                   data_class="POSTGAME_LABELS_NOT_PREGAME_FEATURES",rt_home_goals=3,rt_away_goals=1,
                   rt_result="home",ml_winner="home",first_to_plus3="",home_reached_plus3="False",
                   away_reached_plus3="False")
        self.assertEqual(replay([row,dict(row,game_id="2026020002")]),{})
        data = replay([dict(row,game_id="2026020003",date="2026-10-12"),row])
        self.assertEqual(data["2026_both"]["ml"]["n"],1)
