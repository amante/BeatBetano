import sys
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
import io
import tempfile
import json

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from frontend.collect_daily import collect
from frontend.merge_daily_history import merge
from tennis.scoreboard import parse_scoreboard
from tennis.player_elo import build_source
from tennis.backfill_history import _request, main

OBS = "2026-12-20T23:00:00Z"
CUT = "2026-12-21T00:00:00Z"

def match(id="1", day="20", winner=True):
    return {"id":id,"date":f"2026-12-{day}T15:00:00Z",
            "status":{"type":{"name":"STATUS_FINAL","completed":True}},
            "competitors":[{"athlete":{"id":"a","displayName":"A"},"winner":winner},
                           {"athlete":{"id":"b","displayName":"B"},"winner":not winner}]}

def payload(*matches,tour="ATP"):
    return {"events":[{"id":"t-2026","date":"2026-12-18T00:00Z","name":"Test",
                       "groupings":[{"grouping":{"displayName":"Men's Singles" if tour=="ATP" else "Women's Singles"},"competitions":list(matches)},
                                    {"grouping":{"displayName":"Men's Doubles"},"competitions":[match("D")]}]}]}

def rows(*matches,tour="ATP",observed=OBS):
    return parse_scoreboard(payload(*matches,tour=tour),tour,observed)[0]

class TennisCaptureTests(unittest.TestCase):
    def test_nested_and_draw_filter(self):
        r, errors = parse_scoreboard(payload(match("1"),match("2")),"ATP",OBS)
        self.assertEqual(errors,[])
        self.assertEqual([x["id"] for x in r],["ATP:1","ATP:2"])
        self.assertEqual(r[0]["start_utc"],match()["date"])
        self.assertEqual(r[0]["tournament_id"],"t-2026")
        self.assertEqual(r[0]["available_at_utc"],OBS)

    def test_real_espn_competitor_id_and_mixed_draws(self):
        # ESPN Wimbledon July 2026 schema: competitor.id+uid, athlete has name but no id.
        def actual(mid, ids):
            m=match(mid)
            for player, identity in zip(m["competitors"],ids):
                player["id"]=identity
                player["uid"]="s:850~l:851~a:"+identity
                player["type"]="athlete"
                player["athlete"].pop("id")
            return m
        men=actual("179877",["13489","3110"])
        women=actual("180003",["4291","5168"])
        data=payload(men)
        data["events"][0]["groupings"].append(
            {"grouping":{"slug":"womens-singles","displayName":"Women's Singles"},
             "competitions":[women]})
        a,issues=parse_scoreboard(data,"ATP",OBS)
        b,issues_b=parse_scoreboard(data,"WTA",OBS)
        self.assertEqual(issues+issues_b,[])
        self.assertEqual([(x["id"],x["home_player_id"],x["away_player_id"]) for x in a],
                         [("ATP:179877","13489","3110")])
        self.assertEqual([(x["id"],x["home_player_id"],x["away_player_id"]) for x in b],
                         [("WTA:180003","4291","5168")])
        men["competitors"][0]["athlete"]["id"]="wrong"
        self.assertIn("conflicting athlete IDs",parse_scoreboard(data,"ATP",OBS)[1][0])
        men["competitors"][0]["athlete"].pop("id")
        men["competitors"][0]["uid"]="s:850~l:851~a:wrong"
        self.assertIn("UID",parse_scoreboard(data,"ATP",OBS)[1][0])

    def test_tour_namespace_and_first_final(self):
        a=rows(match())[0]
        b=rows(match(),tour="WTA")[0]
        duplicate=rows(match(),observed=CUT)[0]
        self.assertEqual(len(merge([a,b],[duplicate])),2)
        self.assertEqual(merge([a],[duplicate]),[a])
        flipped=match()
        flipped["competitors"].reverse()
        self.assertEqual(merge([a],rows(flipped,observed=CUT)),[a])

    def test_bad_status_and_empty_schema(self):
        m=match()
        m["status"]["type"]["description"]="Retired"
        row=rows(m)[0]
        self.assertFalse(row["normal_completion"])
        self.assertNotIn("available_at_utc",row)
        self.assertTrue(parse_scoreboard({"events":[{"id":"broken"}]},"ATP",OBS)[1])
        self.assertEqual(parse_scoreboard({"events":[]},"ATP",OBS),([],[]))

    def test_daily_parser_reports_partial(self):
        def fetch(url):
            if "tennis/atp" in url:
                return payload(match())
            if "tennis/wta" in url:
                return {"events":[{"id":"broken"}]}
            return {"events":[]}
        r=collect("2026-12-20",fetch)
        self.assertEqual(len(r["games"]),1)
        self.assertEqual(r["games"][0]["id"],"ATP:1")
        self.assertFalse(r["feeds"]["tennis"][1]["complete"])

    def test_backfill_filters_match_date(self):
        data=payload(match("1","19"),match("2","20"))
        with patch("tennis.backfill_history.urlopen",return_value=io.StringIO(json.dumps(data))) as req:
            r=_request("ATP",date(2026,12,20),date(2026,12,20))
        self.assertEqual([x["id"] for x in r],["ATP:2"])
        self.assertIn("20261129-20261220",req.call_args.args[0].full_url)

    def test_failed_source_still_writes_summary(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)
            with patch("sys.argv", ["backfill","--start-date","2026-07-01",
                       "--end-date","2026-07-14","--history",str(path/"history.json"),
                       "--summary",str(path/"summary.json")]), patch(
                       "tennis.backfill_history.collect",side_effect=RuntimeError("source failed")):
                with self.assertRaisesRegex(RuntimeError,"source failed"):
                    main()
            summary=json.loads((path/"summary.json").read_text())
            self.assertEqual(summary["status"],"failed")
            self.assertEqual(summary["error"],"source failed")
            self.assertFalse((path/"history.json").exists())

    def test_elo_gates_duplicates_future_and_retirement(self):
        fixture=dict(rows(match("NEXT", "19"))[0],start_utc="2026-12-22T15:00Z",completed=False)
        a=rows(match())[0]
        self.assertEqual(build_source([fixture],CUT,[a]*5)["events"][0]["prior_match_counts"]["player_a"],1)
        history=rows(*(match(str(i)) for i in range(5)))
        future=[dict(r,available_at_utc="2026-12-21T12:00Z",observed_at_utc="2026-12-21T12:00Z") for r in history]
        self.assertNotIn("elo_p_home",build_source([fixture],CUT,future)["events"][0])
        self.assertNotIn("elo_p_home",build_source([fixture],CUT,[dict(r,normal_completion=False) for r in history])["events"][0])
        source=build_source([fixture],CUT,history)
        self.assertAlmostEqual(source["events"][0]["elo_p_home"],.6463,places=5)
        self.assertEqual(source["model_provenance"]["training_cutoff_utc"],OBS)
        self.assertNotIn("elo_p_home",build_source([dict(fixture,start_utc=CUT)],CUT,history)["events"][0])

    def test_conflicting_final_quarantined(self):
        a=rows(match())[0]
        b=rows(match(winner=False),observed=CUT)[0]
        r=merge([a],[b])
        self.assertEqual(r[0]["status"],"STATUS_CONFLICT")
        self.assertFalse(r[0]["normal_completion"])

if __name__=="__main__":
    unittest.main()
