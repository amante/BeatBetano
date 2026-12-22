import json
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from game_duration_671 import resolve
from possession_intelligence import extract, build
from joint_score_669 import build_game

ROOT=Path(__file__).resolve().parents[2]
FINALS={"home":110,"away":105}

def comp(period=None,lines=None):
    status={"type":{"completed":True}}
    if period is not None:status["period"]=period
    c={"status":status}
    if lines is not None:
        c["competitors"]=[{"homeAway":s,"score":str(FINALS[s]),"linescores":[{"value":v} for v in a]}
                          for s,a in zip(("home","away"),lines)]
    return c

def path(n,finals=FINALS):
    plays=[{"period":{"number":i},"type":{"text":"End Period"}} for i in range(1,n+1)]
    return {"plays":plays+[{"period":{"number":n},"type":{"id":"402"},"clock":{"displayValue":"0.0"},
                            "homeScore":finals["home"],"awayScore":finals["away"]}]}

class DurationTests(unittest.TestCase):
    def test_actual_archived_espn_summaries(self):
        directory=ROOT/"reports/nba-data-validation-2026-11-06/live-capture/sports_summaries"
        for gid in ("401909936","401909937"):
            payload=json.loads((directory/(gid+".json")).read_text())
            c=payload["header"]["competitions"][0]
            teams={x["homeAway"]:x["team"]["abbreviation"] for x in c["competitors"]}
            result=extract(payload,{"game_id":gid,"home_team":teams["home"],"away_team":teams["away"]})
            self.assertEqual({x["duration_minutes"] for x in result.values()},{48})
            self.assertTrue(all("espn_reconciled_end_game_play" in x["duration_source"] for x in result.values()))
    def test_verified_ot_and_missing_duration(self):
        self.assertEqual(resolve(comp(),path(5),FINALS)[0],53)
        self.assertIsNone(resolve(comp(),{},FINALS)[0])
        self.assertEqual(resolve(comp("4"),{},FINALS)[0],48)
        self.assertEqual(resolve(comp(lines=([25,25,25,25,10],[25,25,25,25,5])),{},FINALS)[0],53)
        self.assertIsNone(resolve(comp(lines=([25,25,25,25,10],[25,25,25,24,6])),{},FINALS)[0])
    def test_conflicts_and_incomplete_paths_fail_closed(self):
        self.assertIsNone(resolve(comp(4),path(5),FINALS)[0])
        self.assertIsNone(resolve(comp(),path(4,{"home":109,"away":105}),FINALS)[0])
        bad=path(4);bad["plays"].pop(1)
        self.assertIsNone(resolve(comp(),bad,FINALS)[0])
        c=comp(4);c["status"]["type"]["completed"]=False
        self.assertIsNone(resolve(c,path(4),FINALS)[0])
    def test_duration_restores_pace_and_joint_without_official_fallback(self):
        # Synthetic games only for the pipeline invariant; real source tested above.
        history=[];rows=[]
        for i in range(3):
            g={"game_id":str(i+1),"season":2027,"home_team":"BOS","away_team":"NY","tipoff_utc":f"2026-12-{15+i}T00:00:00Z","home_points":110,"away_points":105}
            history.append(g)
            for team,opp,pts in (("BOS","NY",110),("NY","BOS",105)):
                rows.append({"game_id":g["game_id"],"team":team,"opponent":opp,"tipoff_utc":g["tipoff_utc"],"observed_at_utc":f"2026-12-{15+i}T04:00:00Z","duration_minutes":resolve(comp(),path(4),FINALS)[0],
                             "duration_source":"espn_reconciled_end_game_play","points":pts,"possessions_estimated":100})
        fixture={"game_id":"f","home_team":"BOS","away_team":"NY","tipoff_utc":"2026-12-23T00:00:00Z","hybrid_p_home":.6}
        snapshot={"created_at_utc":"2026-12-22T15:00:00Z","content_sha256":"test","predictions":[fixture]}
        eff=build(snapshot,history,{"postgame_history_only":True,"games":rows})["games"]["f"]
        self.assertEqual(eff["projection_basis"],"espn_recent_paired_boxscores")
        self.assertEqual(eff["projected_game_pace"],100)
        from datetime import datetime, timezone
        joint=build_game(fixture,eff,snapshot["created_at_utc"],simulations=100,clock=lambda:datetime(2026,12,22,16,tzinfo=timezone.utc))
        self.assertIsNotNone(joint["probabilities"])

if __name__=="__main__":unittest.main()
