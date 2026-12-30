import unittest
from unittest.mock import patch
from collections import deque
import numpy as np
import pandas as pd
from validation import nfl_availability_692 as m


class AvailabilityTests(unittest.TestCase):
    def test_id_collision_excluded(self):
        p=pd.DataFrame({"pfr_id":["x","x","y","z"],"gsis_id":["1","2","3","4"]})
        self.assertEqual(m.id_lookup(p),{"y":"3","z":"4"})

    def test_late_injury_and_conflict_not_available(self):
        g=pd.DataFrame([dict(game_id="g",season=2024,week=1,home_team="KC",away_team="SEA",
                             date=pd.Timestamp("2024-09-08"),pregame_cutoff_valid=True)])
        def report(pid,status,stamp):
            return dict(season=2024,week=1,team="KC",gsis_id=pid,report_status=status,date_modified=stamp)
        d=pd.DataFrame([report("a","Questionable","2024-09-07T12:00:00Z"),
                        report("a","Out","2024-09-08T17:00:00Z"),
                        report("b","Out","2024-09-07T12:00:00Z"),
                        report("b","Active","2024-09-07T12:00:00Z"),
                        report("c","Out","2024-09-07T12:00:00")])
        x,a=m.report_index(d,g)
        self.assertEqual(x[("g","KC")],{"a":"QUESTIONABLE","b":"CONFLICT"})
        self.assertEqual(a["after_cutoff"],1)
        self.assertEqual(a["unmatched_or_untimed"],1)

    def test_incremental_exposure_and_return(self):
        h=[{"q":("QB",1.),"b":("QB",.1),"c":("CB",.9)}]*3+[{"b":("QB",1.),"c":("CB",.9)}]*3
        q={"q":[(30,9.)],"b":[(30,-3.)]}
        d,rows,ok=m.team_delta(h,{"q":"OUT","c":"DOUBTFUL"},{},q)
        self.assertTrue(ok)
        self.assertAlmostEqual(d["lost_QB"],.5)
        self.assertAlmostEqual(d["uncertain_CB"],.9)
        self.assertEqual(d["lost_CB"],0)
        # Active is explicit; unlisted is not a confirmed return.
        d,_,_=m.team_delta(h,{"q":"ACTIVE"},{"q":"OUT"},q)
        self.assertAlmostEqual(d["returned_QB"],.5)
        self.assertGreater(d["qb_quality_delta"],0)
        d,_,_=m.team_delta(h,{"c":"QUESTIONABLE"},{"q":"OUT"},q)
        self.assertEqual(d["returned_QB"],0)
        d,_,_=m.team_delta(h,{"q":"OUT"},{},q)
        self.assertEqual(d["out_count_QB"],1)

    def test_qb_quality_signed_and_unknown(self):
        h=[{"q":("QB",.9),"b":("QB",.1)}]*3
        d,rows,_=m.team_delta(h,{"q":"OUT"},{},{"q":[(30,-3.)],"b":[(30,9.)]})
        self.assertGreater(d["qb_quality_delta"],0)
        self.assertEqual(d["qb_quality_supported"],1)
        self.assertEqual(rows[0]["replacement_candidate"],"b")
        self.assertFalse(rows[0]["replacement_confirmed"])
        d,_,_=m.team_delta(h,{"q":"OUT"},{},{"q":[(10,3.)]})
        self.assertEqual(d["qb_quality_supported"],0)

    def test_current_snap_and_qb_do_not_leak(self):
        rows=[]
        for i in range(5):
            rows.append(dict(game_id=str(i),season=2024,home_team="KC",away_team="SEA",
                             date=pd.Timestamp("2024-09-01")+pd.Timedelta(days=i*7)))
        g=pd.DataFrame(rows)
        strengths=g[["game_id"]].copy()
        snaps={(str(i),t):{"q"+t:("QB",.9),"b"+t:("QB",.1)} for i in range(5) for t in ("KC","SEA")}
        reports={(str(i),t):{"q"+t:"OUT"} for i in range(5) for t in ("KC","SEA")}
        qb={str(i):{"qKC":(30,3.),"bKC":(30,-3.)} for i in range(5)}
        a,_=m.features(g,snaps,reports,qb,strengths)
        altered=dict(snaps);altered[("3","KC")]={"new":("QB",1.)}
        b,_=m.features(g,altered,reports,{**qb,"3":{"qKC":(30,100.)}},strengths)
        pd.testing.assert_series_equal(a.iloc[3],b.iloc[3])
        self.assertTrue(a.iloc[3].availability_eligible)
        self.assertFalse(a.iloc[2].availability_eligible)

    def test_paired_fold_calibration_and_ablation(self):
        rows=[]
        for s in (2022,2023,2024):
            for i in range(8):
                x=dict(game_id=f"{s}-{i}",season=s,date=f"{s}-09-01",home="KC",away="SEA",
                       home_score=24 if i%2 else 14,away_score=17,elo=.5+i*.02,epa_p=.5+i*.01)
                x.update({k:float(i%3) for k in m.COUNTS+m.EXPOSURE+m.EXTRA})
                rows.append(x)
        with patch.object(m,"MIN_TRAIN",4),patch.object(m,"MIN_TEST",4):
            folds,pred=m.evaluate(pd.DataFrame(rows),[2023,2024])
        self.assertEqual([x["train"] for x in folds],[8,16])
        self.assertEqual(len(pred),16)
        self.assertIn("epa_p_exposure_quality_matchup",folds[0]["delta_vs_calibrated"])

    def test_snap_coverage_gate_and_qb_scramble(self):
        g=pd.DataFrame([dict(game_id="g",home_team="KC",away_team="SEA")])
        rows=[];ids={}
        for i in range(22):
            pid=f"p{i}";ids[pid]=f"gs{i}"
            rows.append(dict(game_id="g",pfr_player_id=pid,team="KC",
                position="OL" if i<11 else "DB",offense_pct=1. if i<11 else 0.,
                defense_pct=0. if i<11 else 1.))
        good,audit=m.snap_index(pd.DataFrame(rows),g,ids)
        self.assertEqual(len(good[("g","KC")]),22)
        self.assertEqual(audit["missing_or_rejected_team_games"],1)
        bad,_=m.snap_index(pd.DataFrame(rows[:5]),g,ids)
        self.assertFalse(bad)
        p=pd.DataFrame([dict(game_id="g",play_type="run",qb_kneel=0,qb_spike=0,
                           qb_dropback=1,epa=.5,passer_player_id=None,rusher_player_id="q")])
        self.assertEqual(m.qb_index(p,{"g":{}})["g"]["q"],(1,.5))

    def test_ambiguous_secondary_is_not_specific(self):
        self.assertEqual(m.ROLE_MAP["DB"],"DB_OTHER")
        self.assertNotIn("NICKEL",m.ROLE_MAP)
        self.assertEqual(m.ROLE_MAP["CB"],"CB")


if __name__=="__main__":unittest.main()
