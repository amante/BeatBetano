import hashlib
import unittest
from nhl.nhlcom_primary_lineup_bridge import build, fixture_blocks, NHL_URL, ROTOWIRE_KIND
from nhl.alternate_lineup_sources_654 import dfo_parse,cbs_parse,DFO,CBS
from nhl.tests.test_lineup_fallback_653 import input_data
from nhl.lineup_fallback_653 import apply

AT="2026-12-19T15:00:00Z"
FIXTURE=dict(game_id="2026020567",away="BOS",home="NJD",start_utc="2026-12-19T17:00:00Z")
RAW=b"""<p>By NHL.com</p><p>December 18, 2026</p>
<h2>FRIDAY</h2><h2>BRUINS (19-14-1) at DEVILS (26-9-0)</h2><p>7 p.m. ET; TV</p>
<p>Bruins projected lineup</p><p>Old A -- Old B -- Old C</p><p>Devils projected lineup</p>
<h2>SATURDAY</h2><h2>BRUINS (19-14-1) at DEVILS (26-9-0)</h2><p>12 p.m. ET; MSGSN</p>
<p>Bruins projected lineup</p><p>First Player -- Second Player -- Third Player</p>
<p>Scratched: None</p><p>Injured: Fourth Player (upper body), Fifth Player (lower body)</p>
<p>Devils projected lineup</p><p>One -- Two -- Three</p><p>Status report</p>"""

class FixtureAttestation(unittest.TestCase):
    def test_next_day_section_not_publication_day_is_authority(self):
        rows, seen=fixture_blocks(RAW,"2026-12-18",FIXTURE)
        self.assertTrue(seen)
        self.assertIn("First Player", rows["BOS"]["lines"][0])
        self.assertEqual(rows["BOS"]["injured"],["Fourth Player","Fifth Player"])

    def test_no_wrong_match_clock_or_day(self):
        for changes in (dict(home="NYR"),dict(start_utc="2026-12-19T18:00:00Z"),dict(start_utc="2026-12-20T17:00:00Z")):
            self.assertIsNone(fixture_blocks(RAW,"2026-12-18",dict(FIXTURE,**changes))[0])
        self.assertIsNone(fixture_blocks(RAW.replace(b"SATURDAY",b"MONDAY"),"2026-12-18",FIXTURE)[0])

    def test_bridge_uses_raw_attested_next_day(self):
        report=dict(data_kind="source_readiness_only",official_predictions=0,date="2026-12-19",generated_at_utc=AT,games=[FIXTURE])
        obs=dict(source_url=NHL_URL,retrieved_at=AT,raw_sha256=hashlib.sha256(RAW).hexdigest(),blocks=[])
        result=build(report,dict(fixture_attested=False,observation=obs),dict(rosters=[]),RAW,dict(kind=ROTOWIRE_KIND,official=False,probabilities_modified=False,games=[]))
        self.assertFalse(result["publication_date_matches"])
        self.assertTrue(result["games"][0]["editorial_source"]["fixture_attested"])

class AlternateSources(unittest.TestCase):
    def roster(self):
        return dict(players=[dict(player_id=1,full_name="First Player",position_group="forward"),
                             dict(player_id=2,full_name="Second Player",position_group="defense"),
                             dict(player_id=3,full_name="Third Player",position_group="goalie")])
    def test_dfo_separate_roles_and_exclude_pp(self):
        raw=b"""<h1>Boston Bruins NHL Line Combinations</h1><p>Last updated: 2026-12-18T19:03:28.266Z</p>
        <h2>Forwards</h2><a href="/players/news/first-player/1">First Player</a>
        <h2>Defensive Pairings</h2><a href="/players/news/second-player/2">Second Player</a>
        <h2>1st Powerplay Unit</h2><a href="/players/news/third-player/3">Third Player</a>
        <h2>Goalies</h2><a href="/players/news/third-player/3">Third Player</a>"""
        rows=dfo_parse(raw,"BOS",self.roster(),AT)["players"]
        self.assertEqual([(x["player_id"],x["position_group"]) for x in rows],[(1,"forward"),(2,"defense"),(3,"goalie")])
        with self.assertRaises(ValueError):
            dfo_parse(raw,"BOS",self.roster(),"2026-12-21T15:00:00Z")
    def test_cbs_only_explicit_out_through_future_date(self):
        raw=b"""<h4>Boston</h4><table><tr><th>Player</th><th>Position</th><th>Updated</th><th>Injury</th><th>Injury Status</th></tr>
        <tr><td><span>F. Player</span><span>First Player</span></td><td>C</td><td>Fri, Dec 18</td><td>Upper Body</td><td>IR. Expected to be out until at least Dec 20</td></tr>
        <tr><td>Second Player</td><td>D</td><td>Fri, Dec 18</td><td>Undisclosed</td><td>Day-to-Day</td></tr>
        <tr><td>Third Player</td><td>G</td><td>Fri, Dec 18</td><td>Undisclosed</td><td>Expected to be out until at least Dec 19</td></tr></table>"""
        rows=cbs_parse(raw,{"BOS":self.roster()},AT)["BOS"]
        self.assertEqual([p["reported_status"] for p in rows],["IR",None,None])
    def test_cbs_does_not_override_primary_and_dfo_fills_gap(self):
        result,roster,depth=input_data()
        depth["games"][0]["teams"]["BOS"]["positions"]["C"].pop()
        src=dict(url=DFO+"boston-bruins/line-combinations",sha256="a"*64,captured_at_utc=AT)
        alt=dict(kind="nhl_alternate_lineup_sources_654",official=False,probabilities_modified=False,schedule_date="2026-12-19",
                 observations={"BOS":dict(source=src,data=dict(players=[dict(player_id=12,position_group="forward",identity_status="exact")]))})
        apply(result,roster,{},depth,{},alt)
        side=result["games"][0]["teams"]["BOS"]
        self.assertEqual(side["projected_skaters_identity_coverage"]["resolved"],18)
        self.assertTrue(any(p["personnel_source"]=="Daily Faceoff" for row in side["projected"]["forwards"] for p in row))
if __name__=="__main__":
    unittest.main()
