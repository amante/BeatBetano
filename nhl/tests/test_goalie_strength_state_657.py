import copy
import json
from pathlib import Path
import unittest
from nhl.goalie_strength_state_657 import (
    ROOT, empty, parse_game, profiles, eligible, prior_records, strength_factors,
    special_team_shadow, fetch_batch,
)
from nhl.pulso_goalie_candidates_260 import collect
from nhl.pulso_pregame_v7 import parse_utc
from nhl.joint_match_engine_320 import run

GID = "2026020001"
ASOF = parse_utc("2026-12-21T18:00:00Z")
START = parse_utc("2026-12-21T23:00:00Z")
DATE = "2026-12-20"


def game():
    plays = []
    def event(owner, code, pid, goal=False, period="REG"):
        plays.append({"eventId": len(plays)+1, "typeDescKey": "goal" if goal else "shot-on-goal",
                      "situationCode": code, "periodDescriptor": {"periodType": period},
                      "details": {"eventOwnerTeamId": owner, "goalieInNetId": pid}})
    for code, goal in [("1551", False), ("1451", True), ("1451", False), ("1351", False), ("1541", False)]:
        event(2, code, 10, goal)
    event(1, "1541", 20, True)   # home goalie down a skater
    event(1, "1451", 20, False)  # home goalie up a skater
    event(2, "0651", None, True)  # empty away net
    event(2, "1551", 10, True, "SO")
    return {"id": int(GID), "gameDate": DATE, "gameState": "OFF", "gameType": 2,
            "awayTeam": {"id": 1, "abbrev": "AAA"}, "homeTeam": {"id": 2, "abbrev": "BBB"},
            "rosterSpots": [{"playerId": 10, "teamId": 1, "positionCode": "G"},
                            {"playerId": 20, "teamId": 2, "positionCode": "G"}], "plays": plays}


def source(gid=GID, stamp="2026-12-21T18:01:00Z"):
    return {"url": f"{ROOT}/{gid}/play-by-play", "sha256": "a"*64, "retrieved_at_utc": stamp}


def record(shots=5, goals=1):
    return {"game_id": GID, "date": DATE, "shots": shots, "goals": goals}


def profile_fixture():
    c, t = empty(), empty()
    c["4v5"] = {"shots": 10, "goals": 2}
    c["3v5"] = {"shots": 4, "goals": 1}
    t["4v5"] = {"shots": 20, "goals": 6}
    t["3v5"] = {"shots": 10, "goals": 4}
    return {"status": "observed", "states": c, "team_reference_states": t}


class StrengthTests(unittest.TestCase):
    def test_direction_counts_and_exclusions(self):
        result = parse_game(game(), GID, ASOF.date().isoformat())
        a, h = result["goalies"][10], result["goalies"][20]
        self.assertEqual(a["4v5"], {"shots": 2, "goals": 1})
        self.assertEqual(a["3v5"], {"shots": 1, "goals": 0})
        self.assertEqual(a["5v4"], {"shots": 1, "goals": 0})
        self.assertEqual(a["5v5"], {"shots": 1, "goals": 0})
        self.assertEqual(h["4v5"], {"shots": 1, "goals": 1})
        self.assertEqual(h["5v4"], {"shots": 1, "goals": 0})
        self.assertEqual(sum(v["shots"] for v in a.values()), 5)

    def test_wrong_identity_duplicate_and_same_day_fail(self):
        for mutation in (lambda p: p.update(gameDate="2026-12-21"),
                         lambda p: p.update(gameState="LIVE"),
                         lambda p: p["plays"][0]["details"].update(goalieInNetId=20),
                         lambda p: p["plays"].append(copy.deepcopy(p["plays"][0]))):
            payload = game()
            mutation(payload)
            with self.assertRaises(ValueError):
                parse_game(payload, GID, ASOF.date().isoformat())

    def test_dated_records_and_deduplicated_fetch(self):
        raw = {"gameLog": [{"gameId": int(GID), "gameDate": DATE, "shotsAgainst": 5, "goalsAgainst": 1},
                           {"gameId": 2026020002, "gameDate": "2026-12-21", "shotsAgainst": 9, "goalsAgainst": 1}]}
        rows = prior_records(raw, ASOF.date().isoformat())
        self.assertEqual(rows, [record()])
        calls = []
        def provider(gid):
            calls.append(gid)
            return game(), source(gid)
        batch = fetch_batch({10: rows, 20: [record(2,1)]}, ASOF.date().isoformat(), provider)
        self.assertEqual(calls, [GID])
        self.assertIn("data", batch[GID])

    def test_candidate_reconciliation_time_and_reference(self):
        parsed = parse_game(game(), GID, ASOF.date().isoformat())
        batch = {GID: {"data": parsed, "source": source()}}
        p = profiles("AAA", [10], {10: [record()]}, batch, ASOF, START)[10]
        self.assertTrue(eligible(p, 10, "AAA", ASOF, START))
        self.assertEqual(p["reconciled_games"], 1)
        self.assertEqual(p["team_reference_games"], 1)
        self.assertFalse(eligible(p, 20, "AAA", ASOF, START))
        wrong = profiles("AAA", [10], {10: [record(6)]}, batch, ASOF, START)[10]
        self.assertEqual(wrong["status"], "unavailable")
        batch[GID]["source"] = source(stamp=START.isoformat())
        late = profiles("AAA", [10], {10: [record()]}, batch, ASOF, START)[10]
        self.assertEqual(late["status"], "unavailable")

    def test_shot_weighted_relative_factor_replaces_existing_factor(self):
        p = profile_fixture()
        factors = strength_factors(p)
        self.assertAlmostEqual(factors["PP"]["factor"], .65) # (20*.2 + 10*.25) / 10
        self.assertIsNone(factors["SH"]["factor"])
        baseline = {"expected_goals": 4.0, "expected_goals_by_strength": {"EV": 2.8, "PP": 1., "SH": .2},
                    "components": {"goalie_matchup_factor": 1.25}}
        shadow = special_team_shadow(baseline, {"strength_state": p})
        self.assertAlmostEqual(shadow["expected_goals_by_strength"]["PP"], .52)
        self.assertEqual(shadow["expected_goals_by_strength"]["SH"], .2)
        self.assertEqual(shadow["expected_goals_by_strength"]["EV"], 2.8)
        self.assertEqual(baseline["expected_goals_by_strength"]["PP"], 1.)
        self.assertIsNone(special_team_shadow(baseline, {}))

    def test_missing_state_stays_neutral_and_zero_denominator_not_used(self):
        p = profile_fixture()
        p["states"]["3v5"] = {"shots": 0, "goals": 0}
        self.assertAlmostEqual(strength_factors(p)["PP"]["factor"], .8)
        p["team_reference_states"]["4v5"]["goals"] = 0
        p["team_reference_states"]["3v5"]["goals"] = 0
        self.assertIsNone(strength_factors(p)["PP"]["factor"])

    def test_capture_integration_and_fallback(self):
        forecast = {"game_id": "2026020999", "home": "BBB", "away": "AAA", "start_utc": START.isoformat()}
        report = {"data_kind": "source_readiness_only", "generated_at_utc": ASOF.isoformat(), "games": [forecast]}
        def cand(pid):
            return {"player_id": pid, "name": str(pid), "status": "candidate", "source": "fixture"}
        scenarios = {"kind": "nhl_goalie_conditional_scenarios_258", "as_of_utc": ASOF.isoformat(),
                     "games": [{**forecast, "goalie_candidates": {"AAA": [cand(10)], "BBB": [cand(20)]}}]}
        def logs(pid, _):
            row = record() if pid == 10 else record(2,1)
            return {"gameLog": [{"gameId": int(GID), "gameDate": DATE, "shotsAgainst": row["shots"], "goalsAgainst": row["goals"]}]}, {"retrieved_at": "2026-12-21T18:01:00Z"}
        result = collect(scenarios, report, logs, strength_fetcher=lambda gid: (game(), source(gid)))
        self.assertEqual(result["strength_capture"]["parsed_unique_games"], 1)
        self.assertEqual(result["games"][0]["teams"]["AAA"][0]["strength_state"]["status"], "observed")
        def blocked(_):
            raise OSError("unavailable")
        fallback = collect(scenarios, report, logs, strength_fetcher=blocked)
        self.assertEqual(fallback["observed_candidates"], 2)
        self.assertEqual(fallback["games"][0]["teams"]["AAA"][0]["strength_state"]["status"], "unavailable")

    def test_integrated_v12_market_unchanged_with_shadow(self):
        fixture = Path(__file__).resolve().parents[2] / "reports/nhl/integrated-case-COL-CBJ/inputs.json"
        data = json.loads(fixture.read_text())
        original = run(data)
        for team in data["teams"].values():
            for goalie in team["goalie_candidates"]:
                goalie["strength_state"] = profile_fixture()
        changed = run(data)
        self.assertEqual([s["markets"] for s in original["scenarios"]],
                         [s["markets"] for s in changed["scenarios"]])
        self.assertTrue(all(s["goalie_strength_state_shadow"]["status"] == "experimental_conditional" for s in changed["scenarios"]))


if __name__ == "__main__":
    unittest.main()
