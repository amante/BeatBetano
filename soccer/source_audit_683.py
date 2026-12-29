"""Read-only audit of approved provider slugs; no historical import or odds."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from soccer.competitions import COMPETITIONS
from soccer.scoreboard_pool import acquire, WORKERS
from urllib.request import Request, urlopen
from frontend.collect_daily import parse_event


def get_json(url):
    req=Request(url,headers={"User-Agent":"BeatBetano Research Dashboard/1.0","Accept":"application/json"})
    with urlopen(req,timeout=8) as response:
        return json.load(response)


def audit(as_of, fetch=get_json):
    # Query individual dates, not the range syntax rejected by the live provider.
    days = [as_of-timedelta(days=n) for n in (0,1,2,7)]
    def one(c):
        malformed = 0
        valid = {}
        packets = []
        conflicts = set()
        for day in days:
            packet = acquire(c, day.strftime("%Y%m%d"), fetch)
            packets.append({"date":day.isoformat(),"error":packet["error"],
                            "possibly_truncated":packet["possibly_truncated"],
                            "observed_at_utc":packet["observed_at_utc"]})
            for e in packet["events"]:
                try:
                    game=parse_event(e,"soccer",c.country,c.league)
                    if not game or not e.get("id") or "Unknown" in (game["home"],game["away"]):
                        raise ValueError("invalid event")
                    gid=str(e["id"])
                    identity=tuple(game[k] for k in ("home","away","start_utc"))
                    if gid in valid and valid[gid]!=identity:
                        conflicts.add(gid)
                    valid[gid]=identity
                except (ValueError,KeyError,TypeError,AttributeError):
                    malformed+=1
        for gid in conflicts:
            valid.pop(gid,None)
        errors=[p["error"] for p in packets if p["error"]]
        status = ("unavailable_or_unverified" if len(errors)==len(days) else
                  "partial_response" if errors or malformed or conflicts or any(p["possibly_truncated"] for p in packets) else
                  "verified_with_events" if valid else "verified_empty_sample")
        return {"competition_id":c.slug,"country":c.country,"league":c.league,
                "predictor_status":c.predictor_status,"history_candidate":c.history_candidate,
                "status":status,"events":len(valid),"malformed_events":malformed,
                "conflicting_events":len(conflicts),"successful_days":len(days)-len(errors),
                "observed_at_utc":packets[-1]["observed_at_utc"],"error":"; ".join(dict.fromkeys(errors)) or None,
                "samples":packets}
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        rows=list(pool.map(one,COMPETITIONS))
    return {"kind":"soccer_source_audit_684_v2","generated_at_utc":datetime.now(timezone.utc).isoformat(),
            "sample_dates":[d.isoformat() for d in days],
            "approved_competitions":len(rows),"statuses":dict(Counter(r["status"] for r in rows)),
            "new_predictors_enabled":0,"odds_used":False,"sources":rows,
            "note":"Sampled response identity is not proof of complete calendar coverage, historical completeness, license approval, calibration, or model certification."}


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--date",default=datetime.now(timezone.utc).date().isoformat())
    p.add_argument("--output",default="results/soccer-source-audit-683.json")
    args=p.parse_args()
    result=audit(date.fromisoformat(args.date))
    path=Path(args.output);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps(result["statuses"],ensure_ascii=False))
    for r in result["sources"]:
        print(r["competition_id"],r["status"],r["events"],r["error"] or "")


if __name__=="__main__":main()
