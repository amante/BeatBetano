import copy
import json
import unittest
from nhl.special_teams_capture import collect,parse_counts,urls
from nhl.sporting_packages import build
from nhl.pulso_sporting_bridge_226 import bridge
from nhl.pulso_quantitative_signals_227 import compute
from nhl.tests import test_sporting_connections as fixtures


def stats():
    pp={'total':2,'data':[dict(seasonId=20262027,teamFullName=name,gamesPlayed=10,powerPlayGoalsFor=4,ppOpportunities=20) for name in ('Boston Bruins','Vegas Golden Knights')]}
    pk={'total':2,'data':[dict(seasonId=20262027,teamFullName=name,gamesPlayed=10,ppGoalsAgainst=3,timesShorthanded=15) for name in ('Boston Bruins','Vegas Golden Knights')]}
    return pp,pk


class SpecialTeamsCapture(unittest.TestCase):
    def test_real_counts_enter_existing_quantitative_signal(self):
        report,rosters,crosswalk,history=fixtures.SportingConnections().data();report['official_predictions']=0
        pp,pk=stats()
        def get(url):
            if url.endswith('/2026-11-02'):
                obj = {'currentDate':'2026-11-02','games':[{'gameState':'FUT','startTimeUTC':'2026-11-03T00:00:00Z'}]}
            else:
                obj={'currentDate':'2026-11-01','games':[{'gameState':'OFF'}]} if '/score/' in url else pp if '/powerplay?' in url else pk
            return json.dumps(obj).encode(),'2026-11-02T19:35:00Z'
        st,archive=collect(report,get)
        self.assertEqual(st['teams']['BOS']['powerplay_goals'],4)
        self.assertEqual(len(archive),4)
        self.assertTrue(st['cutoff_check_source']['url'].endswith('/2026-11-02'))
        packages,_=build(report,crosswalk,history,rosters,'2026-11-02T19:45:00Z',st)
        q=compute(bridge(report,crosswalk,{'rosters':rosters},'2026-11-02T19:45:00Z'),packages)
        signal=q['games']['2026020232']['teams']['BOS']['signals']['special_teams']
        self.assertEqual(signal['pp']['observed'],.2)
        self.assertEqual(signal['opponent_pp_allowed']['observed'],.2)
        self.assertFalse(st['probabilities_modified'])

    def test_unfinished_cutoff_day_blocks_all_stats_requests(self):
        report,*_=fixtures.SportingConnections().data();report['official_predictions']=0;calls=[]
        def get(url):
            calls.append(url)
            return json.dumps({'currentDate':'2026-11-01','games':[{'gameState':'LIVE'}]}).encode(),'2026-11-02T19:35:00Z'
        with self.assertRaises(ValueError):collect(report,get)
        self.assertEqual(len(calls),1)

    def test_wrong_season_incomplete_duplicate_and_bad_counts_rejected(self):
        for mutation in ('season','incomplete','duplicate','counts'):
            pp,pk=stats()
            if mutation=='season':pp['data'][0]['seasonId']=20252026
            if mutation=='incomplete':pp['total']=32
            if mutation=='duplicate':pp['data'][1]=copy.deepcopy(pp['data'][0])
            if mutation=='counts':pp['data'][0]['powerPlayGoalsFor']=21
            with self.assertRaises(ValueError):parse_counts(pp,pk,'20262027')

    def test_season_url_and_zero_opportunities_preserve_missing_rate(self):
        from urllib.parse import parse_qs, urlsplit
        for url in urls('2026-11-01','20262027').values():
            self.assertEqual(json.loads(parse_qs(urlsplit(url).query)["sort"][0]), [{"property":"teamId","direction":"ASC"}])
            self.assertEqual(parse_qs(urlsplit(url).query)['cayenneExp'],
                             ['gameTypeId=2 and seasonId<=20262027 and seasonId>=20262027'])
        pp,pk=stats();pp['data'][0].update(powerPlayGoalsFor=0,ppOpportunities=0)
        rows,_=parse_counts(pp,pk,'20262027')
        self.assertEqual(rows['BOS']['powerplay_opportunities'],0)

    def test_current_day_game_rejects_season_totals(self):
        report,*_=fixtures.SportingConnections().data()
        report['official_predictions']=0
        pp,pk=stats()
        for state in ('LIVE', 'FINAL', 'FUT'):
            def get(url):
                obj = pp if '/powerplay?' in url else pk
                if '/score/' in url:
                    obj = dict(currentDate=url[-10:], games=[])
                    if url.endswith('11-02'):
                        obj['games']=[dict(gameState=state, startTimeUTC='2026-11-02T19:34:00Z')]
                return json.dumps(obj).encode(),'2026-11-02T19:35:00Z'
            with self.subTest(state=state), self.assertRaisesRegex(ValueError,'current-day'):
                collect(report,get)


class TeamCutoffTests(unittest.TestCase):
    def capture(self, early):
        report = dict(data_kind="source_readiness_only", official_predictions=0,
                      generated_at_utc="2026-11-02T19:30:00Z",
                      games=[dict(home="BOS", away="VGK")])
        pp, pk = stats()
        pending = dict(gameState="FUT", homeTeam=dict(abbrev="BOS"), awayTeam=dict(abbrev="VGK"),
                       startTimeUTC="2026-11-03T00:00:00Z")
        def get(url):
            if "/score/" in url:
                obj = dict(currentDate=url[-10:], games=[early,pending] if url.endswith("11-02") else [])
            else:
                obj = pp if "/powerplay?" in url else pk
            return json.dumps(obj).encode(), "2026-11-02T19:35:00Z"
        return collect(report, get)[0]

    def test_other_clubs_are_still_eligible(self):
        result = self.capture(dict(gameState="OFF", homeTeam=dict(abbrev="OTT"), awayTeam=dict(abbrev="CHI")))
        self.assertEqual(result["excluded_current_day_teams"], ["CHI","OTT"])
        self.assertEqual(set(result["teams"]), {"BOS","VGK"})

    def test_shared_club_excludes_pair(self):
        result = self.capture(dict(gameState="LIVE", homeTeam=dict(abbrev="BOS"), awayTeam=dict(abbrev="CHI")))
        self.assertEqual(result["teams"], {})

    def test_unknown_early_game_stays_blocked(self):
        with self.assertRaises(ValueError):
            self.capture(dict(gameState="FINAL"))


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(teamAbbrevs="NYR,CHI", gamesPlayed=2, goals=1, assists=1, shots=5,
                        penaltyMinutes=2, evGoals=0, evPoints=1, ppGoals=1, ppPoints=1, shGoals=0, shPoints=0)
        game = dict(gameId=2026020001, gameDate="2026-10-10", teamAbbrev="NYR", goals=0, assists=1,
                    shots=2, pim=2, powerPlayGoals=0, powerPlayPoints=0, shorthandedGoals=0, shorthandedPoints=0)
        self.log = dict(seasonId=20262027, gameTypeId=2, gameLog=[
            game, dict(game, gameId=2026020560, teamAbbrev="CHI", gameDate="2026-12-18",
                       goals=1, assists=0, shots=3, pim=0, powerPlayGoals=1, powerPlayPoints=1)])

    def split(self, excluded=()):
        from nhl.club_production import split_production
        return split_production(self.row, self.log, "20262027", "2026-12-18", excluded)

    def test_late_other_club_never_contributes(self):
        with self.assertRaises(ValueError):
            self.split()
        result = self.split(["CHI"])
        self.assertEqual(set(result), {"NYR"})
        self.assertEqual(result["NYR"]["shots"], 2)
        self.assertEqual(result["NYR"]["ppGoals"], 0)

    def test_duplicate_or_wrong_totals(self):
        self.row["shots"] = 6
        with self.assertRaises(ValueError):
            self.split(["CHI"])
        self.row["shots"] = 5
        self.log["gameLog"][1]["gameId"] = 2026020001
        with self.assertRaises(ValueError):
            self.split(["CHI"])
