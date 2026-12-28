import csv
from datetime import datetime,timezone
import io
import unittest
from tennis.technical_source_coverage import REQUIRED, parse, get_counts, scoreline, audit, match_history, name

NOW=datetime(2026,12,28,12,tzinfo=timezone.utc)

def source(i=1):
    raw=dict(tourney_id="2026-1",tourney_date="20260119",match_num=str(i),surface="Hard",
             winner_id="X"+str(i),loser_id="Y"+str(i),winner_name="A"+str(i),loser_name="B"+str(i),
             score="6-4 7-6(4)",best_of="3",round="R32")
    for side in ("w","l"):
        raw.update({side+"_"+k:v for k,v in dict(svpt="100",**{"1stIn":"60","1stWon":"40","2ndWon":"20"},
                 ace="5",df="4",bpSaved="3",bpFaced="5").items()})
    return raw

def csv_bytes(rows):
    out=io.StringIO();w=csv.DictWriter(out,fieldnames=sorted(REQUIRED))
    w.writeheader();w.writerows(rows);return out.getvalue().encode()

def espn(i=1,edition="1-2026"):
    return dict(id="ATP:"+str(i),league="ATP",sport="tennis",source_event_id=str(i),
                tournament_id=edition,tournament_name="Australian Open",
                home="B"+str(i),away="A"+str(i),home_player_id="b"+str(i),away_player_id="a"+str(i),
                winner_player_id="a"+str(i),home_sets=[4,6],away_sets=[6,7],
                start_utc="2026-01-20T12:00:00Z")

class Coverage(unittest.TestCase):
    def test_counts_and_breaks(self):
        r=get_counts(source())
        self.assertEqual(r["w"]["bp_converted"],2)
        self.assertEqual(r["l"]["bp_opportunities"],5)
        self.assertEqual(r["w"]["serve_points"],100)
        x=source();x["l_bpSaved"]="6"
        with self.assertRaises(ValueError):get_counts(x)
    def test_score_invalid(self):
        for s in ("6-4 RET","6-4 6-0 6-0","4-6 4-6","6-4 10-8","6-4 W/O"):
            self.assertIsNone(scoreline(s,3))
        self.assertEqual(scoreline("6-4 7-6(4)",3),((6,4),(7,6)))
    def test_consensus_and_coverage(self):
        raw=csv_bytes([source(i) for i in (1,2,3)])
        h=[espn(i) for i in (1,2,3)]
        r=audit(raw,2026,h,NOW)
        self.assertEqual(r["candidate_matches_after_consensus"],3)
        self.assertEqual(r["match_with_serve_return"],3)
        self.assertEqual(r["strict_historical_technical_samples"],0)
    def test_no_duplicate_or_ambiguous(self):
        data,c=parse(csv_bytes([source(),source(),source(2),source(3)]),2026)
        self.assertEqual(c["duplicate_identity_rows_excluded"],2)
        m,r=match_history(data,[espn(i) for i in (1,2,3)],NOW)
        self.assertFalse(m)
    def test_inconsistent_ids_or_edition(self):
        data,c=parse(csv_bytes([source(i) for i in (1,2,3)]),2026)
        h=[espn(1),espn(2),espn(3,edition="2-2026")]
        self.assertFalse(match_history(data,h,NOW)[0])
        h=[espn(i) for i in (1,2,3)]
        h[1]["away_player_id"]=h[0]["away_player_id"];h[1]["winner_player_id"]=h[0]["away_player_id"]
        self.assertFalse(match_history(data,h,NOW)[0])
    def test_missing_no_fabrication(self):
        x=source();x["w_1stWon"]=""
        data,c=parse(csv_bytes([x]),2026)
        self.assertIsNone(data[0]["stats"]["w"]["first_won"])
        x["w_1stIn"]="101"
        data,c=parse(csv_bytes([x]),2026)
        self.assertIsNone(data[0]["stats"])
        self.assertEqual(c["invalid_counts"],1)
    def test_name(self):
        self.assertEqual(name("  Félix Auger-Aliassime "), "felix auger aliassime")
        self.assertNotEqual(name("A. Rublev"),name("Andrey Rublev"))
    def test_date_and_surface(self):
        data,c=parse(csv_bytes([source(i) for i in (1,2,3)]),2026)
        h=[dict(espn(i),start_utc="2026-03-20T12:00:00Z") for i in (1,2,3)]
        self.assertFalse(match_history(data,h,NOW)[0])
        data[0]["surface"]="clay"
        h=[espn(i) for i in (1,2,3)]
        self.assertFalse(match_history(data,h,NOW)[0])
