"""CLI for the technical source probe and research evaluation."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from urllib.request import Request, urlopen
from tennis.player_elo import _ratings, _moment
from tennis.scoreboard import parse_scoreboard
from tennis.technical_evidence import evidence, inspect_scoreboard, visible_evidence
from tennis.technical_level import retrospective, forecast
from tennis.challenger import paired_metrics


def read(path):
    return json.loads(Path(path).read_text())


def write(path, data):
    p=Path(path)
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(data,indent=2,ensure_ascii=False)+"\n")


def probe(day):
    out={}
    dates=datetime.strptime(day,"%Y-%m-%d").strftime("%Y%m%d")
    for tour in ("ATP","WTA"):
        url=f"https://site.api.espn.com/apis/site/v2/sports/tennis/{tour.lower()}/scoreboard?dates={dates}"
        try:
            with urlopen(Request(url,headers={"User-Agent":"BeatBetano research source probe"}),timeout=30) as response:
                raw=response.read(30_000_001)
            if len(raw)>30_000_000:
                raise ValueError("response exceeds 30 MB")
            payload=json.loads(raw)
            rows,errors=parse_scoreboard(payload,tour,datetime.now(timezone.utc).isoformat())
            stats=inspect_scoreboard(payload)
            out[tour]={"url":url,"source_sha256":hashlib.sha256(raw).hexdigest(),
                       "singles_rows":len(rows),"normal_finals":sum(r["normal_completion"] for r in rows),
                       "parser_errors":len(errors),"statistics_inventory_all_draws":stats,
                       "status":"schema_review_required" if stats.get("competitors_with_statistics") else "no_statistics_returned"}
        except (OSError,ValueError,TypeError,KeyError) as exc:
            out[tour]={"url":url,"status":"source_error","error":str(exc)}
    return out


def strict_eval(history,ledger,snapshot):
    """Replay day cutoffs; no fabricated historical availability, same-event pairs."""
    results={}
    for tour in ("ATP","WTA"):
        rows=_ratings(history,tour,snapshot)[0]
        first=min((_moment(r["available_at_utc"]) for r in rows),default=snapshot)
        first_tech=min((_moment(e["available_at_utc"]) for e in ledger if e.get("tour")==tour),default=snapshot)
        pairs={k:[] for k in ("tas_only","technical_only","joint")}
        common={k:[] for k in pairs}
        coverage=Counter()
        for row in rows:
            t=_moment(row["start_utc"])
            day=t.replace(hour=0,minute=0,second=0,microsecond=0)
            if day<=first or t<=day:
                continue
            # No later observation/conflict can enter the strict historical feature set.
            visible=[]
            for r in history:
                try:
                    if _moment(r["observed_at_utc"])<day:
                        visible.append(r)
                except (KeyError,TypeError,ValueError):
                    pass
            pred=forecast(row,visible,ledger if day>first_tech else [],day)["probabilities"]
            if pred.get("base") is None:
                continue
            coverage["base"]+=1
            y=int(str(row["winner_player_id"])==str(row["home_player_id"]))
            for k in pairs:
                if pred.get(k) is not None:
                    pairs[k].append((pred["base"],pred[k],y))
            if all(pred.get(k) is not None for k in pairs):
                for k in pairs:
                    common[k].append((pred["base"],pred[k],y))
        results[tour]={"base_eligible":coverage["base"],
                       "paired":{k:paired_metrics(v) for k,v in pairs.items()},
                       "common":{k:paired_metrics(v) for k,v in common.items()},
                       "technical_matches_visible_now":sum(visible_evidence(ledger,r,snapshot) is not None for r in rows)}
    return results


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--history",default="frontend/data/history.json")
    p.add_argument("--ledger",default="tennis/data/technical_evidence.json")
    p.add_argument("--reviewed-import",help="JSON list of reviewed exact-ID official match counters")
    p.add_argument("--probe-date",default="2026-10-28")
    p.add_argument("--skip-probe",action="store_true")
    p.add_argument("--output",default="results/tennis-technical-audit.json")
    args=p.parse_args()
    snapshot=datetime.now(timezone.utc)
    history=read(args.history)
    ledger=read(args.ledger) if Path(args.ledger).exists() else []
    if args.reviewed_import:
        raw=read(args.reviewed_import)
        lookup={(t,str(r["source_event_id"])):r for t in ("ATP","WTA") for r in _ratings(history,t,snapshot)[0]}
        added=[]
        for item in raw:
            row=lookup[(item["tour"],str(item["match_id"]))]
            e=evidence(row,item,snapshot.isoformat())
            if not any(x["payload_sha256"]==e["payload_sha256"] for x in ledger+added):
                added.append(e)
        ledger+=added
        write(args.ledger,ledger)
    result={"captured_at_utc":snapshot.isoformat(),"odds_used":False,"automatic_promotion":False,
            "source_probe":None if args.skip_probe else probe(args.probe_date),
            "historical_tas":retrospective(history,snapshot),
            "strict_observed_time":strict_eval(history,ledger,snapshot),
            "ledger_observations":len(ledger),
            "verdict":"experiment_only"}
    write(args.output,result)
    print(json.dumps(result,indent=2))


if __name__=="__main__":
    main()
