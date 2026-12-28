"""Bounded, identity-checked soccer scoreboard acquisition, no model or odds."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from soccer.competitions import COMPETITIONS, BY_SLUG

BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer/"
TZ = ZoneInfo("America/Santiago")
WORKERS = 4
LIMIT = 300


def scoreboard_url(slug, dates):
    return f"{BASE}{slug}/scoreboard?dates={dates}&limit={LIMIT}"


def inspect_payload(payload, slug):
    """A 200 with an empty body or wrong league is not an empty fixture list."""
    if not isinstance(payload, dict) or not isinstance(payload.get("events"), list):
        raise ValueError("scoreboard response missing events array")
    leagues = payload.get("leagues")
    if not isinstance(leagues,list) or not leagues:
        raise ValueError("scoreboard competition identity unavailable")
    slugs = {str(x.get("slug") or "").lower() for x in leagues if isinstance(x,dict)}
    if slugs != {slug}:
        raise ValueError("scoreboard competition identity mismatch: "+str(sorted(slugs)))
    return payload["events"]


def acquire(c, dates, fetch):
    try:
        data = fetch(scoreboard_url(c.slug, dates))
        events = inspect_payload(data, c.slug)
        return {"events": events, "observed_at_utc": datetime.now(timezone.utc).isoformat(),
                "error":None, "possibly_truncated":len(events)>=LIMIT}
    except Exception as exc:
        return {"events":[], "observed_at_utc":datetime.now(timezone.utc).isoformat(),
                "error":str(exc)[:200], "possibly_truncated":False}


def collect_day(day, fetch, parser, cache=None):
    """Each unique league/day is fetched once per combined daily run."""
    cache = {} if cache is None else cache
    dates = [(datetime.fromisoformat(day)+timedelta(days=d)).strftime("%Y%m%d") for d in (-1,0,1)]
    keys = [(c.slug,d) for c in COMPETITIONS for d in dates]
    missing = [key for key in keys if key not in cache]
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        values = pool.map(lambda key:acquire(BY_SLUG[key[0]],key[1],fetch), missing)
        cache.update(zip(missing, values))
    games, issues, summaries = {}, [], []
    quarantined = set()
    def error(c,date,message):
        issues.append({"sport":"soccer","feed":c.league,"competition_id":c.slug,"date":date,"error":message})
    for c in COMPETITIONS:
        ids = set()
        for d in dates:
            packet = cache[(c.slug,d)]
            if packet["error"] is not None:
                error(c,d,packet["error"]);continue
            if packet["possibly_truncated"]:
                error(c,d,"possible scoreboard truncation at request limit")
            for event in packet["events"]:
                try:
                    if not isinstance(event,dict) or not event.get("id"):
                        raise ValueError("missing source event identity")
                    row = parser(event,"soccer",c.country,c.league)
                    if row is None or not row.get("id") or row["id"] == "None" or "Unknown" in (row["home"],row["away"]):
                        raise ValueError("malformed scoreboard event")
                    start = datetime.fromisoformat(row["start_utc"].replace("Z","+00:00"))
                    if start.tzinfo is None:
                        raise ValueError("missing source timezone")
                    if start.astimezone(TZ).date().isoformat()!=day:
                        continue
                    row.update(competition_id=c.slug, predictor_status=c.predictor_status,
                               observed_at_utc=packet["observed_at_utc"])
                    gid=row["id"]
                    if gid in quarantined:
                        error(c,d,"quarantined provider event identity: "+gid);continue
                    previous=games.get(gid)
                    if previous:
                        fields=("competition_id","home","away","start_utc")
                        if any(previous[k]!=row[k] for k in fields):
                            quarantined.add(gid);games.pop(gid)
                            error(BY_SLUG[previous["competition_id"]],d,"conflicting provider event identity: "+gid)
                            error(c,d,"conflicting provider event identity: "+gid)
                            continue
                        if previous["completed"] and row["completed"] and any(previous[k]!=row[k] for k in ("home_score","away_score")):
                            quarantined.add(gid);games.pop(gid)
                            error(c,d,"conflicting completed score: "+gid);continue
                        if previous["completed"] and not row["completed"]:
                            continue
                    games[gid]=row;ids.add(gid)
                except (ValueError,KeyError,TypeError,AttributeError) as exc:
                    error(c,d,str(exc)[:200])
        summaries.append({"competition":c.league,"country":c.country,"competition_id":c.slug,
                          "predictor_status":c.predictor_status,"games":len(ids),"complete":True})
    for row in summaries:
        slug=row["competition_id"]
        row["games"]=sum(g["competition_id"]==slug for g in games.values())
        row["complete"]=not any(i["competition_id"]==slug for i in issues)
        row["source_status"]="verified_response" if row["complete"] else "partial_or_unavailable"
    return list(games.values()),summaries,issues
