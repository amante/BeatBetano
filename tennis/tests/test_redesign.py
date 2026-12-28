import unittest
from datetime import datetime,timedelta,timezone
from unittest.mock import patch

from tennis import redesign as r
from tennis.challenger import _train_rows, forecast
from tennis.player_elo import _ratings
from tennis.surface_catalog import resolve
from test_surface_ctl import row

NOW=datetime(2027,1,3,tzinfo=timezone.utc)
CUTOFF=datetime(2026,12,27,tzinfo=timezone.utc)
def game(i,start=None,tour="ATP",name="Australian Open",winner="a"):
    return row(i,start=start or CUTOFF-timedelta(days=10+i),tour=tour,name=name,winner=winner,observed=NOW-timedelta(hours=1))

class RedesignTest(unittest.TestCase):
    def setUp(self):
        self.rows=sorted([game(i,winner="a" if i%4 else "b") for i in range(12)],key=lambda g:g["start_utc"])
        self.state=r.train_state(self.rows,CUTOFF,NOW)
        self.target=game(99,start=CUTOFF+timedelta(hours=3))

    def test_base_replay_and_symmetry(self):
        legacy=_train_rows(self.rows,CUTOFF,NOW)
        x=r.predict_features(self.target,self.state,CUTOFF,NOW)
        old=forecast(self.target,legacy,CUTOFF,metadata_as_of=NOW)
        self.assertAlmostEqual(x["base"],old["probabilities"]["base"],places=12)
        inv=r.predict_features({**self.target,"home_player_id":"b","away_player_id":"a"},
                               self.state,CUTOFF,NOW)
        self.assertTrue(all(abs(a+b)<1e-12 for a,b in zip(x["features"],inv["features"])))
        self.assertAlmostEqual(r.predict([.8,.5,.5,.2],x["features"])+
                               r.predict([.8,.5,.5,.2],inv["features"]),1.)

    def test_unknown_surface_and_thin_data_withhold(self):
        p=r.predict_features({**self.target,"tournament_name":"unverified"},self.state,CUTOFF,NOW)
        self.assertEqual(p["status"],"unknown_surface")
        self.assertIsNone(p["features"])
        self.assertIsNone(r.predict_features(self.target,r.train_state(self.rows[:3],CUTOFF,NOW),CUTOFF,NOW))

    def test_outcome_not_used_by_feature_function(self):
        p=r.predict_features(self.target,self.state,CUTOFF,NOW)
        q=r.predict_features({**self.target,"winner_player_id":"b"},self.state,CUTOFF,NOW)
        self.assertEqual(p,q)
        with self.assertRaises(ValueError):
            r.train_state(self.rows+[self.target],CUTOFF,NOW)

    def test_surface_offset_is_residual_not_absolute_elo(self):
        # One game from equal initial ratings: BASE K=24, latent surface K=12.
        g=game(30)
        s=r.train_state([g],CUTOFF,NOW)
        self.assertEqual(s["ratings"]["a"],1512)
        self.assertEqual(s["offsets"][("a","hard")],6)
        self.assertEqual(s["offsets"][("b","hard")],-6)
        self.assertEqual(s["surface_n"][("a","hard")],1)

    def test_level_classification_and_special_format(self):
        a=game(55,start=datetime(2025,6,1,tzinfo=timezone.utc),tour="WTA",name="Lexus Birmingham Open")
        b=game(56,start=datetime(2024,6,1,tzinfo=timezone.utc),tour="WTA",name="Lexus Birmingham Open")
        self.assertEqual(r.tournament_level(a,resolve(a,NOW)),"WTA125")
        self.assertEqual(r.tournament_level(b,resolve(b,NOW)),"WTA_main")
        x=r.predict_features({**self.target,"tournament_name":"Next Gen ATP Finals"},self.state,CUTOFF,NOW)
        self.assertEqual(x["status"],"special_format_excluded")

    def test_fit_rejects_2026_and_thin_segment(self):
        s={"year":2025,"features":(1.,.1,.1,0.),"y":1,"level":"WTA_main"}
        rows=[s]*r.MIN_FIT
        self.assertIsNone(r.fit(rows[:4],(0,1)))
        self.assertIsNone(r.fit(rows,(0,1,2,3)))
        with self.assertRaises(ValueError):
            r.fit(rows+[{**s,"year":2026}],(0,1,2))

    def test_regularized_fit_no_intercept_and_can_shrink(self):
        # Symmetric, deliberately overconfident raw predictor. Irrelevant
        # surface/CTL features are all zero; fitted weight remains zero.
        samples=[]
        for i in range(600):
            sign=1 if i%2 else -1
            y=int((i%10<6)==(sign==1))
            samples.append({"year":2025,"features":(3.*sign,0.,0.,0.),"y":y,"level":"ATP_other_verified"})
        config=r.fit(samples,(0,1,2))
        self.assertLess(config["weights"][0],1.)
        self.assertEqual(config["weights"][1:], [0.,0.,0.])
        self.assertEqual(config["fit_year"],2025)

    def test_collect_embargo_and_fit_frozen_under_2026_outcome_change(self):
        jan=datetime(2025,1,6,tzinfo=timezone.utc)
        rows=[game(i,start=jan-timedelta(days=10+i)) for i in range(12)]
        rows += [game(100,start=jan+timedelta(hours=6))]
        dec=datetime(2026,1,5,tzinfo=timezone.utc)
        rows += [game(200+i,start=dec-timedelta(days=10+i)) for i in range(12)]
        rows += [game(300,start=dec+timedelta(hours=6))]
        with patch.object(r,"train_state",wraps=r.train_state) as t:
            records,coverage=r.collect(rows,"ATP",NOW)
        for call in t.call_args_list:
            training,cutoff,clock=call.args
            self.assertTrue(all(r._moment(x["start_utc"])<cutoff-r.EMBARGO for x in training))
            self.assertEqual(clock,NOW)
        changed=[{**x,"winner_player_id":"b"} if x["id"]=="ATP:300" else x for x in rows]
        other,_=r.collect(changed,"ATP",NOW)
        self.assertEqual([s for s in records if s["year"]==2025],[s for s in other if s["year"]==2025])
        self.assertGreater(coverage["2026"]["common"],0)

    def test_overconfidence_and_block_interval(self):
        b=r.favorite_bins([(.9,0),(.1,1),(.95,1)])
        self.assertEqual(b[0]["n"],3)
        self.assertGreater(b[0]["overconfidence_gap"],.4)
        samples=[{"base":.7,"y":i%2,"week":str(i)} for i in range(12)]
        a=r.paired_interval(samples,[.6]*12,repetitions=40)
        self.assertEqual(a,r.paired_interval(samples,[.6]*12,repetitions=40))
        self.assertEqual(a["weeks"],12)

if __name__=="__main__":
    unittest.main()
