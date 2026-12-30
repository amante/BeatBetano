"""NFL hoy: live scoreboard classification and odds-free historical Elo baseline.

Source: ESPN public scoreboard + completed nflverse games ledger.
No roster, injury, weather or prop probabilities are invented.
"""
import sys
import argparse,json,math,hashlib,os
from datetime import datetime,timezone,timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from multisport.daily_forecasts import publish
import requests

URL="https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
MODEL_VERSION="nfl-historical-elo-integrity-v2"
LEAGUE_TZ=ZoneInfo("America/New_York")
# Canonical franchise ratings; original provider abbreviations remain in fixtures.
ALIASES={"LA":"LAR","STL":"LAR","SD":"LAC","OAK":"LV","WSH":"WAS",
         "JAC":"JAX","HST":"HOU","BLT":"BAL","CLV":"CLE"}
TEAMS=set("ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAX KC LAC LAR LV MIA MIN NE NO NYG NYJ PHI PIT SEA SF TB TEN WAS".split())

def franchise(value):
    key=str(value or "").strip().upper()
    key=ALIASES.get(key,key)
    return key if key in TEAMS else None

def historical_home_advantage(row):
    return 0 if str(row.get("location","")).strip().lower()=="neutral" else 55

def availability_proxy(day):
    # Conservative date-only proxy, NOT a verified result timestamp.
    return (day+timedelta(days=1,hours=6)).astimezone(timezone.utc)


def utc(value):
    d=datetime.fromisoformat(str(value).replace("Z","+00:00"))
    if d.tzinfo is None:raise ValueError("Timestamp requires timezone")
    return d.astimezone(timezone.utc)

def fixtures(payload,as_of):
    if not isinstance(payload.get("events"),list):raise ValueError("No ESPN events array")
    now=utc(as_of);rows=[];seen=set();counts={"scheduled":0,"started":0,"completed":0}
    for e in payload["events"]:
        c=e.get("competitions",[])
        if len(c)!=1:continue
        teams={x.get("homeAway"):x for x in c[0].get("competitors",[])}
        if set(teams)!={"home","away"}:continue
        status=c[0].get("status",e.get("status",{})).get("type",{})
        if e.get("season",{}).get("type") not in (2,"2",3,"3"):continue
        eid=str(e.get("id") or "")
        tip=utc(e.get("date"))
        home_team=teams["home"].get("team",{})
        away_team=teams["away"].get("team",{})
        home=home_team.get("abbreviation")
        away=away_team.get("abbreviation")
        venue=c[0].get("venue") or {}
        address=venue.get("address") or {}
        if not eid or eid in seen or not franchise(home) or not franchise(away) or franchise(home)==franchise(away):raise ValueError("Bad or duplicate NFL fixture")
        seen.add(eid)
        if status.get("completed") is True:counts["completed"]+=1
        elif tip<=now or status.get("state")!="pre":counts["started"]+=1
        else:
            counts["scheduled"]+=1
            rows.append({"event_id":eid,"start_utc":tip.isoformat(),"participants":[home,away],
                         "home_team":home,"away_team":away,
                         "home_name":home_team.get("displayName") or home,
                         "away_name":away_team.get("displayName") or away,
                         "venue":venue.get("fullName"),"city":address.get("city"),
                         "season_type":int(e["season"]["type"]),
                         "neutral_site":c[0].get("neutralSite") is True,
                         "neutral_site_known":isinstance(c[0].get("neutralSite"),bool)})
    return sorted(rows,key=lambda x:(x["start_utc"],x["event_id"])),counts

def _prepared_history(games,cutoff):
    prepared={}
    ids={}
    for r in games:
        try:
            day=datetime.strptime(str(r["gameday"]),"%Y-%m-%d").replace(tzinfo=LEAGUE_TZ)
            year=int(r["season"])
            hs=float(r["home_score"]);aw=float(r["away_score"])
            h=franchise(r["home_team"]);a=franchise(r["away_team"])
        except (KeyError,ValueError,TypeError):continue
        # Exclude the entire game day and following overnight window.
        if availability_proxy(day)>=cutoff or not h or not a or h==a:continue
        if any(not math.isfinite(v) or v<0 or not v.is_integer() for v in (hs,aw)):continue
        if r.get("game_type") not in (None,"REG","WC","DIV","CON","SB"):continue
        key=(day,year,h,a)
        row=(*key,hs,aw,historical_home_advantage(r))
        game_id=str(r.get("game_id") or "").strip()
        if game_id:
            if game_id in ids and ids[game_id]!=row:
                raise ValueError("Conflicting NFL historical game_id: "+game_id)
            ids[game_id]=row
        if key in prepared and prepared[key]!=row:
            raise ValueError("Conflicting NFL historical fixture")
        prepared[key]=row
    return sorted(prepared.values())


def elo(games,cutoff):
    ratings={};season=None
    prepared=_prepared_history(games,cutoff)
    for (day,yr),batch in __import__("itertools").groupby(prepared,key=lambda r:(r[0],r[1])):
        rows=list(batch)
        if season is not None and yr!=season:
            ratings={t:1500+.75*(v-1500) for t,v in ratings.items()}
        season=yr
        updates=[]
        for _,_,h,a,hs,aw,hfa in rows:
            p=1/(1+10**(-(ratings.get(h,1500)-ratings.get(a,1500)+hfa)/400))
            result=1.0 if hs>aw else 0.0 if hs<aw else 0.5
            updates.append((h,a,20*(result-p)))
        for h,a,delta in updates:
            ratings[h]=ratings.get(h,1500)+delta
            ratings[a]=ratings.get(a,1500)-delta
    return ratings,len(prepared)


def report(payload,ledger,as_of):
    now=utc(as_of);games,status=fixtures(payload,as_of)
    ratings,n=elo(ledger,now)
    training_rows=_prepared_history(ledger,now)
    training_payload=[{"gameday":row[0].date().isoformat(),"season":row[1],"home_team":row[2],
                       "away_team":row[3],"home_score":row[4],"away_score":row[5],"home_advantage":row[6]}
                      for row in training_rows]
    training_cutoff=availability_proxy(training_rows[-1][0]).isoformat() if training_rows else None
    for g in games:
        home,away=g["participants"]
        hfa=0 if g["neutral_site"] else 55
        p=1/(1+10**(-(ratings.get(franchise(home),1500)-ratings.get(franchise(away),1500)+hfa)/400))
        g.update({"official_baseline":None,"historical_elo_candidate":round(p,6),
            "model_version":MODEL_VERSION,"elo_home_advantage":hfa,
            "elo_probability_definition":"binary Elo score proxy; no explicit tie probability",
            "challenger":None,"final_probability":None,"away_probability":None,
            "all_inputs_verified":False,"independent_validation_passed":False,
            "starting_lineups_verified":False,"injury_report_verified":False,
            "weather_verified":False,"props":None,
            "missing_evidence":["confirmed_inactives","starters","weather","matchups","independent_calibration"]})
    model_code_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    return {"schema_version":1,"command":"NFL hoy","sport":"nfl","as_of_utc":now.isoformat(),
      "odds_used_in_sport_model":False,"events":games,"event_status_counts":status,
      "historical_games_used":n,"complete_vs_league":False,"model_version":MODEL_VERSION,
      "historical_integrity":{"availability_policy":"following_day_06_ET_strict_proxy",
        "actual_result_availability_verified":False,"historical_rows_received":len(ledger),
        "historical_rows_excluded_or_deduplicated":len(ledger)-n,"historical_ties_used":sum(r[4]==r[5] for r in training_rows),
        "historical_neutral_games_used":sum(r[6]==0 for r in training_rows)},
      "model_provenance":{"model_code_sha256":model_code_sha256,"data_role":"historical_elo_training_history",
        "training_data_sha256":hashlib.sha256(json.dumps(training_payload,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest(),
        "training_cutoff_utc":training_cutoff,"model_code_revision":os.environ.get("GITHUB_SHA") or None,
        "model_family":"nfl-historical-elo","integrity_revision":MODEL_VERSION},
      "note":"Historical Elo exploratory candidate only; date-based availability proxy, no explicit tie probability, no official calibrated model or injury-adjusted/prop picks."}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--history",required=True)
    p.add_argument("--date",required=True,help="ESPN US league calendar YYYY-MM-DD")
    p.add_argument("--output",required=True)
    p.add_argument('--forecast-archive',help='Persistent per-event forecast revision directory')
    x=p.parse_args()
    day=datetime.fromisoformat(x.date).strftime("%Y%m%d")
    response=requests.get(URL,params={"dates":day,"limit":100},timeout=40)
    response.raise_for_status()
    import csv
    with Path(x.history).open(newline="") as f:ledger=list(csv.DictReader(f))
    payload=response.json()
    now=datetime.now(timezone.utc).isoformat()
    data=report(payload,ledger,now)
    output=Path(x.output);output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(data,indent=2))
    publication=publish('nfl',data,x.forecast_archive or output.parent/'forecast_archive',revision=MODEL_VERSION,live_only=True)
    output.with_name(output.stem+'.forecasts.json').write_text(json.dumps(publication,indent=2))
    print(json.dumps({"pregame":len(data["events"]),"statuses":data["event_status_counts"],
                      "historical_games_used":data["historical_games_used"]}))
if __name__=="__main__":main()
