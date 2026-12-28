"""Expanded source coverage and validation readiness, not live forecasts.
No raw inputs, individual IDs, market feature values or predictions exported.
"""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import re
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from tennis.player_elo import _ratings, _moment
from tennis.surface_catalog import resolve
from tennis.redesign import tournament_level
from tennis.technical_source_coverage import (parse, metrics, match_history, name, integer,
    scoreline, get_counts, download, source_url, MAX_BYTES, HOST, YEARS)

CITO_REF="db3d699191f4c19e03c73335499bf78cd8ade811"
CITO_BASE=f"https://raw.githubusercontent.com/Cito-GG/tennis-dataset/{CITO_REF}/"
CITO_FILES=("tennis-matches-sample-30d.csv","tennis-match-stats-sample-30d.csv")
CITO_LICENSE="https://github.com/Cito-GG/tennis-dataset/blob/"+CITO_REF+"/LICENSE"
CITO_CREDIT="TennisDataset.com (https://tennisdataset.com/) and TennisAPI.dev (https://tennisapi.dev/), CC BY 4.0"
MATCH_FIELDS={"match_id","tournament_id","tour","tier","surface","match_date","round","best_of",
              "winner_id","winner_name","loser_id","loser_name","score_raw","outcome"}
CITO_MAP={"ace":"ace","df":"df","svpt":"svpt","1stIn":"1st_in","1stWon":"1st_won",
          "2ndWon":"2nd_won","bpSaved":"bp_saved","bpFaced":"bp_faced"}
STATS_FIELDS={"match_id","tour","match_date","surface","winner_id","loser_id","winner_name","loser_name"}
STATS_FIELDS|={f"{s}_{v}" for s in ("w","l") for v in CITO_MAP.values()}
SR={"serve_won","return_won"}


def fetch(url,host):
    with urlopen(Request(url,headers={"User-Agent":"BeatBetano technical data coverage audit"}),timeout=40) as r:
        final=urlparse(r.geturl())
        if final.scheme!="https" or final.hostname!=host:
            raise ValueError("unexpected download origin")
        raw=r.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:
        raise ValueError("download size limit")
    return raw


def rows(raw,fields):
    reader=csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    if not reader.fieldnames or len(set(reader.fieldnames))!=len(reader.fieldnames) or not fields<=set(reader.fieldnames):
        raise ValueError("CSV schema missing required fields or duplicate column")
    # Discard all provider odds, Elo, probabilities and ranks before further processing.
    return [{k:r[k] for k in fields} for r in reader]


def unique_table(items):
    n=Counter(r["match_id"] for r in items)
    return {r["match_id"]:r for r in items if r["match_id"] and n[r["match_id"]]==1},sum(v for k,v in n.items() if not k or v!=1)


def cito_parse(match_raw,stat_raw):
    """Match and stats tables join only on matching exact source IDs and context."""
    ma,md=unique_table(rows(match_raw,MATCH_FIELDS))
    st,sd=unique_table(rows(stat_raw,STATS_FIELDS))
    audit=Counter(match_rows_unique=len(ma),stats_rows_unique=len(st),match_duplicate_rows=md,stats_duplicate_rows=sd)
    output=defaultdict(list)
    for mid,m in ma.items():
        if m["tour"] not in ("ATP","WTA"):
            audit["unknown_tour"]+=1;continue
        if m["outcome"]!="COMPLETED":
            audit["not_completed"]+=1;continue
        s=st.get(mid)
        if not s:
            audit["missing_boxscore"]+=1;continue
        if any(m[k]!=s[k] for k in ("tour","match_date","winner_id","loser_id","surface")) or any(
            name(m[k])!=name(s[k]) for k in ("winner_name","loser_name")):
            audit["boxscore_identity_conflict"]+=1;continue
        try:
            date=datetime.strptime(m["match_date"],"%Y-%m-%d").date()
            score=scoreline(m["score_raw"],integer(m["best_of"]))
            w,l=m["winner_id"],m["loser_id"]
            wn,ln=name(m["winner_name"]),name(m["loser_name"])
            if not score or not all((w,l,wn,ln,m["tournament_id"])) or w==l or wn==ln:
                raise ValueError("nonstandard or invalid match")
            normalized={f"{side}_{k}":s[f"{side}_{v}"] for side in ("w","l") for k,v in CITO_MAP.items()}
            stats=get_counts(normalized)
            surface=m["surface"].strip().lower()
            r={"key":(m["tournament_id"],mid),"week":date,"winner_id":w,"loser_id":l,
               "winner_name":wn,"loser_name":ln,"score":score,
               "surface":surface if surface in ("hard","clay","grass","carpet") else None,
               "round":m["round"],"stats":stats,"tier":m["tier"]}
            output[(m["tour"],date.year)].append(r)
        except (ValueError,TypeError,KeyError):
            audit["invalid_match_or_counts"]+=1
    return output,dict(audit)


def qualifying_round(value):
    s=name(value)
    # QF is a quarterfinal, not qualifying.
    return bool(re.search(r"\bqualif\w*\b",s) or re.fullmatch(r"q[1-4]",s))


def group(r,snapshot):
    meta=resolve(r,snapshot)
    level=tournament_level(r,meta)
    phase="qualifying" if qualifying_round(r.get("round")) else ("unknown" if not r.get("round") else "other_round")
    return level,phase,meta["surface"] if meta else "unknown"


def crosswalk(data,history,snapshot,*,qualifiers=False,actual_dates=False):
    if qualifiers:
        ix=[i for i,r in enumerate(history) if qualifying_round(r.get("round"))]
    else:
        ix=list(range(len(history)))
    matches,why=match_history(data,[history[j] for j in ix],snapshot,date_window=(-1,1) if actual_dates else (-2,21))
    return {ix[j]:data[i] for i,j in matches},dict(why)


def full(x):
    return SR<=metrics(x)


def consistent(a,b):
    if not a.get("stats") or not b.get("stats"):return True
    return all(x is None or y is None or x==y
               for side in ("w","l") for k,x in a["stats"][side].items() for y in (b["stats"][side][k],))


def expanded(history,main,quali,cito,snapshot):
    """Keep separate source rights + coverage. Conflicting overlap never counted in union."""
    matched={}
    for label,source,qual,dates in (("tml_main",main,False,False),("tml_qualifying",quali,True,False),("cito_cc_by",cito,False,True)):
        matched[label],_=crosswalk(source,history,snapshot,qualifiers=qual,actual_dates=dates)
    # TennisMyLife player IDs must remain mutually consistent across main/qualifying feeds.
    fwd,rev=defaultdict(set),defaultdict(set)
    for label in ("tml_main","tml_qualifying"):
        for j,s in matched[label].items():
            h=history[j]
            win=str(h["winner_player_id"]);other=str(h["away_player_id"] if win==str(h["home_player_id"]) else h["home_player_id"])
            for p,e in ((s["winner_id"],win),(s["loser_id"],other)):
                fwd[p].add(e);rev[e].add(p)
    withheld=set()
    for label in ("tml_main","tml_qualifying"):
        for j,s in matched[label].items():
            h=history[j];win=str(h["winner_player_id"]);other=str(h["away_player_id"] if win==str(h["home_player_id"]) else h["home_player_id"])
            if any(len(fwd[p])!=1 or len(rev[e])!=1 for p,e in ((s["winner_id"],win),(s["loser_id"],other))):
                withheld.add(j)
    details=defaultdict(Counter)
    totals=Counter()
    for j,h in enumerate(history):
        level,phase,surface=group(h,snapshot)
        groups=[details[("level",level)],details[("phase",phase)],details[("surface",surface)]]
        present={k:v[j] for k,v in matched.items() if j in v}
        a=present.get("tml_main");b=present.get("tml_qualifying");c=present.get("cito_cc_by")
        labels={"espn_finals"}
        if a and full(a):labels.add("tml_main_full")
        if b and full(b):labels.add("tml_qualifying_full")
        if c and full(c):labels.add("cito_cc_by_full")
        if j in withheld:
            labels.add("tml_crossfile_identity_conflict")
            a=b=None
        if a and b and not consistent(a,b):
            labels.add("tml_crossfile_stat_conflict")
            a=b=None
        tml=[x for x in (a,b) if x]
        if any(full(x) for x in tml):labels.add("tml_combined_full")
        if c and any(not consistent(x,c) for x in tml):
            labels.add("cross_provider_stat_conflict")
        elif (c and full(c)) or any(full(x) for x in tml):
            labels.add("union_full")
            if not any(full(x) for x in tml):labels.add("cito_incremental_full")
        if "tml_combined_full" in labels and "tml_main_full" not in labels:
            labels.add("qualifying_incremental_full")
        for d in [totals,*groups]:
            d.update(labels)
    return {"counts":dict(totals),"segments":{key:{v:dict(c) for (k,v),c in details.items() if k==key}
                  for key in ("level","phase","surface")},
            "source_candidate_matches":{k:len(v) for k,v in matched.items()},
            "strict_point_in_time_technical_matches":0,
            "validation_status":"coverage_only_provisional_identity_no_independent_holdout"}


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--history",default="frontend/data/history.json")
    p.add_argument("--output",default="results/tennis-coverage-expanded.json")
    p.add_argument("--noncommercial-coverage-only",required=True,action="store_true")
    args=p.parse_args()
    h=json.loads(Path(args.history).read_text())
    report={"odds_used":False,"raw_published":False,"production_changed":False,
            "cito":{"revision":CITO_REF,"license":CITO_LICENSE,"attribution":CITO_CREDIT},"tml":{"scope":"noncommercial coverage only",
            "terms":"https://stats.tennismylife.org/tennis-match-database"},"results":{}}
    errors=0
    cito={}
    try:
        files=[fetch(CITO_BASE+x,"raw.githubusercontent.com") for x in CITO_FILES]
        cito,diagnostics=cito_parse(*files)
        report["cito"].update(status="ok",files={x:hashlib.sha256(r).hexdigest() for x,r in zip(CITO_FILES,files)},
                              captured_at_utc=datetime.now(timezone.utc).isoformat(),diagnostics=diagnostics)
        if not sum(len(v) for v in cito.values()):raise ValueError("no valid Cito records")
    except (OSError,ValueError,TypeError,KeyError,csv.Error) as exc:
        report["cito"].update(status="error",error=str(exc)[:300]);errors+=1
    for tour in ("ATP","WTA"):
        report["results"][tour]={}
        for year in YEARS:
            entry={"sources":{}}
            sources={}
            for label,url in ([("main",source_url(tour,year))]+([("qualifying",f"https://{HOST}/data/atp_quali/{year}_atp_quali.csv")] if tour=="ATP" else [])):
                try:
                    raw=fetch(url,HOST)
                    data,c=parse(raw,year)
                    if not data:raise ValueError("empty valid rows")
                    sources[label]=data
                    entry["sources"][label]={"status":"ok","url":url,"sha256":hashlib.sha256(raw).hexdigest(),
                            "captured_at_utc":datetime.now(timezone.utc).isoformat(),"counts":dict(c)}
                except (OSError,ValueError,TypeError,KeyError,csv.Error) as exc:
                    entry["sources"][label]={"status":"error","url":url,"error":str(exc)[:300]};errors+=1
            snapshot=datetime.now(timezone.utc)
            hist=[r for r in _ratings(h,tour,snapshot)[0] if _moment(r["start_utc"]).year==year]
            entry.update(expanded(hist,sources.get("main",[]),sources.get("qualifying",[]),cito.get((tour,year),[]),snapshot))
            entry["status"]="partial" if any(s["status"]!="ok" for s in entry["sources"].values()) else "measured"
            report["results"][tour][str(year)]=entry
    report["validation_gate"]={"point_in_time":False,"independent_seasons":False,"promotion_allowed":False,
        "next":"review exact identity crosswalk; capture permitted stats at real observation time; freeze model; compare common cohort prospectively"}
    path=Path(args.output);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(report,indent=2,sort_keys=True)+"\n")
    print(json.dumps(report,indent=2,sort_keys=True))
    if errors:raise SystemExit(1)

if __name__=="__main__":main()
