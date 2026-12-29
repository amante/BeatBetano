import unittest
from unittest.mock import patch
from soccer.identity_688 import (club,normalize_history,resolve_fixture_team,replace_effects,effects,
                                 transfer_parameters,fixture_identity_audit,SOURCES)

def model(teams,attack=1.,defence=.5):
    return {"teams":dict(zip(teams,range(len(teams)))),"coefficients":[0.,0.]+[attack]*len(teams)+[defence]*len(teams),"trained_through":"2022-06-01"}

def season(y,a,b):
    s=f"{y}-{(y+1)%100:02}"
    return [{"competition_id":"por.1","season":s,"home":h,"away":v,"date":f"{y}-08-01","hg":1,"ag":0} for h,v in ((a,b),(b,a))]

class IdentityTests(unittest.TestCase):
    def test_aliases_do_not_merge_unrelated_teams(self):
        self.assertEqual(club("por.1","Sport Lisboa e Benfica"),"SL Benfica")
        self.assertEqual(club("por.1","Belenenses SAD"),"Belenenses SAD")
        self.assertEqual(club("fra.1","SL Benfica"),"SL Benfica")
        self.assertEqual(resolve_fixture_team("por.1","Casa Pia",{"por.1":{"Casa Pia AC"}}),"Casa Pia AC")
        self.assertIsNone(resolve_fixture_team("eng.1","Alpha",{"eng.1":{"Alpha FC"},"eng.2":{"Alpha AFC"}}))
        self.assertEqual(resolve_fixture_team("eng.1","Hull City",{"eng.2":{"Hull City AFC"}}),"Hull City AFC")

    def test_alias_across_seasons_and_reject_coexistence(self):
        rows=season(2021,"Boavista","Other")+season(2022,"Boavista FC","Other")
        m={"sources":[{"competition_id":"por.1","season":s,"status":"complete_candidate"} for s in ("2021-22","2022-23")]}
        with patch.dict(SOURCES,{"por.1":("pt",(),2)},clear=True):
            new,audit=normalize_history(m,rows)
            self.assertEqual(audit["por.1"]["merged_aliases"],1)
            self.assertEqual(len(new),4)
            with self.assertRaisesRegex(ValueError,"coexist"):
                normalize_history({"sources":m["sources"][:1]},season(2021,"Boavista","Boavista FC"))

    def test_transfer_uses_only_earlier_destination(self):
        old=[f"club{i}" for i in range(4)]
        ms={("eng.2",2021):model(old),("eng.1",2021):model(["existing"]),
            ("eng.1",2022):model(old,0.1,0.2),("eng.2",2022):model(["new"])}
        p=transfer_parameters(ms,"eng.2","eng.1",2023)
        self.assertEqual(p["n"],4)
        self.assertEqual(p["latest_destination_year"],2022)
        self.assertAlmostEqual(p["attack_offset"],-.4)
        ms["eng.1",2023]=model(["new"],100,100)
        self.assertEqual(p,transfer_parameters(ms,"eng.2","eng.1",2023))
        self.assertIsNone(transfer_parameters(ms,"eng.2","eng.1",2022))

    def test_effects_preserved_for_non_transition_teams(self):
        base=model(["X","Y"])
        changed=replace_effects(base,{"Y":(.2,.3),"Z":(.5,.7)})
        self.assertEqual(effects(changed,"X"),effects(base,"X"))
        self.assertEqual(effects(changed,"Y"),(.2,.3))
        self.assertEqual(effects(changed,"Z"),(.5,.7))
        self.assertNotIn("Z",base["teams"])

if __name__=="__main__":unittest.main()
