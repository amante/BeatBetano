import copy
from datetime import datetime,timezone
import unittest
from tennis.integrated_shadow import read_config,predict_one,state_for,attach
from tennis.player_elo import build_source
from tennis.tests.test_technical_level import row

NOW=datetime(2026,12,28,12,tzinfo=timezone.utc)

def fixture(a="a",b="b"):
    return dict(row(a=a,b=b),id="ATP:future",source_event_id="future",
                start_utc="2027-01-20T10:00:00Z",tournament_id="1-2027",
                home=a,away=b,completed=False,normal_completion=False,status="STATUS_SCHEDULED")

def history():
    out=[]
    for i in range(8):
        for j,p in enumerate(("a","b")):
            r=row(str(i*2+j),p,"opponent"+str(i*2+j))
            r.update(start_utc=f"2026-11-{i+1:02d}T10:00:00Z",
                     available_at_utc=f"2026-11-{i+1:02d}T15:00:00Z",
                     settled_at_utc=f"2026-11-{i+1:02d}T15:00:00Z",
                     observed_at_utc=f"2026-11-{i+1:02d}T15:00:00Z")
            if p=="b":
                r["winner_player_id"]=r["away_player_id"];r["home_sets"]=[4,3];r["away_sets"]=[6,6]
            out.append(r)
    return out

class Integrated(unittest.TestCase):
    def test_frozen(self):
        c,sha=read_config()
        self.assertEqual(c["tours"]["ATP"]["hierarchical_weights"],[1.03125,.0625,0,0])
        self.assertEqual(c["tours"]["WTA"]["fit_n"],3444)
        self.assertEqual(len(sha),64)
    def test_no_technical_or_extrapolation(self):
        c,_=read_config()
        h=history()
        state=state_for(h,NOW,NOW)
        out=predict_one(dict(fixture(),tournament_name="UNKNOWN"),state,NOW,NOW,c)
        self.assertIsNotNone(out["probabilities"]["base"])
        self.assertIsNone(out["probabilities"]["hierarchical"])
        self.assertIsNone(out["probabilities"]["technical_only"])
        self.assertIsNone(out["probabilities"]["full_integrated"])
        self.assertIsNone(out["probabilities"]["base_calibrated"])
    def test_symmetry_and_base_unchanged(self):
        h=history()
        # Verified hard tournament in Nov; use explicit known event name and dates
        for r in h:r["tournament_name"]="US Open"
        g=fixture()
        c,_=read_config()
        s=state_for(h,NOW,NOW)
        p=predict_one(g,s,NOW,NOW,c)["probabilities"]
        q=predict_one(fixture("b","a"),s,NOW,NOW,c)["probabilities"]
        for key in p:
            if p[key] is not None:self.assertAlmostEqual(p[key]+q[key],1.)
        self.assertIsNotNone(p["hierarchical"])
        base=build_source([g],NOW.isoformat(),h)
        before=copy.deepcopy(base)
        after=attach(base,[g],h,NOW.isoformat())
        self.assertEqual(before["events"][0]["elo_p_home"],after["events"][0]["elo_p_home"])
        self.assertEqual(before["model_provenance"],after["model_provenance"])
        self.assertIsNone(after["events"][0]["integrated_tennis_shadow"]["probabilities"]["full_integrated"])
        self.assertEqual(after["events"][0]["integrated_tennis_shadow"]["status"],"partial_integrated_core_only")
    def test_tas_component_not_double_counted(self):
        c,_=read_config();g=fixture()
        h=history()
        for r in h:r["tournament_name"]="US Open"
        s,t=state_for(h,NOW,NOW)
        # Synthetic same-edition prior residuals to exercise the integration formula.
        t.tas[("a","1-2027")]=[.2,.2];t.tas[("b","1-2027")]=[-.2,-.2]
        result=predict_one(g,(s,t),NOW,NOW,c)
        self.assertEqual(result["components_applied"],["base_temperature","hierarchical_surface","tas"])
        self.assertGreater(result["probabilities"]["integrated_available"],result["probabilities"]["hierarchical"])
        self.assertIsNone(result["probabilities"]["full_integrated"])
    def test_past_and_missing_base(self):
        c,_=read_config()
        s=state_for([],NOW,NOW)
        self.assertIsNone(predict_one(dict(fixture(),start_utc=NOW.isoformat()),s,NOW,NOW,c)["probabilities"]["base"])
        self.assertIsNone(predict_one(fixture(),s,NOW,NOW,c)["probabilities"]["integrated_available"])
