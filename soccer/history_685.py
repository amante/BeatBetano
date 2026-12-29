"""Score-only historical fallback with season-scoped, auditable identity reconciliation.

No odds are read as features or exported. Retrieval is retrospective. No BASE writes.
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date, datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import re

from soccer.competitions import COMPETITIONS
from soccer.history_684 import SOURCES, SEASONS, REVISION, audit_season, download

DIVISIONS = {"eng.1":"E0","eng.2":"E1","esp.1":"SP1","ger.1":"D1",
             "ita.1":"I1","fra.1":"F1","por.1":"P1","ned.1":"N1"}
FIELDS = ("Div","Date","HomeTeam","AwayTeam","FTHG","FTAG","FTR")
MIN_ANCHOR_DATES = 3


def url_for(slug, year):
    return (f"https://www.football-data.co.uk/mmz4281/"
            f"{year%100:02d}{(year+1)%100:02d}/{DIVISIONS[slug]}.csv")


def parse_csv(raw, slug, year):
    if len(raw)>8_000_000:
        raise ValueError("fallback size limit")
    try:
        decoded=raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        decoded=raw.decode("cp1252")
    reader=csv.reader(io.StringIO(decoded))
    header=next(reader,[])
    if any(header.count(k)!=1 for k in FIELDS):
        raise ValueError("missing or duplicated score-only columns")
    offsets=[header.index(k) for k in FIELDS]
    rows={}
    for cells in reader:
        if not any(c.strip() for c in cells):
            continue
        if len(cells)<=max(offsets):
            raise ValueError("truncated fallback row")
        div,day,home,away,hg,ag,result=(cells[i].strip() for i in offsets)
        if div!=DIVISIONS[slug] or not home or not away or home==away:
            raise ValueError("fallback division/team identity mismatch")
        if not re.fullmatch(r"\d{2}/\d{2}/(?:\d{2}|\d{4})",day):
            raise ValueError("invalid fallback date")
        d=datetime.strptime(day,"%d/%m/%Y" if len(day)==10 else "%d/%m/%y").date()
        if not date(year,7,1)<=d<date(year+1,7,1):
            raise ValueError("fallback date outside season")
        if not (re.fullmatch(r"[0-9]+",hg) and re.fullmatch(r"[0-9]+",ag)):
            raise ValueError("fallback missing or invalid full-time score")
        score=(int(hg),int(ag))
        expected="H" if score[0]>score[1] else "A" if score[0]<score[1] else "D"
        if result!=expected:
            raise ValueError("fallback result and full-time score disagree")
        if (home,away) in rows:
            raise ValueError("duplicate fallback fixture")
        rows[home,away]=(d.isoformat(),*score)
    if not rows:
        raise ValueError("fallback contains no scores")
    return rows


def is_playoff(slug, match):
    stage=match.get("round","")
    return slug=="eng.2" and (stage in {"Playoffs","Semifinals","Final",
                                        "Finals, Semifinals","Finals, Final"}
                              or (not stage and match.get("stage")=="Playoffs"))


def bind_teams(primary, fallback):
    """Infer names only from retrospective exact day+role+score anchors.

    This is identity evidence, not a prediction feature or a time-valid alias
    registry. All anchors must agree; no edit distance, guessed names or
    cross-season carryover. Reject ambiguous/non-bijective mappings.
    """
    candidates=defaultdict(list)
    index=defaultdict(set)
    for (home,away),value in fallback.items():
        index[("home",*value)].add(home)
        index[("away",*value)].add(away)
    teams=set()
    for m in primary:
        home,away=m["team1"].strip(),m["team2"].strip()
        teams.update((home,away))
        raw_score=m.get("score")
        score=raw_score.get("ft") if isinstance(raw_score,dict) else None
        if score is None:
            continue
        for role,name in (("home",home),("away",away)):
            key=(role,m["date"],*score)
            candidates[name].append((m["date"],index.get(key,set())))
    mapping={}
    evidence={}
    for team in sorted(teams):
        anchors=candidates[team]
        days={d for d,_ in anchors}
        if len(days)<MIN_ANCHOR_DATES:
            raise ValueError("insufficient identity anchors: "+team)
        common=set.intersection(*(set(names) for _,names in anchors))
        if len(common)!=1:
            raise ValueError("ambiguous or conflicting team identity: "+team)
        mapping[team]=next(iter(common))
        evidence[team]={"fallback_name":mapping[team],"distinct_anchor_dates":len(days)}
    if len(set(mapping.values()))!=len(mapping):
        raise ValueError("non-bijective fallback team mapping")
    return mapping,evidence


def reconcile_season(slug,year,primary_fetch=download,fallback_fetch=download):
    captured=[]
    def capture(url):
        raw=primary_fetch(url)
        captured.append(raw)
        return raw
    manifest,rows=audit_season(slug,year,fetch=capture)
    manifest["primary_status"]=manifest["status"]
    manifest["primary_games"]=manifest["games"]
    manifest["recovered_games"]=0
    manifest["fallback_status"]="not_needed" if manifest["status"]=="complete_candidate" else "not_attempted"
    # A malformed source is never repaired by replacing it wholesale.
    if manifest["status"]!="incomplete" or not captured:
        return manifest,rows
    source=url_for(slug,year)
    manifest["fallback_source"]=source
    try:
        raw=fallback_fetch(source)
        manifest["fallback_sha256"]=hashlib.sha256(raw).hexdigest()
        manifest["fallback_observed_at_utc"]=datetime.now(timezone.utc).isoformat()
        other=parse_csv(raw,slug,year)
        payload=json.loads(captured[0])
        regular=[m for m in payload["matches"] if not is_playoff(slug,m)]
        mapping,evidence=bind_teams(regular,other)
        manifest["identity_evidence"]=evidence
        primary_pairs={(mapping[m["team1"].strip()],mapping[m["team2"].strip()]) for m in regular}
        if set(other)-primary_pairs:
            raise ValueError("unexpected fallback fixture outside primary schedule")
        fills=set()
        for m in regular:
            pair=(mapping[m["team1"].strip()],mapping[m["team2"].strip()])
            value=other.get(pair)
            sc=m.get("score")
            ft=sc.get("ft") if isinstance(sc,dict) else None
            if ft is not None:
                if value!=(m["date"],*ft):
                    raise ValueError("observed source conflict: "+str(pair))
                continue
            if value is None or value[0]!=m["date"]:
                # No silent date adjustment, guessed result or score substitution.
                continue
            # A bare score array is NOT trusted as regulation FT without
            # independent exact corroboration. Reject malformed or conflicting arrays.
            if isinstance(sc,list) and (len(sc)!=2 or any(type(x) is not int or x<0 for x in sc)
                                        or tuple(sc)!=value[1:]):
                raise ValueError("ambiguous or conflicting legacy score array: "+str(pair))
            if sc is not None and not isinstance(sc,(dict,list)):
                raise ValueError("unsupported primary score encoding")
            if isinstance(sc,dict) and any(k in sc for k in ("et","p","pen","aet","pens")):
                raise ValueError("non-regulation primary score metadata")
            m["score"]={**(sc if isinstance(sc,dict) else {}),"ft":list(value[1:])}
            fills.add((m["team1"].strip(),m["team2"].strip()))
        manifest["matched_missing_scores"]=len(fills)
        amended=json.dumps(payload,ensure_ascii=False,sort_keys=True).encode()
        checked,output=audit_season(slug,year,fetch=lambda _:amended)
        if checked["status"]!="complete_candidate":
            manifest["fallback_status"]="incomplete_after_reconciliation"
            manifest["remaining_missing_scores"]=checked.get("missing_scores")
            return manifest,[]
        # Keep the actual source digests; the reserialized merged object is
        # not a downloaded source. Preserve primary results without changes.
        manifest.update(status="complete_candidate",games=checked["games"],
                        teams=checked["teams"],remaining_missing_scores=0,
                        reconciled_sha256=checked["sha256"],
                        fallback_status="reconciled",recovered_games=len(fills))
        for row in output:
            recovered=(row["home"],row["away"]) in fills
            row.update(source_sha256=manifest["fallback_sha256"] if recovered else manifest["sha256"],
                       observed_at_utc=manifest["fallback_observed_at_utc"] if recovered else manifest["observed_at_utc"],
                       source=source if recovered else manifest["source"],
                       primary_fixture_sha256=manifest["sha256"],
                       recovered_with_fallback=recovered,
                       evidence_type="retrospective_not_point_in_time")
        return manifest,output
    except Exception as exc:
        manifest.update(fallback_status="unavailable_or_quarantined",fallback_error=str(exc)[:250])
        return manifest,[]


def build(primary_fetch=download,fallback_fetch=download):
    jobs=[(slug,y) for slug in SOURCES for y in SEASONS]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(lambda x:reconcile_season(*x,primary_fetch,fallback_fetch),jobs))
    reports=[r for r,_ in results]
    games=[g for _,rs in results for g in rs]
    coverage=[{"competition_id":c.slug,"status":"audited" if c.slug in SOURCES else "historical_source_pending"}
              for c in COMPETITIONS]
    return {"kind":"soccer_history_685_v1","revision":REVISION,"sources":reports,
            "coverage":coverage,"statuses":dict(Counter(r["status"] for r in reports)),
            "fallback_statuses":dict(Counter(r["fallback_status"] for r in reports)),
            "candidate_games":len(games),"recovered_games":sum(r["recovered_games"] for r in reports),
            "odds_used":False,"model_activated":False,
            "note":"Research only; season-scoped retrospective identity evidence, not point-in-time availability or redistribution/license approval."},games


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output",default="results/soccer-history-685")
    args=p.parse_args()
    manifest,rows=build()
    path=Path(args.output);path.mkdir(parents=True,exist_ok=True)
    (path/"manifest.json").write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+"\n")
    (path/"candidate_games.jsonl").write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in rows))
    print(json.dumps({k:manifest[k] for k in ("statuses","fallback_statuses","candidate_games","recovered_games")}))
    for r in manifest["sources"]:
        print(r["competition_id"],r["season"],r["status"],r["fallback_status"],
              "primary",r["primary_games"],"recovered",r["recovered_games"],r.get("fallback_error",""))


if __name__=="__main__":
    main()
