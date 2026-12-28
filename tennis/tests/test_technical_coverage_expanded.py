import csv
import io
import unittest
from tennis.tests.test_technical_source_coverage import NOW, espn, source, csv_bytes
from tennis.technical_source_coverage import parse
from tennis.technical_coverage_expanded import (CITO_MAP,MATCH_FIELDS,STATS_FIELDS,cito_parse,
    qualifying_round,expanded,crosswalk,full,consistent)

def make_csv(records,fields):
    s=io.StringIO();w=csv.DictWriter(s,fieldnames=sorted(fields));w.writeheader();w.writerows(records)
    return s.getvalue().encode()

def fixture(i=1):
    r=source(i)
    m=dict(match_id=str(i),tournament_id="2026-1",tour="ATP",tier="ATP 250",surface="Hard",
           match_date="2026-01-20",round="R32",best_of="3",winner_id=r["winner_id"],loser_id=r["loser_id"],
           winner_name=r["winner_name"],loser_name=r["loser_name"],score_raw=r["score"],outcome="COMPLETED")
    s={k:m[k] for k in STATS_FIELDS if k in m}
    s.update({f"{side}_{v}":r[f"{side}_{k}"] for side in ("w","l") for k,v in CITO_MAP.items()})
    return m,s

def get_cito(pairs):
    d,a=cito_parse(make_csv([m for m,s in pairs],MATCH_FIELDS),make_csv([s for m,s in pairs],STATS_FIELDS))
    return d.get(("ATP",2026),[]),a

class Expanded(unittest.TestCase):
    def test_phase(self):
        for x in ("Qualifying Round 1","Qualification - 2nd Round","Q1"):
            self.assertTrue(qualifying_round(x))
        for x in ("QF","Quarterfinal","Round of 16",None):
            self.assertFalse(qualifying_round(x))
    def test_cito_schema_and_identity(self):
        r,a=get_cito([fixture(i) for i in (1,2,3)])
        self.assertEqual(len(r),3);self.assertTrue(all(full(x) for x in r))
        m,s=fixture();s["winner_id"]="bad"
        r,a=get_cito([(m,s)])
        self.assertFalse(r);self.assertEqual(a["boxscore_identity_conflict"],1)
    def test_duplicate_stats(self):
        m,s=fixture();r,a=get_cito([(m,s),(m,s)])
        self.assertFalse(r);self.assertEqual(a["stats_duplicate_rows"],2)
    def test_cito_exact_date(self):
        c,a=get_cito([fixture(i) for i in (1,2,3)])
        h=[dict(espn(i),start_utc="2026-01-24T10:00:00Z") for i in (1,2,3)]
        self.assertFalse(crosswalk(c,h,NOW,actual_dates=True)[0])
    def test_qualifying_not_main(self):
        t,_=parse(csv_bytes([source(i) for i in (1,2,3)]),2026)
        h=[dict(espn(i),round="Round of 32") for i in (1,2,3)]
        self.assertFalse(crosswalk(t,h,NOW,qualifiers=True)[0])
        h=[dict(r,round="Qualifying Round 1") for r in h]
        self.assertEqual(len(crosswalk(t,h,NOW,qualifiers=True)[0]),3)
    def test_disjoint_rights_and_overlap(self):
        c,a=get_cito([fixture(i) for i in (1,2,3)])
        t,_=parse(csv_bytes([source(i) for i in (1,2,3)]),2026)
        h=[dict(espn(i),round="Qualifying Round 1") for i in (1,2,3)]
        r=expanded(h,[],t,c,NOW)
        self.assertEqual(r["counts"]["union_full"],3)
        self.assertEqual(r["counts"]["cito_cc_by_full"],3)
        self.assertEqual(r["counts"]["qualifying_incremental_full"],3)
        self.assertEqual(r["strict_point_in_time_technical_matches"],0)
        c[0]["stats"]["w"]["aces"]+=1
        r=expanded(h,[],t,c,NOW)
        self.assertEqual(r["counts"]["cross_provider_stat_conflict"],1)
        self.assertEqual(r["counts"]["union_full"],2)
    def test_no_fabrication(self):
        m,s=fixture();s["w_1st_won"]=""
        c,a=get_cito([(m,s)])
        self.assertFalse(full(c[0]))
    def test_odds_not_retained(self):
        m,s=fixture()
        m["winner_close_odds"]="99"
        data,a=cito_parse(make_csv([m],MATCH_FIELDS|{"winner_close_odds"}),make_csv([s],STATS_FIELDS))
        self.assertNotIn("winner_close_odds",data[("ATP",2026)][0])
