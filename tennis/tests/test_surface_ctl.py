import unittest
from datetime import datetime,timedelta,timezone
from tennis import challenger as c
from tennis.surface_catalog import resolve, AVAILABLE_FROM
from tennis.player_elo import build_source

NOW=datetime(2027,1,2,tzinfo=timezone.utc)

def row(i,start=None,tour="ATP",name="Australian Open",winner="a",observed=None):
    start=start or NOW-timedelta(days=50+i)
    observed=observed or NOW-timedelta(days=1)
    return {"id":f"{tour}:{i}","source_event_id":str(i),"sport":"tennis",
            "league":tour,"home":"A","away":"B","home_player_id":"a","away_player_id":"b",
            "winner_player_id":winner,"start_utc":start.isoformat(),"status":"STATUS_FINAL",
            "completed":True,"normal_completion":True,"observed_at_utc":observed.isoformat(),
            "available_at_utc":observed.isoformat(),"settled_at_utc":observed.isoformat(),
            "tournament_id":f"1-{start.year}","tournament_name":name}

def fixture(name="Australian Open",tour="ATP"):
    r=row(99,start=NOW+timedelta(days=3),tour=tour,name=name)
    r.update(completed=False,status="STATUS_SCHEDULED",normal_completion=False)
    return r

class ChallengerTest(unittest.TestCase):
    def setUp(self):
        self.rows=[row(i,winner="a" if i!=1 else "b") for i in range(8)]
        self.state=c.train(self.rows,"ATP",NOW)

    def test_surface_exact_edition_and_availability(self):
        g=fixture()
        self.assertEqual(resolve(g,NOW)["surface"],"hard")
        self.assertIsNone(resolve(g,AVAILABLE_FROM-timedelta(seconds=1)))
        self.assertIsNone(resolve({**g,"tournament_name":"Australian Open junior"},NOW))
        self.assertIsNone(resolve({**g,"tournament_id":"1-2025"},NOW))
        self.assertIsNone(resolve({**g,"tournament_id":"unknown"},NOW))
        self.assertEqual(resolve(fixture("Roland Garros"),NOW)["surface"],"clay")

    def test_base_unchanged_and_all_ablations(self):
        game=fixture()
        base=build_source([game],NOW.isoformat(),self.rows,"sha")
        before=base["events"][0]["elo_p_home"]
        c.attach(base,[game],self.rows,NOW.isoformat())
        self.assertEqual(base["events"][0]["elo_p_home"],before)
        shadow=base["events"][0]["surface_ctl_shadow"]
        self.assertEqual(shadow["status"],"combined_available")
        self.assertAlmostEqual(shadow["probabilities"]["base"],before,places=6)
        for p in shadow["probabilities"].values():self.assertTrue(0<p<1)
        self.assertFalse(shadow["official"])

    def test_unknown_surface_no_combined_or_surface_probability(self):
        p=c.forecast(fixture("Unverified tournament"),self.state,NOW)
        self.assertIsNone(p["probabilities"]["surface_only"])
        self.assertIsNone(p["probabilities"]["combined"])
        self.assertIsNotNone(p["probabilities"]["ctl_only"])

    def test_swapping_players_complements_all_probabilities(self):
        game=fixture()
        p=c.forecast(game,self.state,NOW)["probabilities"]
        q=c.forecast({**game,"home_player_id":"b","away_player_id":"a"},self.state,NOW)["probabilities"]
        for k in p:self.assertAlmostEqual(p[k]+q[k],1)

    def test_cutoff_tour_duplicate_and_abnormal(self):
        late=row(101,observed=NOW)
        wrong=row(102,tour="WTA")
        abnormal={**row(103),"normal_completion":False}
        state=c.train(self.rows+[late,wrong,abnormal,self.rows[0]],"ATP",NOW)
        self.assertEqual(state["counts"],self.state["counts"])
        self.assertEqual(state["overall"],self.state["overall"])
        self.assertEqual(state["coverage"],self.state["coverage"])

    def test_thin_surface_or_ctl_is_not_silently_neutral(self):
        old=[row(i,start=NOW-timedelta(days=300+i)) for i in range(8)]
        state=c.train(old,"ATP",NOW)
        p=c.forecast(fixture(),state,NOW)
        self.assertIsNotNone(p["probabilities"]["surface_only"])
        self.assertIsNone(p["probabilities"]["ctl_only"])
        self.assertIsNone(p["probabilities"]["combined"])
        self.assertEqual(c.forecast(fixture(),c.train(self.rows[:2],"ATP",NOW),NOW)["status"],
                         "insufficient_prior_matches")

    def test_strict_replay_backfill_not_retroactively_graded(self):
        report=c.evaluate(self.rows,NOW)
        self.assertEqual(report["eligible_event_days"],0)
        self.assertEqual(report["pairs"]["ATP"]["combined"]["n"],0)
        self.assertFalse(report["automatic_promotion"])

    def test_strict_replay_paired_outcomes(self):
        target=NOW+timedelta(days=1,hours=4)
        result=row(111,start=target,observed=target+timedelta(hours=3))
        report=c.evaluate(self.rows+[result],target+timedelta(days=1))
        self.assertEqual(report["pairs"]["ATP"]["combined"]["n"],1)
        self.assertEqual(report["four_way_common"]["ATP"]["surface_only"]["n"],1)
        self.assertEqual(report["pairs"]["WTA"]["combined"]["n"],0)
        self.assertIsNotNone(report["pairs"]["ATP"]["combined"]["base"]["brier"])
        # A match already underway is never eligible for a fresh forecast.
        self.assertEqual(c.forecast({**fixture(),"start_utc":NOW.isoformat()},self.state,NOW)["status"],
                         "fixture_not_pregame")

if __name__=="__main__":
    unittest.main()
