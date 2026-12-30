import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd

from validation import nfl_team_strength as m


def game(gid, day, home="KC", away="SEA", hs=24, aw=17, season=2025, typ="REG"):
    return dict(game_id=gid, gameday=day, gametime="13:00", home_team=home,
                away_team=away, home_score=hs, away_score=aw,
                season=season, game_type=typ, location="Home")


def plays(gid, h="KC", a="SEA", hs=24, aw=17, epa=.2):
    rows = []
    for team, opp in ((h,a),(a,h)):
        for i in range(24):
            rows.append(dict(game_id=gid, play_id=len(rows), posteam=team, defteam=opp,
                             play_type="run" if i%2 else "pass", qb_dropback=int(i%2==0 or i==1),
                             qb_kneel=0, qb_spike=0, epa=epa, success=1,
                             down=i%4+1, yardline_100=i+1, qtr=4,
                             game_seconds_remaining=0 if i==23 else 20,
                             total_home_score=hs, total_away_score=aw))
    return pd.DataFrame(rows)


class TeamStrengthTests(unittest.TestCase):
    def test_pbp_coverage_and_scramble(self):
        g = m.games_frame(pd.DataFrame([game("g","2025-09-07")]))
        pbp = plays("g")
        good, bad = m.aggregate_pbp(pbp,g)
        self.assertEqual(good["g"]["KC"][("off","dropback")][0],13)
        self.assertEqual(good["g"]["KC"][("off","rush")][0],11)
        self.assertEqual(bad["no_pbp_rows"],0)
        good, bad = m.aggregate_pbp(pbp.assign(total_home_score=0),g)
        self.assertEqual(good,{})
        self.assertEqual(bad["terminal_score_or_play_ids"],1)
        good, bad = m.aggregate_pbp(pd.concat([pbp,pbp.iloc[:1]]),g)
        self.assertFalse(good)

    def test_same_date_and_future_invariance(self):
        games = [game(str(i),f"2025-09-{7+i*7:02}") for i in range(3)]
        games += [game("target","2025-09-28"),game("future","2025-10-05")]
        frame = m.games_frame(pd.DataFrame(games))
        pbp = pd.concat([plays(g["game_id"]) for g in games])
        good,_ = m.aggregate_pbp(pbp,frame)
        a = m.build_features(frame,good).set_index("game_id")
        # Current target's PBP missing or future modified must not affect target.
        altered = {k:v for k,v in good.items() if k not in ("target","future")}
        b = m.build_features(frame,altered).set_index("game_id")
        pd.testing.assert_series_equal(a.loc["target"],b.loc["target"])
        self.assertTrue(a.loc["target","eligible"])
        self.assertTrue(b.loc["future","eligible"])
        # Appending a later outcome cannot affect earlier feature rows.
        c = m.build_features(frame[frame.game_id!="future"],good).set_index("game_id")
        pd.testing.assert_series_equal(a.loc["target"],c.loc["target"])
        # Same-day inputs have no effect even if deliberately duplicated team in a synthetic slate.
        duplicate_day = game("same","2025-09-28",away="BUF",hs=90)
        d = m.games_frame(pd.DataFrame(games+[duplicate_day]))
        e = m.build_features(d,good).set_index("game_id")
        pd.testing.assert_series_equal(a.loc["target"],e.loc["target"])

    def test_adjustment_sign_and_play_weight(self):
        raw = {("off","dropback"):(20,np.array([4.,10.]))}
        # Opponent historically allows unusually high EPA/success.
        opp = [{"season":2025,"raw":{("def","dropback"):(100,np.array([50.,80.]))}}]
        adj = m.adjusted_stats(raw,opp,2025)
        self.assertLess(adj[("off","dropback")][1][0],4.)
        self.assertLess(adj[("off","dropback")][1][1],10.)
        self.assertEqual(adj[("off","dropback")][0],20)

    def test_joint_score_and_push(self):
        train=pd.DataFrame([dict(game_type="REG",home_score=24,away_score=21,f=0.),
                            dict(game_type="REG",home_score=21,away_score=21,f=0.),
                            dict(game_type="REG",home_score=17,away_score=24,f=0.)])
        reg=m.score_distribution(train,{"game_type":"REG","f":0.},["f"])
        self.assertAlmostEqual(sum(reg.values()),1.)
        out=m.distribution_summary(reg)
        self.assertAlmostEqual(out["ml"][1],1/3)
        self.assertAlmostEqual(out["spreads"]["-3.0"][1],1/3)
        self.assertEqual(out["spreads"]["2.5"][1],0.)
        self.assertAlmostEqual(sum(out["spreads"]["7.0"]),1.)
        post=m.score_distribution(train,{"game_type":"WC","f":0.},["f"])
        self.assertNotIn((21,21),post)
        self.assertAlmostEqual(sum(post.values()),1.)

    def test_fold_train_seasons_and_common_cohort(self):
        # Small deterministic synthetic run: test season used only as query.
        features=[]
        for season in (2023,2024,2025):
            for i in range(6):
                row=dict(game_id=f"{season}-{i}",season=season,date=f"{season}-09-01",
                         home="KC",away="SEA",game_type="REG",home_score=24 if i%2 else 17,
                         away_score=21,eligible=True,elo=.55)
                row.update({c:float(i) for cols in m.VARIANTS.values() for c in cols})
                features.append(row)
        data=pd.DataFrame(features)
        with patch.object(m,"MIN_TRAIN",4):
            folds, pred, rel=m.evaluate(data,[2024,2025])
        self.assertEqual([f["eligible_test"] for f in folds],[6,6])
        self.assertEqual([f["train"] for f in folds],[6,12])
        self.assertEqual([r["training_max_season"] for r in pred],[2023]*6+[2024]*6)
        self.assertTrue(all("elo_decisive_only" in f["metrics"] for f in folds))
        self.assertTrue(rel)

    def test_schema_identity_and_early_kickoff(self):
        g=game("g","2025-09-07",home="LA",away="JAC")
        frame=m.games_frame(pd.DataFrame([dict(g,gametime="06:00")]))
        self.assertFalse(frame.iloc[0].pregame_cutoff_valid)
        self.assertEqual(frame.iloc[0].home_team,"LAR")
        with self.assertRaises(ValueError):
            m.games_frame(pd.DataFrame([g,dict(g,home_score=10)]))


if __name__=="__main__":
    unittest.main()
