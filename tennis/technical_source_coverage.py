"""Non-commercial source coverage audit only. No raw data or forecast publication.

Source: TennisMyLife, public season CSVs; personal/educational/non-commercial
research terms. No use for an operational or commercial predictor is authorized
by this audit. The provider deliberately publishes these download URLs.
"""
from collections import Counter, defaultdict
import argparse
import csv
from datetime import datetime, timezone, timedelta
import hashlib
import io
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from tennis.player_elo import _ratings, _moment
from tennis.surface_catalog import resolve
from tennis.technical_evidence import counts, ratios

SOURCE = "TennisMyLife"
TERMS = "https://stats.tennismylife.org/tennis-match-database"
HOST = "stats.tennismylife.org"
YEARS = (2024, 2025, 2026)
MAX_BYTES = 20_000_000
FIELDS = {"serve_points":"svpt","first_in":"1stIn","first_won":"1stWon",
          "second_won":"2ndWon","aces":"ace","double_faults":"df"}
REQUIRED = {"tourney_id","tourney_date","match_num","surface","winner_id",
            "loser_id","winner_name","loser_name","score","best_of","round"}
REQUIRED |= {side+"_"+v for side in ("w","l") for v in (*FIELDS.values(),"bpSaved","bpFaced")}
LEGAL = {(6,n) for n in range(5)} | {(7,5),(7,6)}


def name(s):
    # Punctuation and accents normalized, but never initials, token reorder or fuzzy matches.
    plain=unicodedata.normalize("NFKD",str(s or "").casefold())
    return " ".join(re.sub(r"[^\w]+"," ","".join(c for c in plain if not unicodedata.combining(c))).split())


def integer(s):
    s=str(s or "").strip() if s != 0 else "0"
    if not s:
        return None
    if not re.fullmatch(r"[0-9]+(?:\.0+)?",s):
        raise ValueError("non-integer count")
    return int(s.split(".")[0])


def scoreline(score, best_of):
    """Winner-first exact standard score, ignoring only explicit tiebreak points."""
    if best_of not in (3,5):
        return None
    pairs=[]
    for token in str(score or "").split():
        m=re.fullmatch(r"(\d+)-(\d+)(?:\(\d+\))?",token)
        if not m:
            return None
        x,y=map(int,m.groups())
        if (max(x,y),min(x,y)) not in LEGAL:
            return None
        pairs.append((x,y))
    need=best_of//2+1
    w=l=0
    for i,(x,y) in enumerate(pairs):
        w+=x>y;l+=y>x
        if (w>=need or l>=need) and i!=len(pairs)-1:
            return None
    return tuple(pairs) if w==need and l<need and pairs[-1][0]>pairs[-1][1] else None


def espn_score(r):
    a,b=r.get("home_sets"),r.get("away_sets")
    if not isinstance(a,list) or not isinstance(b,list) or len(a)!=len(b):
        return None
    if any(type(x) not in (int,float) or not 0<=x<=7 or int(x)!=x for x in a+b):
        return None
    if str(r["winner_player_id"])!=str(r["home_player_id"]):
        a,b=b,a
    s=" ".join(f"{int(x)}-{int(y)}" for x,y in zip(a,b))
    return scoreline(s,5 if sum(x>y for x,y in zip(a,b))==3 else 3)


def get_counts(r):
    sides={}
    for side,other in (("w","l"),("l","w")):
        result={k:integer(r[side+"_"+v]) for k,v in FIELDS.items()}
        faced,saved=integer(r[other+"_bpFaced"]),integer(r[other+"_bpSaved"])
        if faced is not None and saved is not None and saved>faced:
            raise ValueError("breaks saved exceed faced")
        result["bp_opportunities"]=faced
        result["bp_converted"]=faced-saved if None not in (faced,saved) else None
        sides[side]=counts(result)
    return sides


def parse(raw, year):
    """Validate counts and standard completed results; keep only allowlisted sports fields."""
    reader=csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    if not reader.fieldnames or len(set(reader.fieldnames))!=len(reader.fieldnames) or not REQUIRED.issubset(reader.fieldnames):
        raise ValueError("CSV schema missing required fields or duplicate columns")
    out=[]
    audit=Counter()
    seen=Counter()
    for r in reader:
        audit["raw_rows"]+=1
        try:
            edition=str(r["tourney_id"]).strip()
            mid=str(r["match_num"]).strip()
            week=datetime.strptime(r["tourney_date"],"%Y%m%d").date()
            if week.year!=year and not (week.year==year-1 and week.month==12):
                raise ValueError("season mismatch")
            w,l=str(r["winner_id"]).strip(),str(r["loser_id"]).strip()
            wn,ln=name(r["winner_name"]),name(r["loser_name"])
            if not all((edition,mid,w,l,wn,ln)) or w==l or wn==ln or w.lower() in ("nan","none") or l.lower() in ("nan","none"):
                raise ValueError("invalid or ambiguous identities")
            key=(edition,mid)
            seen[key]+=1
            score=scoreline(r["score"],integer(r["best_of"]))
            if not score:
                audit["nonstandard_or_incomplete_score"]+=1
                continue
            surf=str(r["surface"]).strip().lower()
            row={"key":key,"week":week,"winner_id":w,"loser_id":l,"winner_name":wn,"loser_name":ln,
                 "score":score,"surface":surf if surf in ("hard","clay","grass","carpet") else None,
                 "round":str(r["round"]).strip().upper()}
            try:
                row["stats"]=get_counts(r)
            except (ValueError,TypeError,KeyError):
                audit["invalid_counts"]+=1
                row["stats"]=None
            out.append(row)
        except (ValueError,TypeError,KeyError):
            audit["invalid_identity_or_date"]+=1
    accepted=[r for r in out if seen[r["key"]]==1]
    audit["duplicate_identity_rows_excluded"]=len(out)-len(accepted)
    audit["standard_unique_rows"]=len(accepted)
    return accepted,audit


def metrics(row):
    if not row["stats"]:
        return set()
    w,l=row["stats"]["w"],row["stats"]["l"]
    a,b=ratios(w,l),ratios(l,w)
    return {k for k in a if a[k] is not None and b[k] is not None}


def match_history(source,history,snapshot,*,date_window=(-2,21)):
    """Conservative *candidate* crosswalk, not an auto-approved evidence ledger."""
    index=defaultdict(list)
    for i,r in enumerate(source):
        index[(r["winner_name"],r["loser_name"],r["score"])].append(i)
    raw_edges=[]
    reasons=Counter()
    for j,h in enumerate(history):
        a,b=name(h.get("home")),name(h.get("away"))
        a_id,b_id=str(h["home_player_id"]),str(h["away_player_id"])
        if str(h["winner_player_id"])!=a_id:
            a,b=b,a;a_id,b_id=b_id,a_id
        score=espn_score(h)
        if not score or not a or not b or a==b:
            reasons["espn_invalid_score_or_names"]+=1;continue
        day=_moment(h["start_utc"]).date()
        meta=resolve(h,snapshot)
        hits=[]
        for i in index.get((a,b,score),[]):
            r=source[i]
            # Source date is tournament week, NOT actual match time.
            if not date_window[0]<=(day-r["week"]).days<=date_window[1]:
                continue
            if meta and r["surface"] and meta["surface"]!=r["surface"]:
                continue
            hits.append(i)
        if len(hits)!=1:
            reasons["ambiguous_candidates" if hits else "no_candidate"]+=1;continue
        i=hits[0]
        raw_edges.append((i,j,a_id,b_id))
    # Reciprocal uniqueness for match and player IDs; conflicting IDs withheld.
    occurrences=Counter(i for i,_,_,_ in raw_edges)
    forward,reverse=defaultdict(set),defaultdict(set)
    for i,j,a,b in raw_edges:
        if occurrences[i]!=1:continue
        r=source[i]
        for sid,eid in ((r["winner_id"],a),(r["loser_id"],b)):
            forward[sid].add(eid);reverse[eid].add(sid)
    edges=[]
    for i,j,a,b in raw_edges:
        if occurrences[i]!=1:
            reasons["source_match_reused"]+=1;continue
        r=source[i]
        if any(len(forward[sid])!=1 or len(reverse[eid])!=1
               for sid,eid in ((r["winner_id"],a),(r["loser_id"],b))):
            reasons["player_crosswalk_conflict"]+=1;continue
        edges.append((i,j))
    # Edition consensus is independently checked across multiple matches.
    ef,er=defaultdict(set),defaultdict(set)
    support=Counter()
    for i,j in edges:
        provider=source[i]["key"][0]
        espn=str(history[j].get("tournament_id") or "")
        if not espn:continue
        ef[provider].add(espn);er[espn].add(provider);support[(provider,espn)]+=1
    confirmed=[]
    for i,j in edges:
        p=source[i]["key"][0];e=str(history[j].get("tournament_id") or "")
        if not e or len(ef[p])!=1 or len(er[e])!=1 or support[(p,e)]<3:
            reasons["edition_consensus_insufficient_or_conflicting"]+=1;continue
        confirmed.append((i,j))
    return confirmed,reasons


def source_url(tour,year):
    return f"https://{HOST}/data/{year}{'_wta' if tour=='WTA' else ''}.csv"


def download(tour,year):
    url=source_url(tour,year)
    with urlopen(Request(url,headers={"User-Agent":"BeatBetano non-commercial coverage research"}),timeout=40) as r:
        final=urlparse(r.geturl())
        if final.scheme!="https" or final.hostname!=HOST:
            raise ValueError("unexpected download origin")
        raw=r.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:
        raise ValueError("season CSV exceeds limit")
    return raw


def audit(raw,year,history,snapshot):
    data,c=parse(raw,year)
    total=Counter()
    for r in data:
        total.update(metrics(r))
    matched,reasons=match_history(data,history,snapshot)
    coverage=Counter()
    by_surface=defaultdict(Counter)
    full=0
    for i,j in matched:
        m=metrics(data[i])
        coverage.update(m)
        by_surface[data[i]["surface"] or "unknown"]["matched"]+=1
        if {"serve_won","return_won"}<=m:
            full+=1
            by_surface[data[i]["surface"] or "unknown"]["serve_return"]+=1
    return {"source_sha256":hashlib.sha256(raw).hexdigest(),"source_counts":dict(c),
            "source_two_player_metric_counts":dict(total),"espn_normal_finals":len(history),
            "candidate_matches_after_consensus":len(matched),"match_with_serve_return":full,
            "matched_two_player_metric_counts":dict(coverage),"by_surface":dict(by_surface),
            "withheld":dict(reasons),"identity_status":"provisional_needs_review",
            "strict_historical_technical_samples":0}


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--history",default="frontend/data/history.json")
    p.add_argument("--output",default="results/tennis-technical-coverage.json")
    p.add_argument("--years",nargs="+",type=int,choices=YEARS,default=list(YEARS))
    p.add_argument("--noncommercial-coverage-only",action="store_true",required=True)
    args=p.parse_args()
    h=json.loads(Path(args.history).read_text())
    if not isinstance(h,list):raise ValueError("expected history list")
    report={"source":SOURCE,"terms":TERMS,"scope":"noncommercial_aggregate_coverage_only",
            "raw_data_published":False,"odds_used":False,"production_authorized":False,
            "historical_capture_backdated":False,"results":{}}
    failures=0
    for tour in ("ATP","WTA"):
        report["results"][tour]={}
        for year in args.years:
            entry={"url":source_url(tour,year)}
            try:
                raw=download(tour,year)
                # Clock records actual retrieval, not the match date.
                snapshot=datetime.now(timezone.utc)
                rows=[r for r in _ratings(h,tour,snapshot)[0]
                      if _moment(r["start_utc"]).year==year]
                entry.update(audit(raw,year,rows,snapshot))
                entry["observed_at_utc"]=snapshot.isoformat()
                entry["status"]="coverage_measured" if entry["source_counts"]["standard_unique_rows"] else "empty_source"
                failures+=entry["status"]!="coverage_measured"
            except (OSError,ValueError,TypeError,KeyError,csv.Error) as exc:
                entry.update(status="source_error",error=str(exc)[:300])
                failures+=1
            report["results"][tour][str(year)]=entry
    path=Path(args.output)
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(report,indent=2,sort_keys=True)+"\n")
    print(json.dumps(report,indent=2,sort_keys=True))
    # Explicit failure with report still uploaded; no false green on unreachable feeds.
    if failures:raise SystemExit(1)


if __name__=="__main__":
    main()
