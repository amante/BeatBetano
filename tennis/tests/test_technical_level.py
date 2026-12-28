import unittest
from datetime import datetime, timezone
from tennis.technical_evidence import counts, ratios, evidence, visible_evidence, inspect_scoreboard
from tennis.technical_level import game_share, TASState, forecast

NOW=datetime(2026,12,28,12,tzinfo=timezone.utc)
def row(mid="1",a="a",b="b",tid="1-2026",winner="a"):
    return dict(id="ATP:"+mid,sport="tennis",league="ATP",source_event_id=mid,tournament_id=tid,
                tournament_name="Australian Open",home_player_id=a,away_player_id=b,winner_player_id=winner,
                start_utc="2026-01-20T10:00:00Z",available_at_utc="2026-01-20T15:00:00Z",
                settled_at_utc="2026-01-20T15:00:00Z",observed_at_utc="2026-01-20T15:00:00Z",
                completed=True,normal_completion=True,status="STATUS_FINAL",home_sets=[6,6],away_sets=[4,3])

def raw():
    return dict(tour="ATP",match_id="1",tournament_id="1-2026",winner_id="a",
                source_url="https://www.atptour.com/en/scores/stats-centre/archive/example",
                scope="completed_match",reviewed=True,
                players={"a":dict(serve_points=100,first_in=60,first_won=45,second_won=20,
                                  aces=7,double_faults=4,bp_converted=3,bp_opportunities=5),
                         "b":dict(serve_points=90,first_in=50,first_won=30,second_won=20,
                                  aces=3,double_faults=7,bp_converted=2,bp_opportunities=6)})

class Technical(unittest.TestCase):
    def test_counts(self):
        for bad in ({"serve_points":10,"first_in":11},{"serve_points":100,"first_in":70,"second_won":28,"double_faults":3},
                    {"first_won":70.5},{"bp_converted":2,"bp_opportunities":1},{"aces":True}):
            with self.assertRaises(ValueError): counts(bad)
    def test_ratios(self):
        x=raw()["players"]
        r=ratios(counts(x["a"]),counts(x["b"]))
        self.assertEqual(r["return_won"],(40,90))
        self.assertEqual(r["second_won"],(20,40))
        self.assertEqual(r["bp_saved"],(4,6))
        self.assertIsNone(ratios(counts({}),counts({}))["serve_won"])
    def test_no_backdating_and_conflict(self):
        e=evidence(row(),raw(),NOW.isoformat())
        self.assertIsNone(visible_evidence([e],row(),NOW))
        from datetime import timedelta
        later=NOW+timedelta(seconds=1)
        self.assertIsNotNone(visible_evidence([e],row(),later))
        x=raw(); x["players"]["a"]["aces"]=8
        e2=evidence(row(),x,NOW.isoformat())
        self.assertIsNone(visible_evidence([e,e2],row(),later))
        with self.assertRaises(ValueError): evidence(row(),raw(),"2026-01-20T11:00:00Z")
    def test_identity_scope(self):
        for k,v in (("winner_id","b"),("tournament_id","2-2026"),("scope","set"),("reviewed",False)):
            x=raw();x[k]=v
            with self.assertRaises(ValueError): evidence(row(),x,NOW.isoformat())
    def test_score(self):
        self.assertAlmostEqual(game_share(row()),12/19)
        for a,b in (([4,4],[2,0]),([6,6,6,6],[3,3,3,3]),([6,6],[4,7]),([6,6],[3,10])):
            self.assertIsNone(game_share(dict(row(),home_sets=a,away_sets=b)))
    def test_tas_edition_and_minimum(self):
        s=TASState()
        for i in range(5):
            s.add(row(str(i),"a","x"+str(i)),NOW)
            s.add(row(str(10+i),"b","y"+str(i),winner="b"),NOW)
        d,delta,n=s.predict(row())
        self.assertEqual(n,(5,5)); self.assertIsNotNone(delta)
        self.assertIsNone(s.predict(row(tid="2-2026"))[1])
        d2,reverse,_=s.predict(row(a="b",b="a",winner="b"))
        self.assertAlmostEqual(d,-d2);self.assertAlmostEqual(delta,-reverse)
    def test_no_technical_fabrication(self):
        target=dict(row(), start_utc="2027-01-05T10:00:00Z")
        p=forecast(target,[],[],NOW)
        self.assertIsNone(p["probabilities"]["technical_only"])
        self.assertIsNone(p["probabilities"]["joint"])
    def test_probe(self):
        self.assertEqual(inspect_scoreboard({"events":[{"competitions":[{"competitors":[{"statistics":[]}]}]}]}),{"competitors":1})
