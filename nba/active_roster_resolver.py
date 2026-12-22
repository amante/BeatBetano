"""Resolve NBA current-roster evidence and per-player availability without inventing active status.

Inputs are normalized, timestamped observations from external provider adapters.
Current roster membership does not establish availability. Projected starters
do not establish a complete active roster. Conflicting statuses stay unresolved.
"""
import argparse,json
from datetime import datetime,timezone
from pathlib import Path

OUT={"out","inactive","suspended"}
IN={"available","active"}
UNKNOWN={"questionable","doubtful","probable","unknown"}
def utc(value):
 try:
  d=datetime.fromisoformat(str(value).replace("Z","+00:00"))
  return d.astimezone(timezone.utc) if d.tzinfo else None
 except (TypeError,ValueError):return None

def resolve(snapshot,roster_feed,status_feed,lineups):
 """Resolve evidence strictly as of the original forecast issue."""
 return _resolve(snapshot,roster_feed,status_feed,lineups)

def resolve_observation(snapshot,roster_feed,status_feed,lineups,captured_at_utc):
 """Replay a later descriptive capture without revising the original forecast.

 The explicit observation cutoff is for the create-only capture sidecar only;
 prediction builders must call resolve() on their own issued snapshot. Both
 paths still reject observations at or after each fixture's tipoff.
 """
 capture_time=utc(captured_at_utc)
 issue=utc(snapshot.get("created_at_utc"))
 if not issue or not capture_time or capture_time<issue:
  raise ValueError("Sidecar capture must have an explicit time at or after forecast issue")
 return _resolve(snapshot,roster_feed,status_feed,lineups,observation_cutoff=capture_time)

def _resolve(snapshot,roster_feed,status_feed,lineups,observation_cutoff=None):
 digest=snapshot.get("content_sha256")
 if any(x.get("snapshot_sha256")!=digest for x in (roster_feed,status_feed,lineups)):
  raise ValueError("Source snapshot mismatch")
 output={}
 for game in snapshot["predictions"]:
  gid=str(game["game_id"]);tip=utc(game["tipoff_utc"]);issue=observation_cutoff or utc(snapshot.get("created_at_utc")) or tip
  teams={}
  for team in (game["home_team"],game["away_team"]):
   evidence=roster_feed.get("games",{}).get(gid,{}).get("teams",{}).get(team,{})
   observed=utc(evidence.get("observed_at_utc"))
   members=evidence.get("players",[])
   good=bool(observed and tip and observed<tip and observed<=issue and evidence.get("source_url") and evidence.get("roster_complete") is True and isinstance(members,list) and len(members)>=5)
   selected=lineups.get("games",{}).get(gid,{}).get("teams",{}).get(team,{})
   lineup_time=utc(selected.get("observed_at_utc"))
   starter_names=selected.get("starters",[]) if selected.get("lineup_status") in ("confirmed","projected") and lineup_time and lineup_time<tip and lineup_time<=issue else []
   status_rows=status_feed.get("games",{}).get(gid,{}).get("teams",{}).get(team,[])
   statuses={}
   for row in status_rows if isinstance(status_rows,list) else []:
    pid=str(row.get("player_id") or "");time=utc(row.get("observed_at_utc"))
    if pid and time and time<tip and time<=issue and row.get("source_url") and row.get("status") in OUT|IN|UNKNOWN:
     statuses.setdefault(pid,[]).append(row)
   players=[];unresolved=[];seen=set()
   for member in members if good else []:
    pid=str(member.get("player_id") or "");name=member.get("player")
    if not pid or pid in seen or not name:good=False;break
    seen.add(pid)
    claims=statuses.get(pid,[])
    normalized={"out" if r["status"] in OUT else "available" if r["status"] in IN else "questionable" for r in claims}
    status=next(iter(normalized)) if len(normalized)==1 else "unknown"
    if status=="unknown" or status=="questionable":unresolved.append(pid)
    status_sources=[]
    for r in claims:
     source={"url":r["source_url"],"status":r["status"],
             "observed_at_utc":r["observed_at_utc"]}
     for key in ("reported_status","raw_status"):
      if r.get(key) is not None:source[key]=r[key]
     # Keep the archived availability schema stable for existing feeds.
     # Rich provenance is required only for official NBA PDF claims and is
     # consumed by the research impact sidecar.
     if r.get("confidence")=="official_nba_injury_report_unique_roster_match":
      for key in ("reported_at_utc","confidence","identity_match","official_row"):
       if r.get(key) is not None:source[key]=r[key]
     status_sources.append(source)
    player_record={"player_id":pid,"player":name,"status":status,
      "starter_projected":name in starter_names,
      "status_sources":status_sources,
      "max_minutes":member.get("max_minutes",48)}
    reported_states={r.get("reported_status") for r in claims if r.get("reported_status")}
    if len(reported_states)==1:player_record["reported_status"]=next(iter(reported_states))
    players.append(player_record)
   ready=good and not unresolved and all(p["status"] in ("available","out") for p in players)
   teams[team]={"roster_complete":bool(good),"roster_source":evidence.get("source_url") if good else None,
    "observed_at_utc":evidence.get("observed_at_utc") if good else None,
    "players":players if good else [],"unresolved_player_ids":unresolved if good else [],
    "lineup_status":selected.get("lineup_status","unavailable"),"allocation_ready":bool(ready),
    "availability_source_verified":bool(ready),
    "status":"resolved" if ready else "unresolved_statuses" if good else "roster_unverified"}
  output[gid]={"teams":teams}
 result={"snapshot_sha256":digest,"games":output,
  "no_odds_input":True,"probabilities_adjusted":False,
  "note":"Requires explicit full roster feed and individually sourced statuses. Absence of injury mention is NOT active confirmation."}
 if any(key in status_feed for key in ("official_report_retrieved","official_report_as_of_utc",
                                        "official_structured_candidate_rows","official_rows_by_fixture")):
  result["official_report_evidence"]={
   "retrieved":status_feed.get("official_report_retrieved") is True,
   "as_of_utc":status_feed.get("official_report_as_of_utc"),
   "candidate_rows":status_feed.get("official_structured_candidate_rows",0),
   "rows_for_fixtures":status_feed.get("official_rows_for_fixtures",0),
   "matched_claims":status_feed.get("official_matched_claims",0),
   "unmatched_claims":status_feed.get("official_unmatched_claims",[]),
   "rows_by_fixture":status_feed.get("official_rows_by_fixture",[])}
 return result

def markdown(result):
 lines=["## NBA — Plantilla actual y disponibilidad por partido","",
 "| Partido | Equipo | Plantilla | Jugadores | Sin resolver | Apto para minutos |",
 "|---|---|---|---:|---:|---|"]
 for gid,game in result["games"].items():
  for team,data in game["teams"].items():
   lines.append(f'| {gid} | {team} | {data["status"]} | {len(data["players"])} | {len(data["unresolved_player_ids"])} | {"Sí" if data["allocation_ready"] else "No"} |')
 lines+=["","Sin lista completa y estados atribuidos no se generan minutos definitivos."]
 return "\n".join(lines)+"\n"

def main():
 ap=argparse.ArgumentParser()
 for field in ("snapshot","roster","statuses","lineups","output","summary"):ap.add_argument("--"+field,required=True)
 a=ap.parse_args();snap=json.loads(Path(a.snapshot).read_text())
 read=lambda path:json.loads(Path(path).read_text()) if Path(path).exists() else {"snapshot_sha256":snap["content_sha256"],"games":{}}
 result=resolve(snap,read(a.roster),read(a.statuses),read(a.lineups))
 for path,value in ((a.output,json.dumps(result,indent=2)),(a.summary,markdown(result))):
  target=Path(path);target.parent.mkdir(parents=True,exist_ok=True);target.write_text(value)
 print(json.dumps({"games":len(result["games"]),"ready_teams":sum(t["allocation_ready"] for g in result["games"].values() for t in g["teams"].values())}))
if __name__=="__main__":main()

