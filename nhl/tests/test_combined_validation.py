import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from nhl.goalie_prospective_audit import audit, forecast, stamp
from nhl.goal_process import calculate
from nhl.joint_match_engine_320 import run
from nhl.market_validation import observations, scale


class ValidationTests(unittest.TestCase):
    def test_aggregate_without_pp_counts(self):
        path = Path(__file__).resolve().parents[2] / "reports/nhl/integrated-case-COL-CBJ/inputs.json"
        game = json.loads(path.read_text())
        team = game["teams"]["CBJ"]
        team["special_teams"] = dict.fromkeys(team["special_teams"], 0)
        with self.assertRaises(ValueError):
            run(game)
        team["lineup_coverage"] = {"fallback_reasons": ["Faltan estadísticas oficiales de PP/PK para CBJ."]}
        out = run(game)
        self.assertEqual(out["forecast_basis"], "team_aggregate_fallback")
        self.assertFalse(out["publishable"])
        self.assertNotIn("mode", team["lineup_coverage"])
        team["special_teams"]["powerplay_goals"] = 2
        with self.assertRaises(ValueError):
            run(game)

    def test_dual_and_first_lead(self):
        row = dict(ml_winner="away", rt_result="draw", rt_home_goals=4, rt_away_goals=4,
                   home_reached_plus3="True", away_reached_plus3="False", first_to_plus3="home")
        obs = list(observations(calculate(3, 3), row))
        self.assertEqual([v for k, _, v in obs if k == "DUAL"], [True, True])
        self.assertEqual([v for k, _, v in obs if k == "FUERTE"], [False, False])
        self.assertEqual(obs[-1][2], "home")
        self.assertAlmostEqual(sum(scale(obs[1][1], .75).values()), 1.)

    def team(self):
        return {"goalie_candidates": [{"player_id": i, "games_started_before_cutoff": 5} for i in (1,2)],
                "goalie_start_distribution": {"provider_confirmed": True, "player_id": 1, "team_games_played": 10},
                "availability_audit": {"capture_status": "captured", "report_status": "observed",
                                       "source_captured_at_utc": "2026-10-01T12:00:00Z", "players": []}}

    def test_out_conflict_and_future(self):
        team = self.team()
        team["availability_audit"]["players"].append(
            {"decision": "goalie_status_routed_to_goalie_context", "player_id": 1})
        self.assertEqual(forecast(team, stamp("2026-10-01T13:00:00Z"))[0], "confirmation_conflict")
        self.assertEqual(forecast(team, stamp("2026-10-01T11:00:00Z"))[0], "availability_unverified")

    def test_frozen_join(self):
        start = "2026-10-01T16:00:00Z"
        game = dict(game_id=1, home="A", away="B", start_utc=start, poststart_reconstruction=False,
                    captured_at_utc="2026-10-01T13:00:00Z", teams={"A": self.team(), "B": self.team()})
        batch = dict(generated_at_utc="2026-10-01T14:00:00Z", games=[game], odds_used=False)
        sides = {s: {"goalies": [dict(playerId=i, starter=True, toi="60:00")]}
                 for i,s in enumerate(("homeTeam","awayTeam"),1)}
        box = dict(id=1, startTimeUTC=start, gameState="OFF", gameType=2, homeTeam={"abbrev":"A"},
                   awayTeam={"abbrev":"B"}, playerByGameStats=sides)
        with TemporaryDirectory() as d:
            self.assertEqual(audit([batch], Path(d))["counts"]["pending"], 2)
            Path(d, "1.json").write_text(json.dumps(box))
            r = audit([batch, batch, dict(batch, generated_at_utc=start)], Path(d))
            self.assertEqual(r["counts"]["provider_correct"], 1)
            self.assertEqual(r["counts"]["rejected_snapshots"], 1)
            self.assertEqual(r["paired"]["confirmed"]["eligible"], 2)
