"""Collect the daily five-sport scoreboard with explicitly sourced ESPN data.

Snapshots contain fixtures/results only. They are NOT model predictions.
"""
import argparse,json,urllib.request,sys
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tennis.scoreboard import parse_scoreboard, merge_observation, moment
from soccer.competitions import feeds as soccer_feeds
from soccer.scoreboard_pool import collect_day as collect_soccer_day

TZ=ZoneInfo("America/Santiago")
NBA_SCHEDULE_TZ=ZoneInfo("America/New_York")
FEEDS={
 "nba":[("NBA","basketball/nba")],
 "nfl":[("NFL","football/nfl")],
 "nhl":[("NHL","hockey/nhl")],
 "tennis":[("ATP","tennis/atp"),("WTA","tennis/wta")],
 "soccer":soccer_feeds()}
BASE="https://site.api.espn.com/apis/site/v2/sports/"

def get_json(url):
 req=urllib.request.Request(url,headers={"User-Agent":"BeatBetano Research Dashboard/1.0","Accept":"application/json"})
 with urllib.request.urlopen(req,timeout=25) as response:
  return json.load(response)

def parse_event(event,sport,country=None,league=None):
 competitions=event.get("competitions") or []
 if not competitions:return None
 comp=competitions[0]
 competitors=comp.get("competitors") or []
 home=next((x for x in competitors if x.get("homeAway")=="home"),None)
 away=next((x for x in competitors if x.get("homeAway")=="away"),None)
 if sport=="tennis" and (not home or not away) and len(competitors)>=2:
  home,away=competitors[0],competitors[1]
 if not home or not away:return None
 dt=event.get("date")
 if not dt:return None
 state=(comp.get("status") or event.get("status") or {}).get("type",{})
 status=state.get("name","unknown")
 def team(x):return (x.get("team") or {}).get("displayName") or (x.get("athlete") or {}).get("displayName") or x.get("displayName") or "Unknown"
 def score(x):
  v=x.get("score")
  if isinstance(v,dict):v=v.get("displayValue") or v.get("value")
  return str(v) if v is not None else None
 def player_id(x):
  athlete=x.get("athlete")
  value=athlete.get("id") if isinstance(athlete,dict) else None
  return str(value) if value is not None else None
 result={"id":str(event.get("id")),"sport":sport,"country":country,"league":league,
   "competition":league or sport.upper(),"home":team(home),"away":team(away),
   "start_utc":dt,"status":status,"completed":bool(state.get("completed")),
   "home_score":score(home),"away_score":score(away),
   "source":"ESPN public scoreboard","source_event_id":str(event.get("id"))}
 if sport=="tennis":
  winner=next((x for x in competitors if x.get("winner") is True),None)
  result.update({"home_player_id":player_id(home),"away_player_id":player_id(away),
                 "winner_player_id":player_id(winner) if winner else None})
 return result

def collect(day,fetch=get_json,*,soccer_cache=None):
 result={"date":day,"timezone":"America/Santiago","as_of_utc":datetime.now(ZoneInfo("UTC")).isoformat(),
   "feeds":{},"games":[],"errors":[],"data_kind":"fixtures_and_results_only"}
 for sport,feeds in FEEDS.items():
  result["feeds"][sport]=[]
  if sport=="soccer":
   rows,summaries,issues=collect_soccer_day(day,fetch,parse_event,soccer_cache)
   result["games"].extend(rows)
   result["feeds"][sport]=summaries
   result["errors"].extend(issues)
   continue
  for feed in feeds:
   if sport=="soccer":country,league,path=feed
   else:league,path=feed;country=None
   # Include adjacent UTC dates so late-night games are not lost for Chile.
   rows=[]
   for delta in (-1,0,1):
    d=(datetime.fromisoformat(day)+timedelta(days=delta)).strftime("%Y%m%d")
    try:
     data=fetch(BASE+path+"/scoreboard?dates="+d+"&limit=300")
     if sport=="tennis":
      candidates, issues=parse_scoreboard(data,league,datetime.now(ZoneInfo("UTC")).isoformat())
      for issue in issues:
       result["errors"].append({"sport":sport,"feed":league,"date":d,"error":issue[:150]})
     else:
      candidates=[parse_event(e,sport,country,league) for e in data.get("events") or []]
     for item in candidates:
      if item:
       start=datetime.fromisoformat(item["start_utc"].replace("Z","+00:00"))
       if sport=="nba":
        # NBA slate dates follow the league's Eastern calendar; show tipoffs in Chile time.
        nba_date=start.astimezone(NBA_SCHEDULE_TZ).date().isoformat()
        if nba_date!=day:continue
        item["nba_schedule_date_et"]=nba_date
        rows.append(item)
       elif start.astimezone(TZ).date().isoformat()==day:
        rows.append(item)
    except Exception as exc:
     result["errors"].append({"sport":sport,"feed":league,"date":d,"error":str(exc)[:150]})
   unique={}
   quarantined=set()
   for x in rows:
    if x["id"] in quarantined:continue
    try:
     unique[x["id"]]=merge_observation(unique.get(x["id"]),x) if sport=="tennis" else x
    except ValueError as exc:
     unique.pop(x["id"],None)
     quarantined.add(x["id"])
     result["errors"].append({"sport":sport,"feed":league,"date":day,"error":str(exc)})

   result["games"].extend(unique.values())
   result["feeds"][sport].append({"competition":league,"country":country,
      "games":len(unique),"complete":not any(e["sport"]==sport and e["feed"]==league for e in result["errors"])})
 result["games"].sort(key=lambda x:(x["start_utc"],x["sport"],x["id"]))
 result["as_of_utc"]=datetime.now(ZoneInfo("UTC")).isoformat()
 return result

def main():
 p=argparse.ArgumentParser()
 p.add_argument("--date",default=datetime.now(TZ).date().isoformat())
 p.add_argument("--out",default="frontend/data/daily.json")
 a=p.parse_args()
 soccer_cache={}
 out=collect(a.date,soccer_cache=soccer_cache)
 prev=(datetime.fromisoformat(a.date)-timedelta(days=1)).date().isoformat()
 older=collect(prev,soccer_cache=soccer_cache)
 out["games"]=sorted(older["games"]+out["games"],key=lambda x:(x["start_utc"],x["sport"],x["id"]))
 out["errors"].extend(older["errors"])
 out["included_dates"]=[prev,a.date]
 out["soccer_feeds_by_date"]={prev:older["feeds"]["soccer"],a.date:out["feeds"]["soccer"]}
 # A single provider ID must not describe different fixtures across the two Chile dates.
 soccer_by_id={}
 conflicts=set()
 for game in out["games"]:
  if game["sport"]!="soccer":continue
  gid=game["id"];prior=soccer_by_id.get(gid)
  if prior is not None:
   conflicts.add(gid)
   for row in (prior,game):
    local=datetime.fromisoformat(row["start_utc"].replace("Z","+00:00")).astimezone(TZ).date().isoformat()
    slug=row["competition_id"]
    out["errors"].append({"sport":"soccer","feed":row["league"],"competition_id":slug,"date":local,"error":"conflicting provider event across calendar dates: "+gid})
    for summary in out["soccer_feeds_by_date"][local]:
     if summary["competition_id"]==slug:
      summary["complete"]=False;summary["source_status"]="partial_or_unavailable"
      summary["games"]=max(0,summary["games"]-1)
  else:soccer_by_id[gid]=game
 out["games"]=[g for g in out["games"] if g["sport"]!="soccer" or g["id"] not in conflicts]
 out["as_of_utc"]=older["as_of_utc"]
 target=Path(a.out);target.parent.mkdir(parents=True,exist_ok=True)
 target.write_text(json.dumps(out,ensure_ascii=False,indent=2))
 print(json.dumps({"games":len(out["games"]),"feed_errors":len(out["errors"]),"sports":list(out["feeds"])}))
if __name__=="__main__":main()
