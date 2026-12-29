import csv
from datetime import date,timedelta
import hashlib
import io
import json
import unittest
from unittest.mock import patch

from soccer.history_684 import SOURCES
from soccer.history_685 import parse_csv, reconcile_season, bind_teams, build


def fixtures():
    teams=["Alpha FC","Bravo FC","Charlie FC","Delta FC"]
    sched=[[(0,1),(2,3)],[(0,2),(1,3)],[(0,3),(1,2)]]
    sched+= [[(a,b) for b,a in r] for r in sched]
    primary={"name":"Test League 2025/26","matches":[]}
    fallback=[]
    for rnd,pairs in enumerate(sched,1):
        for k,(a,b) in enumerate(pairs):
            d=date(2025,8,1)+timedelta(days=2*rnd+k)
            hg,ag=(a+1,b+1)
            primary["matches"].append(dict(round=f"Matchday {rnd}",date=d.isoformat(),
                 team1=teams[a],team2=teams[b],score={"ft":[hg,ag]}))
            fallback.append(["E0",d.strftime("%d/%m/%Y"),f"club {a}",f"club {b}",
                             str(hg),str(ag),"H" if hg>ag else "A","99.999"])
    primary["matches"][0]["score"]={"ht":[0,0]}
    return primary,fallback


def csv_bytes(rows):
    out=io.StringIO()
    w=csv.writer(out)
    w.writerow(["Div","Date","HomeTeam","AwayTeam","FTHG","FTAG","FTR","B365H"])
    w.writerows(rows)
    return out.getvalue().encode()


class HistoryFallbackTests(unittest.TestCase):
    def run_case(self,change=None,failure=False):
        primary,secondary=fixtures()
        if change:
            change(primary,secondary)
        a=json.dumps(primary).encode();b=csv_bytes(secondary)
        def fetch(url):
            if failure:raise OSError("offline")
            return b
        with patch.dict(SOURCES,{"eng.1":("en.1",("Test League",),4)}):
            report,games=reconcile_season("eng.1",2025,lambda _:a,fetch)
        return report,games,a,b

    def test_recovers_only_missing_with_source_digests(self):
        report,games,a,b=self.run_case()
        self.assertEqual(report["primary_games"],11)
        self.assertEqual(report["recovered_games"],1)
        self.assertEqual(report["status"],"complete_candidate")
        self.assertEqual(report["fallback_status"],"reconciled")
        self.assertEqual(len(games),12)
        recovered=[g for g in games if g["recovered_with_fallback"]]
        self.assertEqual(len(recovered),1)
        self.assertEqual(recovered[0]["source_sha256"],hashlib.sha256(b).hexdigest())
        self.assertEqual(recovered[0]["primary_fixture_sha256"],hashlib.sha256(a).hexdigest())
        self.assertEqual((recovered[0]["hg"],recovered[0]["ag"]),(1,2))
        self.assertFalse(report["training_approved"])
        self.assertNotIn("99.999",json.dumps(games))
        self.assertNotIn("B365H",json.dumps(games))

    def test_missing_fixture_on_wrong_date_remains_incomplete(self):
        r,g,_,_=self.run_case(lambda p,s:s[0].__setitem__(1,"01/09/2025"))
        self.assertEqual(r["fallback_status"],"incomplete_after_reconciliation")
        self.assertEqual(r["remaining_missing_scores"],1)
        self.assertFalse(g)

    def test_existing_result_conflict_is_not_overwritten(self):
        def conflict(p,s):
            s[1][4]="20";s[1][6]="H"
        r,g,_,_=self.run_case(conflict)
        self.assertEqual(r["fallback_status"],"unavailable_or_quarantined")
        self.assertFalse(g)

    def test_wrong_league_duplicate_and_invalid_result(self):
        for change in (lambda p,s:s[0].__setitem__(0,"E1"),
                       lambda p,s:s.append(s[0]),
                       lambda p,s:s[0].__setitem__(6,"H")):
            r,g,_,_=self.run_case(change)
            self.assertEqual(r["fallback_status"],"unavailable_or_quarantined")
            self.assertFalse(g)

    def test_offline_fallback_does_not_publish(self):
        r,g,_,_=self.run_case(failure=True)
        self.assertEqual(r["fallback_status"],"unavailable_or_quarantined")
        self.assertEqual(r["recovered_games"],0)
        self.assertFalse(g)

    def test_complete_primary_does_not_call_fallback(self):
        r,g,_,_=self.run_case(lambda p,s:p["matches"][0].update(score={"ft":[1,2]}),failure=True)
        self.assertEqual(r["fallback_status"],"not_needed")
        self.assertEqual(len(g),12)

    def test_legacy_array_requires_exact_independent_score(self):
        r,g,_,_=self.run_case(lambda p,s:p["matches"][0].update(score=[1,2]))
        self.assertEqual(r["fallback_status"],"reconciled")
        self.assertEqual(r["recovered_games"],1)
        self.assertEqual(len(g),12)
        r,g,_,_=self.run_case(lambda p,s:p["matches"][0].update(score=[0,0]))
        self.assertEqual(r["fallback_status"],"unavailable_or_quarantined")
        self.assertFalse(g)

    def test_ambiguous_identity_is_rejected(self):
        p,s=fixtures()
        parsed=parse_csv(csv_bytes(s),"eng.1",2025)
        for (h,a),val in list(parsed.items()):
            parsed["clone "+h,"clone "+a]=val
        with self.assertRaisesRegex(ValueError,"ambiguous"):
            bind_teams(p["matches"],parsed)

if __name__=="__main__":unittest.main()
