"""Pinned, retrospective full-time historical staging; never feeds BASE automatically."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from urllib.request import urlopen

from soccer.competitions import COMPETITIONS

REVISION = "d2e7f3a19cc33c927bc094a6206e6251475cfa20"
# Only regular double round-robin seasons with explicit expected team counts.
SOURCES = {
    "eng.1": ("en.1", ("English Premier League",), 20),
    "eng.2": ("en.2", ("English Championship",), 24),
    "esp.1": ("es.1", ("Spain Primera División", "Primera División de España"), 20),
    "ger.1": ("de.1", ("Deutsche Bundesliga",), 18),
    "ita.1": ("it.1", ("Italian Serie A",), 20),
    "fra.1": ("fr.1", ("French Ligue 1",), 18),
    "por.1": ("pt.1", ("Portuguese Primeira Liga",), 18),
    "ned.1": ("nl.1", ("Netherlands Eredivisie",), 18),
}
SEASONS = tuple(range(2021, 2026))


def download(url):
    with urlopen(url, timeout=12) as response:
        return response.read(8_000_001)


def audit_season(slug, year, fetch=download):
    code, names, teams = SOURCES[slug]
    if slug == "fra.1" and year < 2023:
        teams = 20
    season = f"{year}-{(year+1)%100:02d}"
    source = f"https://raw.githubusercontent.com/openfootball/football.json/{REVISION}/{season}/{code}.json"
    manifest = dict(competition_id=slug, season=season, source=source,
                    expected_teams=teams, expected_games=teams*(teams-1),
                    status="unavailable", games=0, training_approved=False,
                    evidence_type="retrospective_not_point_in_time")
    rows = []
    try:
        raw = fetch(source)
        manifest.update(sha256=hashlib.sha256(raw).hexdigest(),
                        observed_at_utc=datetime.now(timezone.utc).isoformat())
        if len(raw)>8_000_000:
            raise ValueError("source size limit")
        payload = json.loads(raw)
        label = f"{year}/{(year+1)%100:02d}"
        if payload.get("name") not in {f"{name} {label}" for name in names}:
            raise ValueError("source competition/season identity mismatch")
        if not isinstance(payload.get("matches"),list):
            raise ValueError("missing matches array")
        seen = set()
        excluded_playoffs = missing = 0
        round_counts = Counter()
        for match in payload["matches"]:
            stage = match.get("round","")
            if slug == "eng.2" and (stage in {"Playoffs","Semifinals","Final","Finals, Semifinals","Finals, Final"}
                                     or (not stage and match.get("stage")=="Playoffs")):
                excluded_playoffs += 1
                continue
            m = re.fullmatch(r"(?:Regular, )?Matchday (\d+)" if slug=="eng.2" else r"Matchday (\d+)",stage)
            if not m or not 1<=int(m[1])<=2*(teams-1):
                raise ValueError(f"unknown or invalid regular-season round: {stage}")
            home, away = match["team1"].strip(), match["team2"].strip()
            if not home or not away or home==away or (home,away) in seen:
                raise ValueError("invalid or repeated fixture")
            seen.add((home,away))
            played = date.fromisoformat(match["date"])
            if not date(year,7,1)<=played<date(year+1,7,1):
                raise ValueError("fixture date outside season")
            score = match.get("score")
            ft = score.get("ft") if isinstance(score,dict) else None
            if ft is None:
                missing += 1
                continue
            if not isinstance(ft,list) or len(ft)!=2 or any(type(v) is not int or v<0 for v in ft):
                raise ValueError("invalid regulation full-time score")
            if any(k in score for k in ("et","p","pen","aet","pens")):
                raise ValueError("extra-time or penalty score in regular season")
            round_counts[int(m[1])]+=1
            rows.append(dict(competition_id=slug,season=season,date=played.isoformat(),
                             home=home,away=away,hg=ft[0],ag=ft[1],
                             source_sha256=manifest["sha256"],
                             observed_at_utc=manifest["observed_at_utc"]))
        names_seen={name for row in rows for name in (row["home"],row["away"])}
        pairs={(row["home"],row["away"]) for row in rows}
        expected={(a,b) for a in names_seen for b in names_seen if a!=b}
        complete=(len(names_seen)==teams and pairs==expected
                  and len(rows)==teams*(teams-1) and missing==0
                  and all(round_counts[i]==teams//2 for i in range(1,2*teams-1)))
        manifest.update(status="complete_candidate" if complete else "incomplete",
                        games=len(rows),teams=len(names_seen),missing_scores=missing,
                        excluded_playoffs=excluded_playoffs)
        # A complete retrospective source is still not proof of point-in-time availability,
        # model certification, or permission for commercial reuse.
        return manifest, sorted(rows,key=lambda r:(r["date"],r["home"],r["away"])) if complete else []
    except Exception as exc:
        manifest.update(status="quarantined" if "sha256" in manifest else "unavailable",
                        error=str(exc)[:250])
        return manifest, []


def build(fetch=download):
    jobs=[(slug,year) for slug in SOURCES for year in SEASONS]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(lambda x:audit_season(*x,fetch=fetch),jobs))
    manifest=[r[0] for r in results]
    games=[row for _,rows in results for row in rows]
    coverage=[dict(competition_id=c.slug,
                   status="audited" if c.slug in SOURCES else "historical_source_pending")
              for c in COMPETITIONS]
    return {"kind":"soccer_history_684_v1","revision":REVISION,"sources":manifest,
            "coverage":coverage,"statuses":dict(Counter(r["status"] for r in manifest)),
            "candidate_games":len(games),"odds_used":False,"model_activated":False},games


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--output",default="results/soccer-history-684")
    args=p.parse_args()
    manifest,rows=build()
    path=Path(args.output);path.mkdir(parents=True,exist_ok=True)
    (path/"manifest.json").write_text(json.dumps(manifest,indent=2,ensure_ascii=False)+"\n")
    (path/"candidate_games.jsonl").write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in rows))
    print(json.dumps(manifest["statuses"]), "candidate games:", len(rows))
    for r in manifest["sources"]:
        print(r["competition_id"],r["season"],r["status"],r["games"],r.get("error",""))


if __name__=="__main__":
    main()
