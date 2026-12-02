"""NHL hoy exploratory sports-only baseline from prior-day official NHL standings.

Not a calibrated CRS/goalie/3GLP model. Never use same-day standings which can
contain results unavailable at freeze time. Missing data produces no probabilities.
"""
import sys
import argparse,json,math,hashlib,os
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from multisport.daily_forecasts import publish
import requests
from team_units import game_units
from official_team_stats import collect
from goalie_daily import matchup as goalie_matchup
from line_pair_pregame import attach_game_history, markdown_for_slate
from rotowire_forecast_bridge import by_event, capture_for_score, summary as rotowire_summary
from market_odds_capture import capture as capture_market_odds
API="https://api-web.nhle.com/v1"

def moment(value):
    d=datetime.fromisoformat(str(value).replace("Z","+00:00"))
    if d.tzinfo is None:raise ValueError("Timezone required")
    return d.astimezone(timezone.utc)

def slate(score,standings,as_of,game_date,unit_evidence=None,goalie_evidence=None,line_pair_report=None,rotowire_evidence=None,source_observations=None):
    now=moment(as_of)
    if not isinstance(score.get("games"),list) or not isinstance(standings.get("standings"),list):
        raise ValueError("Official NHL score/standings required")
    day=date.fromisoformat(game_date)
    if day>now.date()+timedelta(days=2) or day<now.date()-timedelta(days=1):
        raise ValueError("Use current or near-future NHL slate only; prior-day snapshot cannot backtest retrospectively")
    base={}
    for r in standings["standings"]:
        abbr=r.get("teamAbbrev",{})
        abbr=abbr.get("default") if isinstance(abbr,dict) else abbr
        if abbr:
            gp=r.get("gamesPlayed");goals=r.get("goalDifferential")
            if type(gp) is int and gp>=0 and type(goals) in (int,float) and math.isfinite(goals):
                base[abbr]={"games":gp,"goal_diff":goals}
    standings_source=API+'/standings/'+(day-timedelta(days=1)).isoformat()
    schedule_source=API+'/score/'+game_date
    observations=source_observations or {}
    schedule_input_snapshot=[]
    for scheduled in score["games"]:
        if scheduled.get("gameType")!=2:continue
        scheduled_home=scheduled.get("homeTeam",{}).get("abbrev")
        scheduled_away=scheduled.get("awayTeam",{}).get("abbrev")
        scheduled_start=moment(scheduled["startTimeUTC"]).isoformat()
        schedule_input_snapshot.append({"event_id":str(scheduled.get("id","")),
            "game_type":scheduled.get("gameType"),"game_state":scheduled.get("gameState"),
            "home_team":scheduled_home,"away_team":scheduled_away,"start_utc":scheduled_start})
    official_stats=collect(standings,standings_source,as_of)
    events=[];seen=set();skipped=[]
    for g in score["games"]:
        if g.get("gameType")!=2:continue
        eid=str(g.get("id",""))
        home=g.get("homeTeam",{}).get("abbrev");away=g.get("awayTeam",{}).get("abbrev")
        tip=moment(g["startTimeUTC"])
        if not eid or eid in seen:raise ValueError("Duplicate/missing NHL event ID")
        seen.add(eid)
        if g.get("gameState") not in ("FUT","PRE") or tip<=now:
            skipped.append(eid);continue
        if home not in base or away not in base:
            p=None;reason="missing_historical_team_standings"
        else:
            # Purely exploratory, deliberately shrunk goal differential per game.
            # Not a fitted or backtested win model.
            def quality(t):
                row=base[t];return row["goal_diff"]/(row["games"]+10)
            diff=max(-3,min(3,quality(home)-quality(away)))
            p=round(1/(1+math.exp(-(0.16+0.35*diff))),6)
            reason="exploratory_statistical_only"
        evidence=(unit_evidence or {}).get("games",{}).get(eid,{})
        units=None
        if evidence.get("home") is not None and evidence.get("away") is not None:
            units=game_units(evidence["home"],evidence["away"],as_of,g["startTimeUTC"],home,away)
        goalie=goalie_matchup((goalie_evidence or {}).get("games",{}).get(eid),home,away,as_of,g["startTimeUTC"])
        line_pair_history=attach_game_history(line_pair_report,day,home,away,now,p)
        rotowire=(rotowire_evidence or {}).get(eid)
        baseline_p=p
        adjustment=line_pair_history.get("probability_adjustment",{})
        if adjustment.get("applied"):
            p=adjustment["candidate_p_home"]
        model_version=("nhl-prior-day-standings+line-pair-experimental-v1"
                       if adjustment.get("applied") else "nhl-prior-day-standings")
        assumptions=[
            "Baseline NHL estimate uses prior-day standings only; it is exploratory and not calibrated.",
            "RotoWire names/statuses are source observations; they do not independently confirm a lineup or goalie.",
            "RotoWire player observations do not change the win probability in this revision.",
        ]
        if rotowire:
            assumptions.append(rotowire_summary(rotowire))
        if adjustment.get("applied"):
            assumptions.append(
                f"Experimental only: displayed probability blends 75% standings baseline ({baseline_p:.1%}) "
                f"and 25% historical 5v5 trio/pair Poisson ({adjustment['line_pair_only_p_home']:.1%}); "
                f"change {adjustment['delta_percentage_points']:+.2f} percentage points."
            )
        events.append({"event_id":eid,"home_team":home,"away_team":away,
            "model_version":model_version,"assumptions":assumptions,
            "baseline_statistical_p_home":baseline_p,
            "line_pair_probability_effect":adjustment,
            "rotowire_pregame_evidence":rotowire,
            "goalie_daily_evidence":goalie,
            "line_pair_history_evidence":line_pair_history,
            "unit_strength_evidence":units,
            "official_team_stats":{"home":official_stats.get(home),"away":official_stats.get(away)},
            "start_utc":tip.isoformat(),"statistical_p_home":p,
            "statistical_p_away":round(1-p,6) if p is not None else None,
            "official_baseline":None,"challenger":None,"final_probability":None,
            "regulation_win_home":None,"regulation_draw":None,"regulation_win_away":None,
            "three_goal_lead_home":None,"three_goal_lead_away":None,
            "first_to_plus_three_home":None,"first_to_plus_three_away":None,
            "goalie_confirmed":False,"special_teams_verified":False,
            "roster_verified":False,"rivalry_verified":False,
            "eligible_for_bet":False,"status":reason})
    lineage=lambda value:hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
    model_code_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    return {"schema_version":1,"sport":"nhl","as_of_utc":now.isoformat(),
        "model_provenance":{"model_code_sha256":model_code_sha256,"data_role":"prior_day_standings_heuristic_inputs",
            "predictor_input_sha256":lineage(base),
            "predictor_input_as_of_utc":now.isoformat(),
            "schedule_input_sha256":lineage(schedule_input_snapshot),
            "point_in_time_source_snapshots":{
                "standings":{"source_id":standings_source,
                    "observed_at_utc":observations.get(standings_source),
                    "content_sha256":lineage(base),"data":base},
                "schedule":{"source_id":schedule_source,
                    "observed_at_utc":observations.get(schedule_source),
                    "content_sha256":lineage(schedule_input_snapshot),"data":schedule_input_snapshot}},
            "model_code_revision":os.environ.get("GITHUB_SHA") or None,
            "model_family":"nhl-prior-day-standings-with-optional-experimental-5v5-blend"},
        "date":game_date,"source_score":API+"/score/"+game_date,
        "source_standings":API+"/standings/"+(day-timedelta(days=1)).isoformat(),
        "standings_effective_prior_day":True,"odds_used_in_sport_model":False,
        "events":events,"started_or_finished":skipped,
        "fixture_coverage_vs_source":True,"fixture_coverage_vs_league_verified":False,
        "note":"NHL prior-day baseline is uncalibrated. Historical 5v5 lines/pairs may apply an explicitly experimental blend when both teams meet evidence thresholds; no current lineup matchup is joined."}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--date",required=True);p.add_argument("--output",required=True)
    p.add_argument("--units",help="Optional verified, time-stamped team unit evidence JSON")
    p.add_argument("--goalies",help="Optional timestamped, independently sourced goalie evidence JSON")
    p.add_argument("--line-pair-history",help="Optional NHL shift backfill report for descriptive prior 5v5 context")
    p.add_argument('--forecast-archive',help='Persistent per-event forecast revision directory')
    p.add_argument("--capture-market-odds",action="store_true",help="Opt in to a The Odds API live h2h capture (uses quota credits)")
    a=p.parse_args();day=date.fromisoformat(a.date)
    result=[];source_observations={}
    for suffix in ("/score/"+a.date,"/standings/"+(day-timedelta(days=1)).isoformat()):
        url=API+suffix
        response=requests.get(url,timeout=35);response.raise_for_status()
        result.append(response.json())
        source_observations[url]=datetime.now(timezone.utc).isoformat()
    unit_data=json.loads(Path(a.units).read_text()) if a.units else None
    goalie_data=json.loads(Path(a.goalies).read_text()) if a.goalies else None
    line_pair_data=json.loads(Path(a.line_pair_history).read_text()) if a.line_pair_history else None
    rotowire_data=capture_for_score(result[0])
    fixtures=[{"event_id":str(g.get("id") or ""),
               "home":g.get("homeTeam",{}).get("abbrev"),
               "away":g.get("awayTeam",{}).get("abbrev"),
               "start_utc":g.get("startTimeUTC")}
              for g in result[0].get("games",[]) if g.get("gameType")==2]
    odds_capture=capture_market_odds(
        fixtures,api_key=os.environ.get("ODDS_API_KEY") if a.capture_market_odds else None)
    cutoffs=[datetime.now(timezone.utc),*(moment(value) for value in source_observations.values())]
    if rotowire_data.get("reconciled_at_utc"):
        cutoffs.append(moment(rotowire_data["reconciled_at_utc"]))
    if odds_capture.get("captured_at_utc"):
        cutoffs.append(moment(odds_capture["captured_at_utc"]))
    as_of=max(cutoffs).isoformat()
    report=slate(result[0],result[1],as_of,a.date,unit_data,goalie_data,line_pair_data,
                 by_event(rotowire_data),source_observations)
    for event in report["events"]:
        event["market_odds_evidence"]=odds_capture.get("games",{}).get(
            str(event["event_id"]),{"event_id":str(event["event_id"]),"status":"not_captured",
             "provider":"the-odds-api","probabilities_modified":False})
    report["market_odds_capture"]={key:value for key,value in odds_capture.items() if key!="games"}
    dest=Path(a.output);dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(json.dumps(report,indent=2))
    line_pair_summary=markdown_for_slate(report)
    line_pair_summary_path=dest.with_name("line_pair_history.md")
    line_pair_summary_path.write_text(line_pair_summary,encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as summary:
            summary.write(line_pair_summary)
    publication=publish('nhl',report,a.forecast_archive or dest.parent/'forecast_archive',revision='nhl-prior-day-standings',live_only=True)
    dest.with_name(dest.stem+'.forecasts.json').write_text(json.dumps(publication,indent=2))
    market_game_count=sum(e.get("status")=="two_way_no_vig_available" for e in odds_capture.get("games",{}).values())
    market_summary={"provider":"the-odds-api","status":odds_capture.get("status"),
        "two_way_games":market_game_count,"quota":odds_capture.get("quota",{})}
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as summary:
            summary.write("\\n## NHL moneyline de mercado\\n")
            summary.write(f"Captura: {market_summary['status']} · cuotas bilaterales: {market_game_count}/{len(report['events'])}.\\n")
            summary.write("| Partido | Probabilidad sin margen (local/visita) | Casas | Estado |\\n|---|---:|---:|---|\\n")
            for event in report["events"]:
                odds=event.get("market_odds_evidence") or {}
                matchup=f"{event['away_team']} @ {event['home_team']}"
                if odds.get("status")=="two_way_no_vig_available":
                    probs=f"{odds['home_probability_no_vig']:.1%} / {odds['away_probability_no_vig']:.1%}"
                    books=odds.get("bookmaker_count",0)
                else:
                    probs="—";books=0
                summary.write(f"| {matchup} | {probs} | {books} | {odds.get('status','not_captured')} |\\n")
            if market_summary["quota"]:
                summary.write(f"\\nCuota API: {json.dumps(market_summary['quota'],sort_keys=True)}.\\n")
    print(json.dumps({"pregame":len(report["events"]),
        "estimates":sum(g["statistical_p_home"] is not None for g in report["events"]),
        "market_odds":market_summary}))
if __name__=="__main__":main()
