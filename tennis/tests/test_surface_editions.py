import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from tennis.surface_catalog import resolve, _INDEX, normalize
from tennis.surface_editions import VERIFIED_AT
from tennis import challenger as c
from tennis import retrospective as r
from test_surface_ctl import row

NOW=datetime(2027,1,3,tzinfo=timezone.utc)

def event(tour,year,name,tid="123"):
    return {"league":tour,"tournament_id":f"{tid}-{year}",
            "tournament_name":name,"start_utc":f"{year}-04-15T12:00:00Z"}

class EditionTest(unittest.TestCase):
    def test_year_specific_surface_change(self):
        for name, expected in [("Upper Austria Ladies Linz",("hard","clay")),
                               ("Livesport Prague Open",("clay","hard"))]:
            years=(2024,2026)
            self.assertEqual(tuple(resolve(event("WTA",y,name),NOW)["surface"] for y in years),expected)
        linz=resolve(event("WTA",2026,"Upper Austria Ladies Linz"),NOW)
        self.assertEqual(linz["court_setting"],"indoor")
        self.assertEqual(linz["source_tier"],"official")

    def test_source_fallback_and_tournament_setting(self):
        x=resolve(event("ATP",2025,"Rolex Paris Masters"),NOW)
        self.assertEqual((x["surface"],x["court_setting"],x["source_tier"]),("hard","indoor","official"))
        x=resolve(event("WTA",2025,"Megasaray Hotels Open 2"),NOW)
        self.assertEqual((x["surface"],x["court_setting"],x["source_tier"]),("clay",None,"fallback"))
        self.assertEqual(x["setting_scope"],"scheduled_tournament_not_actual_roof")

    def test_metadata_not_backdated_and_no_year_carryover(self):
        g=event("WTA",2025,"Megasaray Hotels Open 2")
        self.assertIsNone(resolve(g,VERIFIED_AT-timedelta(seconds=1)))
        self.assertIsNone(resolve(event("WTA",2027,"Megasaray Hotels Open 2"),NOW))
        self.assertIsNone(resolve(event("WTA",2026,"FAGE WTA Finals Indian Wells"),NOW))
        self.assertIsNone(resolve(event("ATP",2025,"Megasaray Hotels Open 2"),NOW))

    def test_surface_conflict_withheld(self):
        key=("ATP",2025,normalize("BNP Paribas Open"))
        with patch.dict(_INDEX,{key:[("hard","outdoor","a",1,VERIFIED_AT),
                                     ("clay","outdoor","b",2,VERIFIED_AT)]}):
            self.assertIsNone(resolve(event("ATP",2025,"BNP Paribas Open"),NOW))

    def test_setting_conflict_keeps_surface(self):
        key=("ATP",2025,normalize("BNP Paribas Open"))
        with patch.dict(_INDEX,{key:[("hard","outdoor","a",1,VERIFIED_AT),
                                     ("hard","indoor","b",2,VERIFIED_AT)]}):
            x=resolve(event("ATP",2025,"BNP Paribas Open"),NOW)
            self.assertEqual(x["surface"],"hard")
            self.assertIsNone(x["court_setting"])

    def test_retro_is_separate_and_cutoff_embargo(self):
        day=datetime(2025,1,6,tzinfo=timezone.utc)
        # Historical outcomes only observed long afterwards.
        rows=[row(i,start=day-timedelta(days=10+i),observed=NOW-timedelta(hours=2)) for i in range(8)]
        rows += [row(100,start=day-timedelta(days=1),observed=NOW-timedelta(hours=1)),
                 row(101,start=day+timedelta(hours=12),observed=NOW-timedelta(hours=1))]
        original=[dict(x) for x in rows]
        with patch.object(r,"_train_rows",wraps=r._train_rows) as train:
            out=r.evaluate_retrospective(rows,NOW)
        for call in train.call_args_list:
            selected,cutoff,meta=call.args
            self.assertTrue(all(c._moment(x["start_utc"])<cutoff-r.EMBARGO for x in selected))
            self.assertEqual(meta,NOW)
        self.assertFalse(out["point_in_time_verified"])
        self.assertFalse(out["automatic_promotion"])
        self.assertEqual(out["results"]["ATP"]["2025"]["four_way_common"]["combined"]["n"],2)
        self.assertEqual(c.evaluate(rows,NOW)["eligible_event_days"],0)
        self.assertEqual(rows,original)

if __name__ == "__main__":
    unittest.main()
