import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rotation_candidate_667 import team_candidate, stamp, eligible_rows, delta, build
from official_injury_impact import _allocations, _history_by_player
from active_roster_resolver import resolve

ISSUE = "2026-11-10T18:00:00Z"
TIP = "2026-11-10T23:00:00Z"
OBS = "2026-11-10T17:00:00Z"


def fixture():
    members = [{"player_id": str(i), "player": f"P{i}", "max_minutes": 48 if i else 40}
               for i in range(8)]
    roster = {"players": members, "roster_complete": True,
              "source_url": "https://espn.com/roster", "observed_at_utc": OBS}
    status = {"players": [{"player_id": str(i), "status": "out" if i == 7 else "available",
                          "status_sources": [{"status": "out" if i == 7 else "available",
                                              "url": "https://official.nba.com/report", "observed_at_utc": OBS}]}
                         for i in range(8)]}
    lineup = {"starters": [f"P{i}" for i in range(5)], "lineup_status": "projected",
              "source_url": "https://www.rotowire.com/lineups", "observed_at_utc": OBS}
    history, rows = [], []
    for d in range(1, 7):
        tip = f"2026-11-0{d}T18:00:00Z"
        history.append({"game_id": str(d), "tipoff_utc": tip, "home_team": "BOS", "away_team": "NYK",
                        "home_points": 110, "away_points": 100})
        for i in range(8):
            start = (i < 5) == (d % 2 == 0)
            minutes = 36 if start else 20
            rows.append({"game_id": str(d), "player_id": str(i), "team": "BOS",
                         "tipoff_utc": tip, "observed_at_utc": f"2026-11-0{d}T23:00:00Z",
                         "starter_reported_postgame": start, "minutes_played": minutes,
                         "points": minutes * (2 if i == 7 else 0.5),
                         "rebounds": 3, "assists": 3, "turnovers": 1})
    return roster, status, lineup, history, rows


class Rotation667(unittest.TestCase):
    def run_team(self, data=None):
        return team_candidate("BOS", *(data or fixture()), stamp(ISSUE), stamp(TIP))

    def test_role_and_availability_ablation(self):
        r = self.run_team()
        self.assertEqual(r["status"], "conditional_rotation_ready")
        b, a, c = [r[k]["allocations"] for k in ("baseline_all_roster_available", "availability_only", "role_conditioned")]
        for branch in (b, a, c):
            self.assertAlmostEqual(sum(branch.values()), 240, places=5)
            self.assertLessEqual(branch["0"], 40)
        self.assertEqual(c["7"], 0)
        self.assertGreater(c["1"], a["1"])
        self.assertLess(r["combined_production_delta"]["points"], 0)
        self.assertAlmostEqual(r["combined_production_delta"]["points"], r["availability_production_delta"]["points"] + r["role_production_delta"]["points"], places=3)
        self.assertFalse(r["probabilities_adjusted"])
        self.assertEqual(r["lineup_status"], "projected")

    def test_duplicate_and_conflicting_rows(self):
        r, s, l, h, rows = fixture()
        baseline = self.run_team((r, s, l, h, rows))
        repeat = self.run_team((r, s, l, h, rows + [dict(rows[0])]))
        self.assertEqual(repeat["profiles"], baseline["profiles"])
        self.assertEqual(repeat["history_rejections"]["duplicate_player_game"], 1)
        conflict = self.run_team((r, s, l, h, rows + [dict(rows[0], points=100)]))
        self.assertEqual(conflict["history_rejections"]["conflicting_player_game"], 1)

    def test_undated_future_and_mismatched_history_excluded(self):
        r, s, l, h, rows = fixture()
        extra = [dict(rows[0], observed_at_utc="2026-11-10T19:00:00Z"),
                 dict(rows[0], observed_at_utc=None),
                 dict(rows[0], opponent_team="LAL")]
        _, rejected = eligible_rows(rows + extra, h, "BOS", stamp(ISSUE))
        self.assertEqual(rejected["observation_time"], 2)
        self.assertEqual(rejected["event_identity_or_final"], 1)

    def test_unknown_is_conditional_and_late_lineup_not_used(self):
        r, s, l, h, rows = fixture()
        s["players"][7]["status_sources"][0]["observed_at_utc"] = "2026-11-10T19:00:00Z"
        l["observed_at_utc"] = "2026-11-10T19:00:00Z"
        out = self.run_team((r, s, l, h, rows))
        self.assertEqual(out["assumed_available_ids"], ["7"])
        self.assertEqual(out["verified_out_ids"], [])
        self.assertEqual(out["starter_ids"], [])
        self.assertTrue(out["availability_is_conditional"])

    def test_out_conflict_removes_role_and_missing_active_history_blocks(self):
        r, s, l, h, rows = fixture()
        l["starters"][-1] = "P7"
        result = self.run_team((r, s, l, h, rows))
        self.assertTrue(result["lineup_out_conflict"])
        self.assertEqual(result["starter_ids"], [])
        result = self.run_team((r, s, l, h, [x for x in rows if x["player_id"] != "6"]))
        self.assertIsNone(result["role_conditioned"]["allocations"])
        self.assertIn("6", result["role_conditioned"]["missing_player_ids"])

    def test_missing_out_history_does_not_impute_loss(self):
        r, s, l, h, rows = fixture()
        result = self.run_team((r, s, l, h, [x for x in rows if x["player_id"] != "7"]))
        self.assertIsNotNone(result["role_conditioned"]["allocations"])
        self.assertIsNone(result["combined_production_delta"])

    def test_signed_rate_delta(self):
        profiles = {"x": {"per_minute": dict(points=1, rebounds=1, assists=1, turnovers=1)},
                    "y": {"per_minute": dict(points=1, rebounds=1, assists=1, turnovers=1)}}
        self.assertEqual(delta({"x": 30, "y": 30}, {"x": 0, "y": 60}, profiles)["points"], 0)

    def test_legacy_allocator_excludes_former_player_and_honors_cap(self):
        players = {str(i): {"max_minutes": 30 if i == 0 else 48} for i in range(7)}
        rotation = {"provisional_rotation": [{"player_id": str(i), "minutes_projection": 40} for i in range(8)]}
        result = _allocations("BOS", rotation, {"6"}, {}, [{"player_id": "6"}], current_roster=players)
        self.assertNotIn("7", result["conditional"]["allocations"])
        self.assertEqual(result["conditional"]["allocations"]["0"], 30)
        self.assertEqual(result["conditional"]["allocations"]["6"], 0)

    def test_legacy_paired_rate_and_duplicate(self):
        _, _, _, _, rows = fixture()
        subset = [r for r in rows if r["player_id"] == "0"]
        subset[-1]["points"] = None
        data = _history_by_player(subset + [dict(subset[-2])], "BOS", ISSUE, TIP)["0"]
        self.assertEqual(data["sample_games"], 5)
        self.assertEqual(data["per_minute"]["points"], 0.5)

    def test_resolver_issue_cutoff(self):
        r, _, l, _, _ = fixture()
        snap = {"content_sha256": "h", "created_at_utc": ISSUE,
                "predictions": [{"game_id": "g", "home_team": "BOS", "away_team": "NYK", "tipoff_utc": TIP}]}
        def feed(value):
            return {"snapshot_sha256": "h", "games": {"g": {"teams": {"BOS": value}}}}
        statuses = [{"player_id": "0", "status": "out", "source_url": "https://nba.com",
                     "observed_at_utc": "2026-11-10T19:00:00Z"}]
        avail = resolve(snap, feed(r), feed(statuses), feed(l))
        self.assertEqual(avail["games"]["g"]["teams"]["BOS"]["players"][0]["status"], "unknown")
        out = build(snap, [], {"players": []}, feed(r), avail, feed(l))
        self.assertEqual(out["games"]["g"]["teams"]["BOS"]["status"], "rotation_unavailable")
