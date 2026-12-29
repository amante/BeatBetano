import unittest
from collections import Counter
from datetime import date
from threading import Lock
from urllib.parse import parse_qs, urlparse

from frontend.collect_daily import collect, parse_event
from soccer.competitions import COMPETITIONS, LEGACY_SLUGS, BY_SLUG, validate_registry
from soccer.scoreboard_pool import collect_day, inspect_payload
from soccer.source_audit_683 import audit


def event(mid="100",day="27",home="Home",away="Away",completed=False):
    return {"id":mid,"date":f"2026-12-{day}T21:00Z","competitions":[
        {"status":{"type":{"name":"STATUS_FULL_TIME" if completed else "STATUS_SCHEDULED","completed":completed}},
         "competitors":[{"homeAway":"home","team":{"displayName":home},"score":"1" if completed else None},
                        {"homeAway":"away","team":{"displayName":away},"score":"0" if completed else None}]}]}


def parts(url):
    return url.split("/soccer/")[1].split("/")[0],parse_qs(urlparse(url).query)["dates"][0]


def payload(slug,events=()):
    return {"leagues":[{"slug":slug}],"events":list(events)}


class SoccerPoolTests(unittest.TestCase):
    def test_exact_pool(self):
        validate_registry()
        approved=set("eng.1 esp.1 ita.1 ger.1 fra.1 por.1 ned.1 bel.1 tur.1 sco.1 aut.1 gre.1 sui.1 den.1 nor.1 swe.1 pol.1 cze.1 eng.2 chi.1 usa.1 arg.1 bra.1 col.1 uru.1 ecu.1 par.1 per.1 mex.1 uefa.champions uefa.europa uefa.europa.conf conmebol.libertadores conmebol.sudamericana jpn.1 kor.1 ksa.1 aus.1".split())
        self.assertEqual(set(BY_SLUG),approved)
        self.assertEqual(sum(c.legacy for c in COMPETITIONS),8)
        self.assertEqual({c.slug for c in COMPETITIONS if c.predictor_status!="calendar_only"},{"eng.1"})
        self.assertEqual({c.slug for c in COMPETITIONS if c.kind=="domestic_second"},{"eng.2"})

    def test_identity_and_empty_distinction(self):
        self.assertEqual(inspect_payload(payload("eng.2"),"eng.2"),[])
        for bad in ({"events":[]},payload("eng.1"),{"leagues":[{"slug":"eng.2"}]}):
            with self.assertRaises(ValueError):
                inspect_payload(bad,"eng.2")

    def test_calendar_only_championship_and_preserved_legacy_names(self):
        def fetch(url):
            if "/soccer/" not in url:
                return {"events":[]}
            slug,d=parts(url)
            games=[event("1" if slug=="eng.1" else "2")] if slug in ("eng.1","eng.2") else []
            return payload(slug,games)
        result=collect("2026-12-27",fetch)
        self.assertEqual(len(result["feeds"]["soccer"]),38)
        self.assertEqual(len(result["games"]),2)
        self.assertEqual(result["errors"],[])
        games={g["competition_id"]:g for g in result["games"]}
        self.assertEqual(games["eng.1"]["league"],"Premier League")
        self.assertEqual(games["eng.2"]["league"],"Championship")
        self.assertEqual(games["eng.2"]["predictor_status"],"calendar_only")
        self.assertNotIn("probabilities",games["eng.2"])
        self.assertTrue(games["eng.2"]["observed_at_utc"])

    def test_error_isolated_and_cross_league_collision_quarantined(self):
        def fetch(url):
            slug,d=parts(url)
            if slug=="sui.1":raise OSError("source down")
            if slug=="pol.1":return payload("eng.1",[event("wrong")])
            return payload(slug,[event("same")] if slug in ("eng.1","eng.2") else
                           [event("ok")] if slug=="ned.1" else [])
        games,feeds,errors=collect_day("2026-12-27",fetch,parse_event)
        self.assertEqual([g["id"] for g in games],["ok"])
        indexed={f["competition_id"]:f for f in feeds}
        for slug in ("eng.1","eng.2","sui.1","pol.1"):
            self.assertFalse(indexed[slug]["complete"])
        self.assertTrue(indexed["ned.1"]["complete"])
        self.assertTrue(indexed["aus.1"]["complete"])
        self.assertTrue(errors)

    def test_shared_date_cache_and_chile_filter(self):
        calls=Counter();lock=Lock()
        def fetch(url):
            slug,d=parts(url)
            with lock:calls[(slug,d)]+=1
            rows=[event("day27","27"),event("day28","28")] if slug=="eng.2" else []
            return payload(slug,rows)
        cache={}
        g1,_,_=collect_day("2026-12-27",fetch,parse_event,cache)
        g2,_,_=collect_day("2026-12-28",fetch,parse_event,cache)
        self.assertEqual(len(calls),38*4)
        self.assertTrue(all(v==1 for v in calls.values()))
        self.assertEqual([x["id"] for x in g1],["day27"])
        self.assertEqual([x["id"] for x in g2],["day28"])

    def test_audit_statuses_without_guessing(self):
        def fetch(url):
            slug,d=parts(url)
            self.assertRegex(d,r"^\d{8}$")
            if slug=="kor.1":return {"events":[]}
            if slug=="eng.2":return payload(slug,[event()])
            return payload(slug)
        r=audit(date(2026,12,28),fetch)
        self.assertEqual(r["approved_competitions"],38)
        self.assertEqual(r["new_predictors_enabled"],0)
        self.assertEqual(r["statuses"],{"verified_empty_sample":36,"verified_with_events":1,"unavailable_or_unverified":1})
        self.assertFalse(r["odds_used"])
        self.assertEqual(len(r["sample_dates"]),4)
        self.assertEqual(next(x for x in r["sources"] if x["competition_id"]=="eng.2")["events"],1)

    def test_audit_partial_is_not_verified(self):
        def fetch(url):
            slug,d=parts(url)
            if slug=="eng.2" and d=="20261228":raise OSError("HTTP 400")
            return payload(slug)
        r=audit(date(2026,12,28),fetch)
        row=next(x for x in r["sources"] if x["competition_id"]=="eng.2")
        self.assertEqual(row["status"],"partial_response")
        self.assertEqual(row["successful_days"],3)
if __name__=="__main__":unittest.main()
