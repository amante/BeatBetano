"""PR687 prospective soccer shadow. No production BASE changes or market inputs."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
import json
import math
from pathlib import Path
import re
import unicodedata
from zoneinfo import ZoneInfo

from multisport.contract import utc
from multisport.data_lineage import digest
from multisport.forecast_revisions import verify_snapshot
from soccer.history_684 import SOURCES, SEASONS
from soccer.history_685 import build as build_history
from soccer.poisson import fit, predict, metrics
from soccer.walkforward_686 import evaluate, calibrate, reliability

VERSION="soccer-687-frozen-temperature-v1"
CHILE=ZoneInfo("America/Santiago")
LEAGUE_TZ={"eng.1":"Europe/London","eng.2":"Europe/London","esp.1":"Europe/Madrid",
           "ger.1":"Europe/Berlin","ita.1":"Europe/Rome","fra.1":"Europe/Paris",
           "por.1":"Europe/Lisbon","ned.1":"Europe/Amsterdam"}
# Exact presentation aliases, restricted to the named competition.
ALIASES={"esp.1":{"atletico madrid":"club atletico de madrid","athletic club":"athletic club"},
         "ita.1":{"inter milan":"internazionale","ac milan":"milan"},
         "ger.1":{"bayern munich":"bayern munchen","bayer leverkusen":"bayer 04 leverkusen"}}
FINAL={"STATUS_FULL_TIME","STATUS_FINAL"}
MAX_AGE=timedelta(hours=6)
VARIANTS=("official_base","poisson_reference","experimental")


def now_utc():
    return datetime.now(timezone.utc)


def seal(obj):
    return {**obj,"sha256":digest(obj)}


def check(obj):
    if obj.get("sha256")!=digest({k:v for k,v in obj.items() if k!="sha256"}):
        raise ValueError("digest mismatch")
    if obj.get("version")!=VERSION or obj.get("odds_used") is not False or obj.get("automatic_promotion") is not False:
        raise ValueError("version or policy mismatch")
    return obj


def canonical(name):
    s=unicodedata.normalize("NFKD",str(name)).casefold()
    s="".join(c for c in s if not unicodedata.combining(c))
    s=re.sub(r"[^a-z0-9]+"," ",s).strip()
    return re.sub(r"\s+"," ",re.sub(r"^(?:fc|afc|cf|sc) | (?:fc|afc|cf|sc|sad)$","",s)).strip()


def resolve(name,slug,teams):
    lookup=defaultdict(list)
    for t in teams:lookup[canonical(t)].append(t)
    key=canonical(name)
    if key in lookup:
        return lookup[key][0] if len(lookup[key])==1 else None
    matches=lookup.get(ALIASES.get(slug,{}).get(key),[])
    return matches[0] if len(matches)==1 else None


def valid_probs(p):
    return isinstance(p,list) and len(p)==3 and all(type(x) in (int,float) and math.isfinite(x) and 0<=x<=1 for x in p) and abs(sum(p)-1)<1e-7


def model_code_sha():
    return digest({name:(Path(__file__).parent/name).read_text() for name in ("prospective_687.py","poisson.py","walkforward_686.py","history_685.py","history_684.py")})


def frozen_bundle(history_builder=build_history):
    manifest,rows=history_builder()
    if (manifest.get("statuses")!={"complete_candidate":len(SOURCES)*len(SEASONS)}
            or manifest.get("model_activated") is not False):
        raise ValueError("history incomplete; do not freeze")
    report,_=evaluate(manifest,rows)
    models={}
    for slug in SOURCES:
        holdout=[f for f in report["folds"] if f["competition_id"]==slug and f.get("role")=="holdout" and f["status"]=="evaluated"]
        if len(holdout)!=1:
            raise ValueError("missing evaluated holdout: "+slug)
        params=holdout[0]["calibration_temperature"]
        if params["status"]!="fitted_prior_oos" or params["draw_bias"]!=0:
            raise ValueError("temperature not fitted before holdout")
        training=[r for r in rows if r["competition_id"]==slug]
        model=fit(training)
        models[slug]={"model":model,"temperature":params["temperature"],
                      "calibration_fit_n":params["n"],"calibration_scope":"prior to 2025-26 holdout",
                      "training_games":len(training),"training_sha256":digest(training)}
    return seal({"version":VERSION,"odds_used":False,"automatic_promotion":False,
                 "created_at_utc":now_utc().isoformat(),"model_code_sha256":model_code_sha(),"history_manifest_sha256":digest(manifest),
                 "retrospective_not_point_in_time":True,"models":models})


def archived_base(archive,g,now):
    """Existing production EPL snapshot only, never create or proxy official BASE."""
    if g["competition_id"]!="eng.1":return None,None
    folder=Path(archive)/"soccer"/digest(str(g["id"]))
    previous=None;eligible=None
    for n,p in enumerate(sorted(folder.glob("*.json")),1):
        s=json.loads(p.read_text());verify_snapshot(s)
        if s["revision"]!=n or s["parent_snapshot_sha256"]!=(previous["content_sha256"] if previous else None):
            raise ValueError("BASE revision chain invalid")
        previous=s
        if s.get("sport")!="soccer" or len(s["events"])!=1:
            raise ValueError("BASE identity invalid")
        event=s["events"][0];f=event.get("forecast",{})
        if str(event["event_id"])!=str(g["id"]) or event["participants"]!=[g["home"],g["away"]]:
            raise ValueError("BASE participants invalid")
        if (utc(event["start_utc"])!=utc(g["start_utc"]) or
                s.get("emission_kind")!="pregame" or not utc(s["as_of_utc"])<=utc(s["emitted_at_utc"])<=now<utc(g["start_utc"])):
            continue
        if (f.get("model_version")!="soccer-epl-poisson-expanding-v1" or
                f.get("forecast_role")!="base" or s.get("source_input_declares_no_odds") is not True):
            continue
        src=s.get("source_model_output")
        if (not isinstance(src,dict) or s.get("source_output_sha256")!=digest(src) or
                str(src.get("event_id"))!=str(g["id"]) or [src.get("home"),src.get("away")]!=[g["home"],g["away"]] or
                utc(src["start_utc"])!=utc(g["start_utc"])):
            raise ValueError("BASE source lineage invalid")
        p=[f["probabilities"][k] for k in ("home","draw","away")]
        if not valid_probs(p) or src.get("probabilities")!=p:raise ValueError("BASE probability invalid")
        eligible=(p,s["content_sha256"])
    return eligible or (None,None)


def create_capture(g,bundle,archive,now,clock=None):
    slug=g.get("competition_id")
    if slug not in SOURCES:return None,"historical_source_pending"
    if g.get("sport")!="soccer" or g.get("completed") is not False or g.get("status") not in ("STATUS_SCHEDULED","scheduled"):
        return None,"not_scheduled"
    if not g.get("id") or not g.get("home") or not g.get("away") or str(g["id"])!=str(g.get("source_event_id")):
        return None,"missing_provider_identity"
    observed=utc(g["observed_at_utc"]);start=utc(g["start_utc"])
    if not observed<=now<start or now-observed>MAX_AGE:return None,"stale_or_started"
    if utc(bundle["created_at_utc"])>now:return None,"model_not_available_at_capture"
    fitted=bundle["models"][slug]
    model=fitted["model"]
    date=start.astimezone(ZoneInfo(LEAGUE_TZ[slug])).date().isoformat()
    if date<=model["trained_through"]:return None,"training_cutoff_conflict"
    home,away=[resolve(g[k],slug,model["teams"]) for k in ("home","away")]
    if not home or not away or home==away:return None,"team_mapping_unverified"
    raw=predict(model,home,away,date)["probabilities"]
    experimental=calibrate(raw,fitted["temperature"],0)
    # Independently archived BASE only. Failure never suppresses shadow.
    base_error=None
    try:base,base_sha=archived_base(archive,g,now)
    except (ValueError,TypeError,KeyError,OSError) as exc:
        base,base_sha=None,None;base_error=str(exc)[:200]
    issued=clock() if clock else now
    if not now<=issued<start:return None,"started_during_prediction"
    return seal({"version":VERSION,"odds_used":False,"automatic_promotion":False,
                 "competition_id":slug,"event_id":str(g["id"]),"participants":[g["home"],g["away"]],
                 "mapped_teams":[home,away],"start_utc":start.isoformat(),"observed_at_utc":observed.isoformat(),
                 "issued_at_utc":issued.isoformat(),"chile_date":start.astimezone(CHILE).date().isoformat(),
                 "bundle_sha256":bundle["sha256"],"training_through":model["trained_through"],
                 "training_sha256":fitted["training_sha256"],"base_snapshot_sha256":base_sha,"base_error":base_error,
                 "fixture_sha256":digest(g),"probabilities":{"official_base":base,"poisson_reference":raw,"experimental":experimental}}),"captured"


def save_once(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("x") as f:json.dump(value,f,ensure_ascii=False,allow_nan=False,indent=2);f.write("\n")


def key(slug,event_id):
    return digest([slug,str(event_id)])


def settle(c,observations,now):
    finals=set()
    abnormal=False
    issue=utc(c["issued_at_utc"])
    for g in observations:
        try:
            if str(g.get("id"))!=str(g.get("source_event_id")) or g.get("competition_id")!=c["competition_id"]:
                return "conflict",None
            seen=utc(g["observed_at_utc"]);start=utc(g["start_utc"])
            if seen>now or seen<=issue:continue
            if [g["home"],g["away"]]!=c["participants"] or start!=utc(c["start_utc"]):
                return "identity_or_start_changed",None
            if g.get("status")=="STATUS_CONFLICT":return "conflict",None
            if g.get("completed") is not True:continue
            if not issue<start<seen:return "invalid_result_chronology",None
            if g.get("status") not in FINAL:
                abnormal=True;continue
            goals=[]
            for k in ("home_score","away_score"):
                v=g.get(k)
                if isinstance(v,str) and v.isdigit():v=int(v)
                if type(v) is not int or v<0:raise ValueError("invalid final score")
                goals.append(v)
            finals.add(tuple(goals))
        except (KeyError,ValueError,TypeError):
            continue
    if len(finals)>1 or (abnormal and finals):return "conflict",None
    if abnormal:return "excluded_nonstandard",None
    if not finals:return "pending",None
    h,a=next(iter(finals))
    return "settled",{"hg":h,"ag":a}


def score(rows,k):
    eligible=[r for r in rows if r["settlement_status"]=="settled" and valid_probs(r["probabilities"].get(k))]
    if not eligible:return {"games":0,"brier_sum":None,"log_loss":None,"accuracy":None,"reliability":[]}
    p=[r["probabilities"][k] for r in eligible];y=[r["result"] for r in eligible]
    return {**metrics(p,y),"reliability":reliability(p,y)}


def summarize(rows):
    out={"games":len(rows),"settlements":dict(Counter(r["settlement_status"] for r in rows)),
         "metrics":{k:score(rows,k) for k in VARIANTS},"paired":{}}
    for k in ("official_base","poisson_reference"):
        paired=[r for r in rows if r["settlement_status"]=="settled" and valid_probs(r["probabilities"].get(k))]
        b,e=score(paired,k),score(paired,"experimental")
        out["paired"][k]={"n":b["games"],"baseline":b,"experimental":e,
                         "delta_brier":e["brier_sum"]-b["brier_sum"] if paired else None,
                         "delta_log_loss":e["log_loss"]-b["log_loss"] if paired else None}
    return out


def durable_settlement(root,c,observations,now):
    """Preserve first settlement, and quarantine later contradictions permanently."""
    k=key(c["competition_id"],c["event_id"])
    final_path=root/"finals"/(k+".json")
    conflict_path=root/"conflicts"/(k+".json")
    if conflict_path.exists():
        prior=check(json.loads(conflict_path.read_text()))
        if prior["capture_sha256"]!=c["sha256"]:raise ValueError("conflict receipt mismatch")
        return "conflict",None
    status,result=settle(c,observations,now)
    prior=check(json.loads(final_path.read_text())) if final_path.exists() else None
    if prior and prior["capture_sha256"]!=c["sha256"]:
        raise ValueError("settlement receipt mismatch")
    if status in ("conflict","identity_or_start_changed","invalid_result_chronology") or (prior and status!="pending" and (status!="settled" or prior["result"]!=result)):
        save_once(conflict_path,seal({"version":VERSION,"odds_used":False,"automatic_promotion":False,
                 "capture_sha256":c["sha256"],"reason":status,"observed_at_utc":now.isoformat()}))
        return "conflict",None
    if prior:return "settled",prior["result"]
    if status=="settled":
        save_once(final_path,seal({"version":VERSION,"odds_used":False,"automatic_promotion":False,
                 "capture_sha256":c["sha256"],"result":result,"observed_at_utc":now.isoformat()}))
    return status,result


def report(root,history,now,coverage,unavailable=None):
    root=Path(root)
    observations=defaultdict(list)
    for g in history:
        if g.get("sport")=="soccer" and g.get("id"):
            observations[str(g["id"])].append(g)
    rows=[];errors=[]
    bundle=check(json.loads((root/"model.json").read_text())) if (root/"model.json").exists() else None
    for path in sorted((root/"forecasts").glob("*.json")):
        try:
            c=check(json.loads(path.read_text()))
            if (path.stem!=key(c["competition_id"],c["event_id"]) or bundle is None or
                    c["bundle_sha256"]!=bundle["sha256"] or
                    not utc(c["observed_at_utc"])<=utc(c["issued_at_utc"])<utc(c["start_utc"]) or
                    utc(c["issued_at_utc"])>now or not valid_probs(c["probabilities"]["experimental"]) or
                    not valid_probs(c["probabilities"]["poisson_reference"]) or
                    (c["probabilities"]["official_base"] is not None and
                     (c["competition_id"]!="eng.1" or not c["base_snapshot_sha256"] or not valid_probs(c["probabilities"]["official_base"])))):
                raise ValueError("capture identity, lineage or chronology invalid")
            status,result=durable_settlement(root,c,observations[c["event_id"]],now)
            rows.append({**c,"settlement_status":status,"result":result})
        except (ValueError,KeyError,TypeError,OSError) as exc:errors.append({"file":path.name,"error":str(exc)[:250]})
    rows.sort(key=lambda r:(r["start_utc"],r["event_id"]))
    return {"kind":"soccer_prospective_687_v1","version":VERSION,"as_of_utc":now.isoformat(),
            "odds_used":False,"automatic_promotion":False,"bundle_sha256":bundle["sha256"] if bundle else None,
            "coverage":coverage,"unavailable":unavailable or [],"global":summarize(rows),
            "by_league":{slug:summarize([r for r in rows if r["competition_id"]==slug]) for slug in SOURCES},
            "by_day":{day:summarize([r for r in rows if r["chile_date"]==day]) for day in sorted({r["chile_date"] for r in rows})},
            "games":rows,"errors":errors}


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--daily",default="frontend/data/daily.json")
    p.add_argument("--history",default="frontend/data/history.json")
    p.add_argument("--archive",default="frontend/data/forecast_archive")
    p.add_argument("--root",default="soccer/prospective-687")
    p.add_argument("--output",default="frontend/data/soccer-tracking-687.json")
    args=p.parse_args()
    root=Path(args.root);path=root/"model.json"
    daily=json.loads(Path(args.daily).read_text());history=json.loads(Path(args.history).read_text())
    now=now_utc()
    coverage=Counter();unavailable=[]
    active=[g for g in daily["games"] if g.get("sport")=="soccer" and g.get("status") in ("STATUS_SCHEDULED","scheduled")
            and utc(g["start_utc"])>now]
    if not path.exists() and any(g.get("competition_id") in SOURCES for g in active):
        save_once(path,frozen_bundle())
    if path.exists():
        bundle=check(json.loads(path.read_text()))
        if bundle.get("model_code_sha256")!=model_code_sha():
            raise ValueError("frozen predictor code changed; new version required")
        for g in active:
            dest=root/"forecasts"/(key(g.get("competition_id"),g["id"])+".json")
            if dest.exists():coverage["already_captured"]+=1;continue
            try:
                capture,status=create_capture(g,bundle,args.archive,now_utc(),clock=now_utc)
                coverage[status]+=1
                if capture:save_once(dest,capture)
                else:unavailable.append({"event_id":str(g["id"]),"competition_id":g.get("competition_id"),"participants":[g["home"],g["away"]],"reason":status})
            except (ValueError,TypeError,KeyError,OverflowError):
                coverage["invalid_fixture_or_model"]+=1
                unavailable.append({"event_id":str(g["id"]),"competition_id":g.get("competition_id"),"participants":[g.get("home"),g.get("away")],"reason":"invalid_fixture_or_model"})
    else:
        coverage["no_eligible_fixture_or_model"]=len(active)
    out=report(root,history+daily["games"],now_utc(),dict(coverage),unavailable)
    dest=Path(args.output);dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(json.dumps(out,ensure_ascii=False,allow_nan=False,indent=2)+"\n")
    print(json.dumps({"coverage":out["coverage"],"games":out["global"]["games"],"settlements":out["global"]["settlements"]}))


if __name__=="__main__":main()
