"""Dated Daily Faceoff personnel and CBS availability observations (no market data)."""
import argparse
import gzip
import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from nhl.pulso_pregame_v7 import parse_utc
from nhl.rotowire_depth_chart_576 import Parser
from nhl.rotowire_evidence_475 import _resolve

CBS = "https://www.cbssports.com/nhl/injuries/"
DFO = "https://www.dailyfaceoff.com/teams/"
TEAMS = dict(zip(
    "ANA BOS BUF CAR CBJ CGY CHI COL DAL DET EDM FLA LAK MIN MTL NJD NSH NYI NYR OTT PHI PIT SEA SJS STL TBL TOR UTA VAN VGK WPG WSH".split(),
    "anaheim-ducks boston-bruins buffalo-sabres carolina-hurricanes columbus-blue-jackets calgary-flames chicago-blackhawks colorado-avalanche dallas-stars detroit-red-wings edmonton-oilers florida-panthers los-angeles-kings minnesota-wild montreal-canadiens new-jersey-devils nashville-predators new-york-islanders new-york-rangers ottawa-senators philadelphia-flyers pittsburgh-penguins seattle-kraken san-jose-sharks st-louis-blues tampa-bay-lightning toronto-maple-leafs utah-mammoth vancouver-canucks vegas-golden-knights winnipeg-jets washington-capitals".split()))
CITIES = dict(zip(TEAMS, "Anaheim|Boston|Buffalo|Carolina|Columbus|Calgary|Chicago|Colorado|Dallas|Detroit|Edmonton|Florida|Los Angeles|Minnesota|Montreal|New Jersey|Nashville|N.Y. Islanders|N.Y. Rangers|Ottawa|Philadelphia|Pittsburgh|Seattle|San Jose|St. Louis|Tampa Bay|Toronto|Utah|Vancouver|Vegas|Winnipeg|Washington".split("|")))
ROLES = {"Forwards":"forward", "Defensive Pairings":"defense", "Goalies":"goalie"}
ET = ZoneInfo("America/New_York")


def fetch(url):
    with urlopen(Request(url, headers={"User-Agent":"BeatBetano-PULSO/1.0","Accept":"text/html","Cache-Control":"no-cache"}), timeout=15) as response:
        raw = response.read(8_000_001)
    if len(raw)>8_000_000:
        raise ValueError("Oversized provider response")
    return raw, dict(url=url, sha256=hashlib.sha256(raw).hexdigest(),
                     captured_at_utc=datetime.now(timezone.utc).isoformat(), official=False)


def tree(raw):
    parser = Parser()
    parser.feed(raw.decode("utf-8", "replace"))
    return parser.root


def direct(node):
    return " ".join(" ".join(node.parts).split())


def dfo_parse(raw, code, roster, captured_at):
    root = tree(raw)
    slug = TEAMS[code]
    # Match the explicit team page heading; never infer a club from a player link.
    headers = [n.text() for n in root.descendants() if n.tag == "h1"]
    expected = slug.replace("-", " ") + " nhl line combinations"
    if expected not in [h.casefold() for h in headers]:
        raise ValueError("Missing Daily Faceoff team heading")
    updated = set()
    for n in root.descendants():
        for match in re.findall(r"Last updated:\s*(\d{4}-\d\d-\d\dT[0-9:.]+Z)", n.text() if n.tag in ("p","span","time") else direct(n)):
            updated.add(match)
    if len(updated)!=1:
        raise ValueError("Missing or ambiguous Daily Faceoff timestamp")
    stamp = parse_utc(updated.pop())
    capture = parse_utc(captured_at)
    if stamp>capture or capture-stamp>timedelta(hours=36):
        raise ValueError("Stale or future Daily Faceoff update")
    role = None
    players = []
    seen = set()
    for n in root.descendants():
        label = n.text() if n.tag in ("h2","h3","h4","h5","h6") else direct(n)
        if label in ROLES:
            role = ROLES[label]
        elif label in ("Injuries","1st Powerplay Unit","2nd Powerplay Unit","1st Penalty Kill Unit","2nd Penalty Kill Unit","Boston Bruins Team Cap Summary") or label.endswith("Team Cap Summary"):
            role = None
        if role and n.tag=="a" and re.search(r"/players/news/[^/]+/\d+", n.attrs.get("href","")):
            person = _resolve(n.text(), roster, role)
            pid = person.get("player_id")
            if type(pid) is int and pid not in seen:
                seen.add(pid)
                players.append(dict(person, position_group=role))
    if not players:
        raise ValueError("No identifiable Daily Faceoff personnel")
    return {"updated_at_utc":stamp.isoformat(),"players":players}


def near_date(value, reference):
    """Unambiguous recent month/day with the printed weekday, if present."""
    for fmt in ("%a, %b %d","%b %d"):
        for year in (reference.year-1,reference.year,reference.year+1):
            try:
                item=datetime.strptime(value+" "+str(year),fmt+" %Y").date()
            except ValueError:
                continue
            if item.strftime(fmt).replace(" 0"," ")!=value.replace(" 0"," "):
                continue
            if abs((item-reference).days)<=183:
                return item
    return None


def cbs_parse(raw, rosters, captured_at):
    day=parse_utc(captured_at).astimezone(ET).date()
    cities={v.casefold():k for k,v in CITIES.items()}
    cities.update({"ny islanders":"NYI","ny rangers":"NYR","new york islanders":"NYI","new york rangers":"NYR"})
    team=None
    output={}
    for n in tree(raw).descendants():
        label=n.text() if n.tag in ("h2","h3","h4","h5","h6") else direct(n)
        if label.casefold() in cities:
            team=cities[label.casefold()]
        if n.tag!="table" or team is None:
            continue
        rows=[x for x in n.descendants() if x.tag=="tr"]
        if not rows:
            continue
        header=[x.text().casefold() for x in rows[0].children if x.tag in ("th","td")]
        if header!=["player","position","updated","injury","injury status"]:
            continue
        for row in rows[1:]:
            cells=[x for x in row.children if x.tag=="td"]
            if len(cells)!=5:
                continue
            pos=cells[1].text()
            role="goalie" if pos=="G" else "defense" if pos=="D" else "forward" if pos in ("C","LW","RW","F") else None
            if not role:
                continue
            updated=near_date(cells[2].text(),day)
            if not updated or updated>day:
                continue
            names=[x.text() for x in cells[0].descendants() if x.tag in ("a","span")]
            names.append(cells[0].text())
            identities={p["player_id"]:p for name in names if name
                         for p in [_resolve(name, rosters.get(team,{}), role)] if type(p.get("player_id")) is int}
            if len(identities)!=1:
                continue
            p=next(iter(identities.values()))
            status=cells[4].text()
            until=re.search(r"out until at least ([A-Z][a-z]{2} \d{1,2})",status,re.I)
            limit=near_date(until.group(1),day) if until else None
            # Equal return date and day-to-day are not firm absences.
            out=bool(limit and limit>day and (status.startswith("IR.") or status.startswith("Expected to be out")))
            output.setdefault(team,[]).append(dict(p, position_group=role,
                reported_status=("IR" if status.startswith("IR.") else "OUT") if out else None,
                reported_status_text=status, updated_date=updated.isoformat(),
                out_until_date=limit.isoformat() if limit else None))
        team=None
    return output


def collect(report, roster_data, getter=fetch):
    rosters={x["team"]:x for x in roster_data["rosters"]}
    codes=sorted({g[k] for g in report["games"] for k in ("home","away")} & TEAMS.keys())
    urls={code:DFO+TEAMS[code]+"/line-combinations" for code in codes}
    urls["CBS"]=CBS
    def get(item):
        code,url=item
        try:
            raw,source=getter(url)
            if source["url"]!=url or hashlib.sha256(raw).hexdigest()!=source["sha256"]:
                raise ValueError("Provider capture provenance mismatch")
            parsed=cbs_parse(raw,rosters,source["captured_at_utc"]) if code=="CBS" else dfo_parse(raw,code,rosters.get(code,{}),source["captured_at_utc"])
            return code,{"status":"observed" if parsed else "empty","source":source,"data":parsed},raw
        except (OSError,ValueError,KeyError,TypeError) as error:
            return code,{"status":"unavailable","reason":str(error)[:180]},None
    with ThreadPoolExecutor(max_workers=6) as pool:
        observations=list(pool.map(get,urls.items()))
    return dict(kind="nhl_alternate_lineup_sources_654",official=False,probabilities_modified=False,
                schedule_date=report["date"], observations={code:row for code,row,_ in observations}), {
                code:raw.decode("utf-8","replace") for code,_,raw in observations if raw is not None}


def main():
    p=argparse.ArgumentParser()
    for key in ("report","rosters","output"):
        p.add_argument("--"+key,required=True)
    a=p.parse_args()
    result,raw=collect(json.loads(Path(a.report).read_text()),json.loads(Path(a.rosters).read_text()))
    out=Path(a.output)
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2))
    out.with_suffix(".sources.json.gz").write_bytes(gzip.compress(json.dumps(raw).encode(),mtime=0))
    print(json.dumps({k:v["status"] for k,v in result["observations"].items()}))


if __name__=="__main__":
    main()
