"""Read-only audit of approved provider slugs; no historical import or odds."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from soccer.competitions import COMPETITIONS
from soccer.scoreboard_pool import acquire, WORKERS
from frontend.collect_daily import get_json, parse_event


def audit(as_of, fetch=get_json):
    # A 30-day window avoids equating a quiet matchday with unsupported coverage.
    # Some leagues may be between seasons: a valid empty window is distinct.
    start = as_of-timedelta(days=30)
    dates = f"{start:%Y%m%d}-{as_of:%Y%m%d}"
    def one(c):
        packet = acquire(c,dates,fetch)
        malformed = 0
        valid = []
        for e in packet["events"]:
            try:
                game=parse_event(e,"soccer",c.country,c.league)
                if not game or not e.get("id") or "Unknown" in (game["home"],game["away"]):
                    raise ValueError("invalid event")
                valid.append(game)
            except (ValueError,KeyError,TypeError,AttributeError):
                malformed+=1
        status = ("unavailable_or_unverified" if packet["error"] else
                  "partial_response" if malformed or packet["possibly_truncated"] else
                  "verified_with_events" if valid else "verified_empty_window")
        return {"competition_id":c.slug,"country":c.country,"league":c.league,
                "predictor_status":c.predictor_status,"history_candidate":c.history_candidate,
                "status":status,"events":len(valid),"malformed_events":malformed,
                "observed_at_utc":packet["observed_at_utc"],"error":packet["error"]}
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        rows=list(pool.map(one,COMPETITIONS))
    return {"kind":"soccer_source_audit_683_v1","generated_at_utc":datetime.now(timezone.utc).isoformat(),
            "window_start":start.isoformat(),"window_end":as_of.isoformat(),
            "approved_competitions":len(rows),"statuses":dict(Counter(r["status"] for r in rows)),
            "new_predictors_enabled":0,"odds_used":False,"sources":rows,
            "note":"Verified response identity is not historical completeness, license approval, calibration, or model certification."}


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
