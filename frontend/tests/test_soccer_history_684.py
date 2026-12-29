import json
import unittest
from unittest.mock import patch
from soccer.history_684 import audit_season, build, SOURCES, REVISION


def fixture():
    matches=[]
    for round_no,(home,away) in enumerate([("A","B"),("B","A")],1):
        matches.append(dict(round=f"Matchday {round_no}",date=f"2025-08-0{round_no}",
                            team1=home,team2=away,score={"ft":[2,1]}))
    return {"name":"Test League 2025/26","matches":matches}


class HistoryTests(unittest.TestCase):
    def audit(self,payload,slug="eng.2"):
        with patch.dict(SOURCES,{slug:("en.2",("Test League",),2)}):
            return audit_season(slug,2025,lambda url:json.dumps(payload).encode())

    def test_complete_and_pinned(self):
        report,rows=self.audit(fixture())
        self.assertEqual(report["status"],"complete_candidate")
        self.assertEqual(len(rows),2)
        self.assertIn(REVISION,report["source"])
        self.assertFalse(report["training_approved"])
        self.assertEqual(rows[0]["source_sha256"],report["sha256"])

    def test_missing_result_not_half_time(self):
        f=fixture();f["matches"][0]["score"]={"ht":[1,0]}
        report,rows=self.audit(f)
        self.assertEqual(report["status"],"incomplete")
        self.assertEqual(report["missing_scores"],1)
        self.assertEqual(rows,[])

    def test_playoffs_only_explicit(self):
        f=fixture();f["matches"][0]["round"]="Regular, Matchday 1"
        f["matches"].extend([dict(round="Playoffs"),dict(stage="Playoffs"),dict(round="Finals, Final")])
        report,rows=self.audit(f)
        self.assertEqual(report["excluded_playoffs"],3)
        self.assertEqual(len(rows),2)
        report,rows=self.audit(f,"eng.1")
        self.assertEqual(report["status"],"quarantined")
        self.assertFalse(rows)

    def test_wrong_identity_duplicates_invalid_scores_and_date(self):
        for change in (
            lambda f:f.update(name="Other League 2025/26"),
            lambda f:f["matches"].append(f["matches"][0]),
            lambda f:f["matches"][0]["score"].update(ft=[True,0]),
            lambda f:f["matches"][0]["score"].update(et=[3,1]),
            lambda f:f["matches"][0].update(date="2026-08-01"),
            lambda f:f["matches"][0].update(round="Unknown"),
        ):
            f=fixture();change(f)
            report,rows=self.audit(f)
            self.assertEqual(report["status"],"quarantined")
            self.assertEqual(rows,[])

    def test_source_failures_reported_without_activation(self):
        def fail(url):raise OSError("offline")
        manifest,rows=build(fail)
        self.assertEqual(len(manifest["coverage"]),38)
        self.assertEqual(manifest["statuses"],{"unavailable":40})
        self.assertFalse(manifest["model_activated"])
        self.assertEqual(rows,[])

if __name__=="__main__":unittest.main()
