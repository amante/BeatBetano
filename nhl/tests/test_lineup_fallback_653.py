import copy
import unittest

from nhl.lineup_fallback_653 import apply, DEPTH_URL

DAY = "2026-12-19"
AT = DAY + "T17:00:00Z"
START = DAY + "T20:00:00Z"
GID = "2026020010"

def fixture():
    return dict(game_id=GID, home="BOS", away="NYR", start_utc=START)

def input_data():
    empty = dict(status="unavailable", projected_skaters_identity_complete=False,
                 projected=dict(forwards=[], defense=[], injuries=[], scratches=[]),
                 lineup_source=None)
    game = dict(fixture(), feature_as_of_utc=AT, teams={t:copy.deepcopy(empty) for t in ("BOS","NYR")})
    result = dict(schedule_date=DAY, games=[game])
    players = [dict(player_id=i, full_name="Player "+str(i), position_group="forward" if i <= 12 else "defense")
               for i in range(1, 19)]
    roster = dict(rosters=[dict(team="BOS", as_of=AT, players=players)])
    source = dict(url=DEPTH_URL, captured_at_utc=AT, sha256="a"*64, official=False)
    rows = [dict(player_id=i, identity_status="exact", depth_rank=i) for i in range(1,19)]
    depth = dict(kind="nhl_rotowire_depth_chart_capture_v1", official=False, probabilities_modified=False,
                 games=[dict(fixture(), source=source, teams={"BOS":dict(positions={"C":rows[:12],"LD":rows[12:]})})])
    return result, roster, depth

class FallbackTests(unittest.TestCase):
    def test_depth_selection_and_primary_provenance(self):
        result, roster, depth = input_data()
        apply(result, roster, {}, depth, {})
        team = result["games"][0]["teams"]["BOS"]
        self.assertEqual(team["projected_skaters_identity_coverage"]["resolved"],18)
        self.assertEqual(team["lineup_source"]["certainty"],"experimental_estimate")
        self.assertFalse(team["projected_skaters_identity_complete"])
        self.assertTrue(all(p["line_is_computational_bucket"] for row in team["projected"]["forwards"] for p in row))
        self.assertEqual(result["games"][0]["teams"]["NYR"]["status"],"unavailable")

    def test_stale_late_or_wrong_fixture_not_used(self):
        for key, value in (("captured_at_utc","2026-12-18T17:00:00Z"),("captured_at_utc",START),("sha256","invalid")):
            result, roster, depth = input_data()
            depth["games"][0]["source"][key] = value
            apply(result, roster, {}, depth, {})
            self.assertEqual(result["games"][0]["teams"]["BOS"]["status"],"unavailable")
        result, roster, depth = input_data()
        depth["games"][0]["away"] = "DET"
        apply(result, roster, {}, depth, {})
        self.assertEqual(result["games"][0]["teams"]["BOS"]["status"],"unavailable")

    def test_excluded_and_unresolved_not_selected(self):
        result, roster, depth = input_data()
        rows = depth["games"][0]["teams"]["BOS"]["positions"]["C"]
        rows[0]["reported_status"]="IR"
        rows[1]["identity_status"]="ambiguous"
        apply(result, roster, {}, depth, {})
        team = result["games"][0]["teams"]["BOS"]
        self.assertEqual(team["projected_skaters_identity_coverage"]["resolved"],16)
        self.assertEqual(team["projected"]["injuries"][0]["player_id"],1)

    def test_complete_primary_not_replaced(self):
        result, roster, depth = input_data()
        team = result["games"][0]["teams"]["BOS"]
        team.update(projected_skaters_identity_complete=True, lineup_source={"provider":"NHL.com"})
        apply(result, roster, {}, depth, {})
        self.assertEqual(team["lineup_source"]["provider"],"NHL.com")
        self.assertNotIn("fallback_personnel", team)

    def test_previous_game_requires_current_availability_and_is_not_confirmation(self):
        result, roster, depth = input_data()
        depth["games"][0]["teams"]["BOS"]["positions"]["C"].pop()
        prior = dict(kind="nhl_prior_lineup_reference_v1", applied_to_probability=False,
                     games=[dict(game_id=GID, teams={"BOS":dict(team="BOS",game_id="2026020009",
                         reference_type="previous_completed_game_participation",
                         source=dict(url="https://api-web.nhle.com/v1/gamecenter/2026020009/boxscore",retrieved_at=AT,sha256="b"*64),
                         players=[dict(player_id=12,role="forward",observed_toi_seconds=900)])})])
        apply(result, roster, {}, depth, prior)
        team = result["games"][0]["teams"]["BOS"]
        self.assertEqual(team["projected_skaters_identity_coverage"]["resolved"],18)
        self.assertTrue(any(p["personnel_source"]=="NHL previous completed game" for row in team["projected"]["forwards"] for p in row))
        result, roster, _ = input_data()
        apply(result, roster, {}, {}, prior)
        self.assertEqual(result["games"][0]["teams"]["BOS"]["status"],"unavailable")

if __name__ == "__main__":
    unittest.main()
