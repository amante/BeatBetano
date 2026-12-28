import copy
import json
from pathlib import Path
import tempfile
import unittest

from multisport.data_lineage import digest
from multisport.forecast_revisions import make_forecast
from multisport.contract import utc
from tennis.prospective_tracking_682 import build, CODE, CONFIG, VERSION, VARIANTS
from tennis.integrated_shadow import code_digest, read_config

NOW = utc("2027-01-05T12:00:00Z")


def snapshot(tour="ATP", mid="1", p=.65, challenger=.7, revision=1, parent=None):
    gid=f"{tour}:{mid}"
    cutoff=f"2027-01-03T0{revision}:00:00Z"
    start="2027-01-03T18:00:00Z"
    source={"event_id":gid,"start_utc":start,"home":"Alpha","away":"Beta",
            "home_player_id":"a","away_player_id":"b","elo_p_home":p,
            "integrated_tennis_shadow":{"version":VERSION,"status":"partial_integrated_core_only",
               "official":False,"automatic_promotion":False,"odds_used":False,
               "config_sha256":CONFIG,"code_sha256":CODE,"as_of_utc":cutoff,
               "training_data_sha256":"a"*64,"probabilities":{"base":p,
                  **{k:challenger for k in VARIANTS},"technical_only":None,"full_integrated":None}}}
    snap={"sport":"tennis","as_of_utc":cutoff,"odds_used_in_sport_model":False,
          "source_input_declares_no_odds":True,
          "events":[{"event_id":gid,"start_utc":start,"participants":["Alpha","Beta"],
             "participant_ids":["a","b"],"forecast":make_forecast("tennis",{"home":p,"away":1-p},
                 "tennis-player-elo-overall-v2",forecast_role="base")}],
          "source_model_output":source,"source_output_sha256_scope":"event",
          "model_provenance":{"training_data_sha256":"a"*64},
          "emitted_at_utc":cutoff,"emission_kind":"pregame","revision":revision,
          "parent_snapshot_sha256":parent}
    return seal(snap)


def seal(snap):
    snap.pop("content_sha256",None)
    snap["source_output_sha256"]=digest(snap["source_model_output"])
    snap["model_provenance"]["source_output_sha256"]=snap["source_output_sha256"]
    snap["content_sha256"]=digest(snap)
    return snap


def final(tour="ATP",mid="1",winner="a",**kwargs):
    r={"id":f"{tour}:{mid}","source_event_id":mid,"league":tour,"sport":"tennis",
       "completed":True,"normal_completion":True,"status":"STATUS_FINAL",
       "home_player_id":"b","away_player_id":"a","winner_player_id":winner,
       "start_utc":"2027-01-03T18:00:00Z","settled_at_utc":"2027-01-03T21:00:00Z",
       "available_at_utc":"2027-01-03T21:00:00Z","observed_at_utc":"2027-01-03T21:00:00Z"}
    r.update(kwargs)
    return r


class Tracking(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)

    def put(self,s):
        folder=self.root/"tennis"/digest(s["events"][0]["event_id"])
        folder.mkdir(parents=True,exist_ok=True)
        (folder/f"{s['revision']:06d}.json").write_text(json.dumps(s))

    def test_frozen_fingerprints(self):
        self.assertEqual(CODE,code_digest())
        self.assertEqual(CONFIG,read_config()[1])

    def test_first_revision_only_paired_tours_and_reversed_result(self):
        s=snapshot();self.put(s)
        self.put(snapshot(p=.9,challenger=.95,revision=2,parent=s["content_sha256"]))
        self.put(snapshot("WTA"))
        report=build(self.root,[final(),final("WTA",winner="b")],NOW)
        a=report["tours"]["ATP"];w=report["tours"]["WTA"]
        self.assertEqual(a["games"],1)
        self.assertEqual(w["settled"],1)
        self.assertAlmostEqual(a["paired"]["integrated_available"]["base"]["brier"],.35**2)
        self.assertAlmostEqual(a["paired"]["integrated_available"]["candidate"]["brier"],.3**2)
        self.assertAlmostEqual(w["base"]["brier"],.65**2)
        self.assertEqual(report["games"][0]["revision"],1)

    def test_first_missing_shadow_not_cherry_picked(self):
        s=snapshot();s["source_model_output"].pop("integrated_tennis_shadow")
        self.put(seal(s))
        self.put(snapshot(revision=2,parent=s["content_sha256"]))
        report=build(self.root,[final()],NOW)
        a=report["tours"]["ATP"]
        self.assertEqual(a["settled"],1)
        self.assertEqual(a["paired"]["integrated_available"]["n"],0)
        self.assertIsNone(a["paired"]["integrated_available"]["candidate"]["brier"])

    def test_bad_digest_and_technical_gate(self):
        s=snapshot();s["source_model_output"]["elo_p_home"]=.9;self.put(s)
        s=snapshot(mid="2");s["source_model_output"]["integrated_tennis_shadow"]["probabilities"]["full_integrated"]=.9
        self.put(seal(s))
        report=build(self.root,[],NOW)
        self.assertEqual(len(report["errors"]),2)
        self.assertEqual(report["tours"]["ATP"]["games"],0)

    def test_pending_nonstandard_conflict_and_late_emission(self):
        for i in range(1,5):self.put(snapshot(mid=str(i)))
        h=[final(mid="2",status="STATUS_NON_STANDARD",normal_completion=False),
           final(mid="3"),final(mid="3",winner="b"),
           final(mid="4",start_utc="2027-01-03T00:30:00Z")]
        report=build(self.root,h,NOW)
        self.assertEqual(report["tours"]["ATP"]["settlement_counts"],
            {"pending":1,"excluded_nonstandard":1,"conflict":1,"not_pregame_at_actual_start":1})
        self.assertEqual(report["tours"]["ATP"]["settled"],0)

    def test_future_observation_and_unknown_version(self):
        s=snapshot();s["source_model_output"]["integrated_tennis_shadow"]["code_sha256"]="b"*64
        self.put(seal(s))
        report=build(self.root,[final(observed_at_utc="2027-01-06T00:00:00Z")],NOW)
        self.assertEqual(report["games"][0]["settlement_status"],"pending")
        self.assertEqual(report["games"][0]["shadow_status"],"outside_frozen_version")

    def test_empty_is_not_retrospective(self):
        report=build(self.root,[final()],NOW)
        self.assertEqual(report["tours"]["ATP"]["games"],0)
        self.assertIsNone(report["tours"]["ATP"]["base"]["accuracy"])

if __name__=="__main__":unittest.main()
