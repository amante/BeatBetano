import unittest
from nhl.personnel_integrity_660 import availability_ledger
from nhl.rivalry_history_660 import refresh, _label

class PersonnelTests(unittest.TestCase):
    def test_unavailable_without_stats_and_identity_conflict(self):
        p=dict(player_id=1,name="A",identity_resolved=True)
        rw=dict(capture_status="captured",injuries=dict(status="observed",players=[
            dict(player_id=1,name="A",identity_status="exact",reported_status="OUT"),
            dict(player_id=2,name="B",identity_status="exact",reported_status="IR"),
            dict(player_id=3,name="C",identity_status="ambiguous",reported_status="OUT")]))
        data=availability_ledger(dict(forwards=[[p]],injuries=[]),rw,[],[],[],[],
                                 season_stats={"1":{"teamAbbrevs":"BOS,BUF"}},team="BOS")
        a,b,c=data["players"]
        self.assertEqual(a["decision"],"availability_conflict")
        self.assertEqual(a["skater_history_status"],"multi_team_requires_strength_toi_split")
        self.assertEqual(b["decision"],"reported_unavailable")
        self.assertFalse(b["absence_impact_data_available"])
        self.assertIsNone(c["player_id"])
        self.assertFalse(data["coverage"]["scratches_observed"])

    def test_goalie_confirmation_not_escalated(self):
        data=availability_ledger({}, {}, [dict(player_id=7,name="G",candidate_status="probable")],
                                 [],[dict(player_id=7,provider_confirmed_starter=True)],[])
        row=data["players"][0]
        self.assertTrue(row["provider_confirmed_starter"])
        self.assertFalse(row["independently_confirmed_starter"])

class RivalryTests(unittest.TestCase):
    def game(self,period="REG",state="OFF",gid=2026020001):
        return dict(id=gid,gameType=2,gameState=state,gameOutcome=dict(lastPeriodType=period),
                    homeTeam=dict(abbrev="BOS",score=3),awayTeam=dict(abbrev="BUF",score=2))
    def test_ot_and_shootout_regulation(self):
        for p in ("OT","SO"):
            result=_label(self.game(p),"2026-12-19")
            self.assertEqual((result["rt_home_goals"],result["rt_away_goals"]),(2,2))
        self.assertEqual(_label(self.game(),"2026-12-19")["rt_home_goals"],3)
    def test_final_prior_dates_only_and_empty_day(self):
        base=[dict(game_id="2026020000",date="2026-12-18")]
        def fetch(url):
            return {"gameWeek":[dict(date="2026-12-19",games=[self.game()]),
                                dict(date="2026-12-20",games=[]),
                                dict(date="2026-12-21",games=[self.game(gid=2026020002)])]}, {"url":url}
        rows,meta=refresh(base,{}, "2026-12-21",fetch)
        self.assertEqual(len(rows),2)
        self.assertEqual(meta["refresh_status"],"complete")
        self.assertEqual(meta["latest_label_date"],"2026-12-19")
        self.assertEqual(len(base),1)
    def test_duplicate_and_nonfinal_do_not_become_labels(self):
        base=[dict(game_id="2026020001",date="2026-12-18")]
        def fetch(url):
            return {"gameWeek":[dict(date="2026-12-19",games=[self.game()]),
                                dict(date="2026-12-20",games=[self.game(state="LIVE",gid=2026020002)])]}, {}
        rows,meta=refresh(base,{}, "2026-12-21",fetch)
        self.assertEqual(rows,base)
        self.assertEqual(meta["refresh_status"],"partial")
        self.assertEqual(len(meta["missing_dates"]),2)

if __name__=="__main__":
    unittest.main()
