"""Prospective frozen PR681 tennis ledger; never re-predict or fit on outcomes."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import math
from pathlib import Path
from zoneinfo import ZoneInfo

from multisport.contract import utc, probability
from multisport.data_lineage import digest
from multisport.forecast_revisions import verify_snapshot
from tennis.player_elo import _valid_completed, _moment, _tour

VERSION = "tennis-681-frozen-shadow-v1"
CONFIG = "30630a6defac586f3d6b5735d894a9086c82c59bcde4bf16d344a5b12406c77d"
CODE = "c07f62ed669033741c8b998f89a2c38e0b5da9d1eab9dd807a3b3efc3d6f2e26"
SINCE = utc("2026-12-28T04:37:03Z")
VARIANTS = ("base_calibrated", "hierarchical", "tas_only", "integrated_available")
CHILE = ZoneInfo("America/Santiago")


def first_capture(folder, now):
    previous, identity, first = None, None, None
    for n, path in enumerate(sorted(folder.glob("*.json")), 1):
        snap = json.loads(path.read_text())
        verify_snapshot(snap)
        if snap["sport"] != "tennis" or len(snap["events"]) != 1:
            raise ValueError("Not a tennis per-event snapshot")
        g = snap["events"][0]
        key = (g["event_id"], g["participants"], g.get("participant_ids"))
        if (folder.name != digest(str(g["event_id"])) or
                (identity is not None and key != identity)):
            raise ValueError("Fixture identity changed")
        identity = key
        cutoff, emitted, start = map(utc, (snap["as_of_utc"], snap["emitted_at_utc"], g["start_utc"]))
        if (snap["revision"] != n or snap["parent_snapshot_sha256"] !=
                (previous["content_sha256"] if previous else None) or
                snap["emission_kind"] != "pregame" or not cutoff <= emitted < start or
                emitted > now or (previous and cutoff <= utc(previous["as_of_utc"]))):
            raise ValueError("Invalid chronology or revision chain")
        previous = snap
        if first is None and emitted >= SINCE:
            first = snap
    return first


def capture(snap):
    g = snap["events"][0]
    src = snap["source_model_output"]
    provenance = snap["model_provenance"]
    gid = str(g["event_id"])
    tour, sep, provider_id = gid.partition(":")
    ids = [str(src.get(k) or "") for k in ("home_player_id", "away_player_id")]
    if (tour not in ("ATP", "WTA") or not sep or not provider_id or
            not all(ids) or ids[0] == ids[1] or ids != g.get("participant_ids") or
            str(src["event_id"]) != gid or [src["home"], src["away"]] != g["participants"] or
            utc(src["start_utc"]) != utc(g["start_utc"]) or
            snap.get("source_output_sha256_scope") != "event" or
            snap.get("source_output_sha256") != digest(src) or
            provenance.get("source_output_sha256") != digest(src) or
            snap.get("source_input_declares_no_odds") is not True):
        raise ValueError("Source identity or provenance mismatch")
    f = g["forecast"]
    base = f["probabilities"]["home"]
    if (f.get("forecast_role") != "base" or f["model_version"] != "tennis-player-elo-overall-v2" or
            not probability(base) or base != src.get("elo_p_home")):
        raise ValueError("Archived BASE mismatch")
    sh = src.get("integrated_tennis_shadow")
    variants = {k: None for k in VARIANTS}
    status = "shadow_missing"
    if sh is not None:
        if (sh.get("version") != VERSION or sh.get("config_sha256") != CONFIG or
                sh.get("code_sha256") != CODE):
            status = "outside_frozen_version"
        else:
            p = sh["probabilities"]
            if (sh.get("odds_used") is not False or sh.get("official") is not False or
                    sh.get("automatic_promotion") is not False or
                    utc(sh["as_of_utc"]) != utc(snap["as_of_utc"]) or
                    not provenance.get("training_data_sha256") or
                    sh["training_data_sha256"] != provenance["training_data_sha256"] or
                    not probability(p.get("base")) or abs(base-p["base"]) > 1e-6 or
                    p.get("technical_only") is not None or p.get("full_integrated") is not None):
                raise ValueError("Shadow lineage, BASE, or technical gate mismatch")
            for k in VARIANTS:
                v = p.get(k)
                if v is not None and not probability(v):
                    raise ValueError("Invalid shadow probability")
                variants[k] = v
            status = sh["status"]
    return {"event_id": gid, "tour": tour, "provider_id": provider_id,
            "players": g["participants"], "player_ids": ids, "start_utc": g["start_utc"],
            "chile_date": utc(g["start_utc"]).astimezone(CHILE).date().isoformat(),
            "issued_at_utc": snap["emitted_at_utc"], "cutoff_utc": snap["as_of_utc"],
            "snapshot_sha256": snap["content_sha256"], "revision": snap["revision"],
            "base": base, "probabilities": variants, "shadow_status": status,
            "technical_only": None, "full_integrated": None}


def settle(game, observations, now):
    """Exact provider ID + tour + player IDs, without guessing a winner."""
    finals = []
    abnormal = False
    for r in observations:
        try:
            if _moment(r["observed_at_utc"]) >= now:
                continue
        except (ValueError, KeyError, TypeError):
            continue
        if r.get("status") == "STATUS_CONFLICT":
            return "conflict", None
        ids = [str(r.get(k) or "") for k in ("home_player_id", "away_player_id")]
        if set(ids) != set(game["player_ids"]):
            return "conflict", None
        if r.get("status") == "STATUS_NON_STANDARD" and r.get("completed") is True:
            abnormal = True
        if _valid_completed(r, game["tour"], now):
            if utc(game["issued_at_utc"]) >= _moment(r["start_utc"]):
                return "not_pregame_at_actual_start", None
            finals.append(str(r["winner_player_id"]))
    if abnormal:
        return ("conflict" if finals else "excluded_nonstandard"), None
    if len(set(finals)) > 1:
        return "conflict", None
    if not finals:
        return "pending", None
    return "settled", int(finals[0] == game["player_ids"][0])


def metrics(rows, key):
    xy = [(r["base"] if key == "base" else r["probabilities"][key], r["y"])
          for r in rows]
    n = len(xy)
    if not n:
        return {"n": 0, "brier": None, "log_loss": None, "accuracy": None, "reliability_bins": []}
    bins = []
    for i in range(10):
        vals = [(p,y) for p,y in xy if min(9,int(p*10)) == i]
        if vals:
            bins.append({"lower": i/10, "upper": (i+1)/10, "n": len(vals),
                         "mean_forecast": sum(p for p,y in vals)/len(vals),
                         "observed_rate": sum(y for p,y in vals)/len(vals)})
    return {"n": n, "brier": sum((p-y)**2 for p,y in xy)/n,
            "log_loss": -sum(math.log(p if y else 1-p) for p,y in xy)/n,
            "accuracy": sum(.5 if p == .5 else int((p > .5) == bool(y)) for p,y in xy)/n,
            "reliability_bins": bins}


def summarize(rows):
    settled = [r for r in rows if r["settlement_status"] == "settled"]
    comparisons = {}
    for k in VARIANTS:
        common = [r for r in settled if r["probabilities"][k] is not None]
        a,b = metrics(common,"base"),metrics(common,k)
        comparisons[k] = {"n":len(common),"base":a,"candidate":b,
                          "delta_brier": b["brier"]-a["brier"] if common else None,
                          "delta_log_loss": b["log_loss"]-a["log_loss"] if common else None}
    return {"games":len(rows),"settled":len(settled),
            "settlement_counts":dict(Counter(r["settlement_status"] for r in rows)),
            "shadow_counts":dict(Counter(r["shadow_status"] for r in rows)),
            "base":metrics(settled,"base"),"paired":comparisons,
            "full_integrated_n":0}


def build(archive, history, now):
    if not isinstance(history,list):
        raise ValueError("Expected results history list")
    by_id = defaultdict(list)
    for r in history:
        if not isinstance(r,dict) or r.get("sport") != "tennis":
            continue
        tour, source = _tour(r), str(r.get("source_event_id") or "")
        if tour in ("ATP","WTA") and source and str(r.get("id")) == f"{tour}:{source}":
            by_id[(tour,source)].append(r)
    games, errors = [], []
    for folder in sorted((Path(archive)/"tennis").glob("*")):
        if not folder.is_dir():
            continue
        try:
            snap = first_capture(folder, now)
            if snap is None:
                continue
            game = capture(snap)
            status,y = settle(game,by_id[(game["tour"],game["provider_id"])],now)
            game.update(settlement_status=status,y=y)
            games.append(game)
        except (ValueError, TypeError, KeyError, OSError, AttributeError) as exc:
            errors.append({"archive_key":folder.name,"reason":str(exc)})
    games.sort(key=lambda r:(r["start_utc"],r["event_id"]))
    daily = {}
    for day in sorted({r["chile_date"] for r in games}):
        daily[day] = {t:summarize([r for r in games if r["tour"]==t and r["chile_date"]==day])
                      for t in ("ATP","WTA")}
    return {"kind":"tennis_prospective_tracking_682_v1","version":VERSION,
            "config_sha256":CONFIG,"code_sha256":CODE,"cohort_since_utc":SINCE.isoformat(),
            "as_of_utc":now.isoformat(),"archive_present":Path(archive).is_dir(),
            "odds_used":False,"automatic_promotion":False,"verdict":"experiment_only",
            "tours":{t:summarize([r for r in games if r["tour"]==t]) for t in ("ATP","WTA")},
            "by_chile_date":daily,"games":games,"errors":errors}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--archive",default="frontend/data/forecast_archive")
    p.add_argument("--history",default="frontend/data/history.json")
    p.add_argument("--output",default="frontend/data/tennis-tracking-682.json")
    args = p.parse_args()
    report = build(args.archive,json.loads(Path(args.history).read_text()),datetime.now(timezone.utc))
    out = Path(args.output);out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,ensure_ascii=False,allow_nan=False)+"\n")
    print(json.dumps({t:{"games":v["games"],"settled":v["settled"],"paired":v["paired"]["integrated_available"]["n"]}
                      for t,v in report["tours"].items()}))
    print("Archive validation errors:",len(report["errors"]))


if __name__ == "__main__":
    main()
