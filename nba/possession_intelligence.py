"""NBA possession-driven pregame features and conservative lineup verification.

ESPN completed boxscores are postgame historical observations. Never classify
current starters from past starters, projections, or headlines.
"""
import argparse,json,re,math
from collections import Counter
from team_identity import canonical
from prospective import utc
from datetime import datetime,timezone
from pathlib import Path
import requests
from team_efficiency_668 import aggregate, project, boxscore_counts, METHOD, finite, official_pair
from game_duration_671 import resolve as resolve_game_duration
URL="https://site.api.espn.com/apis/site/v2/sports/basketball/nba/summary"
METRICS={"fieldGoalsAttempted":("fieldGoalsAttempted","fga"),
 "freeThrowsAttempted":("freeThrowsAttempted","fta"),
 "offensiveRebounds":("offensiveRebounds","orb"),
 "turnovers":("turnovers","to")}
def estimate_possessions(fga, fta, offensive_rebounds, turnovers):
 return fga+0.44*fta-offensive_rebounds+turnovers

def extract(payload,fixture):
 comps=payload.get("header",{}).get("competitions",[])
 if not comps or str(comps[0].get("id"))!=str(fixture["game_id"]):raise ValueError("Game mismatch")
 if comps[0].get("status",{}).get("type",{}).get("completed") is not True:raise ValueError("Not final")
 groups=payload.get("boxscore",{}).get("teams",[])
 result={}
 for row in groups:
  code=canonical(row.get("team",{}).get("abbreviation"))
  matches=[t for t in (fixture["home_team"],fixture["away_team"]) if canonical(t)==code]
  if len(matches)!=1 or matches[0] in result:raise ValueError("Duplicate or mismatched team")
  team=matches[0]
  if team not in (fixture["home_team"],fixture["away_team"]):raise ValueError("Team mismatch")
  stats={str(x.get("name")):x.get("displayValue",x.get("value")) for x in row.get("statistics",[]) if isinstance(x,dict)}
  def num(*names):
   for name in names:
    if name in stats:
     try:return float(stats[name])
     except (ValueError,TypeError):pass
   return None
  def pair_part(part,*names):
   for name in names:
    val=stats.get(name)
    if isinstance(val,str):
     matched=re.fullmatch(r"\s*([0-9]+)\s*[-/]\s*([0-9]+)\s*",val)
     if matched:return float(matched.group(part))
   return None
  fga=num("fieldGoalsAttempted","fga")
  if fga is None:fga=pair_part(2,"fieldGoalsMade-fieldGoalsAttempted","fieldGoals","fieldGoalsMadeAttempted")
  fta=num("freeThrowsAttempted","fta")
  if fta is None:fta=pair_part(2,"freeThrowsMade-freeThrowsAttempted","freeThrows","freeThrowsMadeAttempted")
  orb=num("offensiveRebounds","offRebounds","offensiveReboundsTotal")
  turnovers=num("totalTurnovers","turnovers","to")
  pts=num("points","PTS")
  if pts is None:
   match=next((x for x in comps[0].get("competitors",[]) if canonical(x.get("team",{}).get("abbreviation"))==code),None)
   if match:pts=float(match["score"])
  missing=[key for key,val in (("FGA",fga),("FTA",fta),("ORB",orb),("TOV",turnovers),("PTS",pts)) if val is None]
  if missing:raise ValueError("Missing boxscore fields "+team+": "+",".join(missing)+"; available="+",".join(sorted(stats)))
  if any(not finite(v) or int(v)!=v for v in (fga,fta,orb,turnovers,pts)):
   raise ValueError("Invalid boxscore counts")
  fgm=num("fieldGoalsMade","fgm")
  if fgm is None:fgm=pair_part(1,"fieldGoalsMade-fieldGoalsAttempted","fieldGoals","fieldGoalsMadeAttempted")
  ftm=num("freeThrowsMade","ftm")
  if ftm is None:ftm=pair_part(1,"freeThrowsMade-freeThrowsAttempted","freeThrows","freeThrowsMadeAttempted")
  three=num("threePointFieldGoalsMade","threePointersMade","threePointMade","3pm")
  if three is None:three=pair_part(1,"threePointFieldGoalsMade-threePointFieldGoalsAttempted","threePointFieldGoals","threePointFieldGoalsMadeAttempted")
  drb=num("defensiveRebounds","defRebounds","defensiveReboundsTotal")
  counts=boxscore_counts(fga,fta,orb,turnovers,fgm,three,ftm,drb)
  poss=estimate_possessions(fga,fta,orb,turnovers)
  if not 50<=poss<=160 or not 0<=pts<=250:continue
  result[team]={"possessions_estimated":poss,"points":pts,"boxscore_counts":counts}
 if set(result)!={fixture["home_team"],fixture["away_team"]}:raise ValueError("Incomplete team stats")
 duration,source=resolve_game_duration(comps[0],payload,{"home":result[fixture["home_team"]]["points"],"away":result[fixture["away_team"]]["points"]})
 for row in result.values():
  row.update(duration_minutes=duration,duration_source=source)
 return result

def select_games(history,limit,per_team=0):
 ordered=sorted(history,key=lambda g:(utc(g["tipoff_utc"]),str(g["game_id"])),reverse=True)
 unique={}
 for g in ordered:
  gid=str(g["game_id"])
  if gid in unique and unique[gid]!=g:raise ValueError("Conflicting historical fixture")
  unique.setdefault(gid,g)
 ordered=list(unique.values())
 chosen={};counts={}
 if per_team:
  # Prefer current season and ensure individual team depth before filling the global sample.
  seasons=[int(g["season"]) for g in ordered if g.get("season") is not None]
  current=max(seasons) if seasons else None
  for g in ordered:
   if current is not None and int(g.get("season",0))!=current:continue
   teams=[canonical(g[k+"_team"]) for k in ("home","away")]
   if any(counts.get(t,0)<per_team for t in teams):
    chosen[str(g["game_id"])]=g
    for t in teams:counts[t]=counts.get(t,0)+1
   if len(chosen)>=200:break
 for g in ordered:
  if len(chosen)>=limit:break
  chosen.setdefault(str(g["game_id"]),g)
 return sorted(chosen.values(),key=lambda g:(utc(g["tipoff_utc"]),str(g["game_id"])))


def capture(history,limit=80,session=None,cache_dir=None,per_team=0):
 from concurrent.futures import ThreadPoolExecutor
 selected=select_games(history,limit,per_team)
 def fetch(game):
  if cache_dir is not None:
   from observation_cache import read, save
   cached=read(cache_dir,game)
   if cached is not None:return cached,None
  try:
   resp=(session or requests).get(URL,params={"event":str(game["game_id"])},timeout=20)
   resp.raise_for_status()
   stats=extract(resp.json(),game)
   observed=datetime.now(timezone.utc).isoformat()
   game_rows=[]
   for team,values in stats.items():
    opponent=game["away_team"] if team==game["home_team"] else game["home_team"]
    game_rows.append({"game_id":str(game["game_id"]),"tipoff_utc":game["tipoff_utc"],"team":team,
     "opponent":opponent,"observed_at_utc":observed,**values})
   if cache_dir is not None:save(cache_dir,game,game_rows)
   return game_rows,None
  except (requests.RequestException,ValueError,TypeError,KeyError) as exc:
   return [],{"game_id":str(game["game_id"]),"error":type(exc).__name__,"detail":str(exc)[:500]}
 with ThreadPoolExecutor(max_workers=1 if session else 8) as pool:
  result=list(pool.map(fetch,selected))
 rows=[r for group,_ in result for r in group]
 errors=[e for _,e in result if e is not None]
 from collections import Counter
 return {"games":rows,"source":URL,"errors":errors,"postgame_history_only":True,
         "selected_games":len(selected),"team_sample_games":dict(Counter(canonical(r["team"]) for r in rows)),
         "capture_schema_version":3,
         "duration_source_game_counts":dict(Counter(next(iter(group)).get("duration_source","legacy_unreported") for group,_ in result if group))}

def lineup_confirmed(entry,tip,team):
 if not isinstance(entry,dict):return []
 observed=entry.get("observed_at_utc")
 try:
  moment=datetime.fromisoformat(observed.replace("Z","+00:00"))
  cutoff=datetime.fromisoformat(tip.replace("Z","+00:00"))
 except (AttributeError,ValueError):return []
 if moment.tzinfo is None or moment>=cutoff:return []
 if entry.get("team")!=team or entry.get("is_confirmed") is not True or not entry.get("source_url"):return []
 players=entry.get("starters",[])
 if not isinstance(players,list) or len(players)!=5 or len(set(players))!=5 or any(not isinstance(p,str) or not p.strip() for p in players):return []
 return players

def build(snapshot,history,observations,lineups=None,official=None):
 if not observations.get("postgame_history_only"):raise ValueError("Expected postgame history data")
 games={}
 for game in history:
  gid=str(game["game_id"])
  if gid in games and games[gid]!=game:raise ValueError("Conflicting historical fixture")
  games[gid]=game
 cutoff=utc(snapshot["created_at_utc"]) if snapshot.get("created_at_utc") else None
 rows={};excluded={};duplicates=0
 for row in observations["games"]:
  gid=str(row["game_id"]);g=games.get(gid)
  if not g:continue
  try:
   observed=utc(row.get("observed_at_utc"))
   started=utc(g["tipoff_utc"])
   if not cutoff or not started<observed<=cutoff:raise ValueError
  except (TypeError,ValueError):
   excluded[gid]="unproven_or_late_observation"
   continue
  sides={canonical(g[k+"_team"]):k for k in ("home","away")}
  team=canonical(row["team"]);opp=canonical(row["opponent"])
  if len(sides)!=2 or {team,opp}!=set(sides) or utc(row["tipoff_utc"])!=started:
   raise ValueError("Boxscore identity mismatch")
  points=row["points"];poss=row["possessions_estimated"]
  if any(type(x) not in (int,float) or not math.isfinite(x) for x in (points,poss)) or not 50<=poss<=160 or not 0<=points<=250:
   raise ValueError("Invalid boxscore metrics")
  if g.get(sides[team]+"_points")!=points:
   excluded[gid]="unfinished_or_score_mismatch"
   continue
  key=(gid,team)
  if key in rows:
   if any(rows[key].get(k)!=row.get(k) for k in ("possessions_estimated","points","duration_minutes","boxscore_counts")):
    raise ValueError("Conflicting team observations")
   duplicates+=1
   continue
  rows[key]={**row,"team":team,"opponent":opp,"game_id":gid}
 by_team={}
 for (gid,team),row in rows.items():
  if gid in excluded:continue
  opponent=rows.get((gid,row["opponent"]))
  if not opponent or opponent["points"]==row["points"]:
   excluded[gid]="incomplete_or_tied_game"
   continue
  by_team.setdefault(team,[]).append(row)
 output={}
 for future in snapshot["predictions"]:
  tip=future["tipoff_utc"];teams=(future["home_team"],future["away_team"])
  if str(future["game_id"]) in output or str(future["game_id"]) in games:
   raise ValueError("Duplicate or historical target")
  if cutoff and cutoff>=utc(tip):raise ValueError("Snapshot is not pregame")
  stats={}
  for team in teams:
   from travel_context import fixture_season
   season=fixture_season(utc(tip))
   previous=sorted((r for r in by_team.get(canonical(team),[]) if utc(r["tipoff_utc"])<utc(tip)
                    and (games[r["game_id"]].get("season") is None or str(games[r["game_id"]]["season"])==str(season))),
                   key=lambda r:(utc(r["tipoff_utc"]),r["game_id"]))[-10:]
   pairs=[(r,rows[(r["game_id"],r["opponent"])]) for r in previous]
   metrics=aggregate(pairs)
   metrics.update(history_game_ids=[r["game_id"] for r in previous],
                  duration_sources=dict(Counter(r.get("duration_source","legacy_unreported") for r in previous)),
                  source_url=observations.get("source") if previous else None,
                  observed_at_utc=max((r["observed_at_utc"] for r in previous),key=utc,default=None))
   confirmed=lineup_confirmed((lineups or {}).get(str(future["game_id"]),{}).get(team),tip,team)
   if confirmed and (not cutoff or utc(lineups[str(future["game_id"])][team]["observed_at_utc"])>cutoff):confirmed=[]
   stats[team]={**metrics,"confirmed_starters":confirmed,"starting_five_status":"confirmed" if len(confirmed)==5 else "unavailable"}
  pace, estimates=project(stats[teams[0]],stats[teams[1]])
  projected=dict(zip(teams,estimates))
  estimated=round(pace,3) if pace is not None else None
  official_context=official_pair(official,teams[0],teams[1],cutoff,tip)
  basis="espn_recent_paired_boxscores" if all(v["projected_points"] is not None for v in projected.values()) else "unavailable"
  matchup_inputs={t:{k:stats[t][k] for k in ("offensive_rating","defensive_rating","sample_games")} for t in teams}
  recent_projection=projected
  if basis=="unavailable" and official_context:
   basis="nba_official_season_aggregate_fallback"
   projected=official_context["projections"]
   estimated=official_context["projected_game_pace"]
   matchup_inputs=official_context["teams"]
  output[str(future["game_id"])]={"teams":stats,"projections":projected,
   "recent_boxscore_projections":recent_projection,"official_season_context":official_context,
   "projection_basis":basis,"matchup_inputs":matchup_inputs,
   "projected_combined_team_possessions":round(sum(projected[t]["possessions_projected"] for t in teams),3) if estimated is not None else None,
   "projected_game_pace":estimated,
   "all_starters_confirmed":all(stats[t]["starting_five_status"]=="confirmed" for t in teams),
   "probability_adjustment_authorized":False}
 return {"games":output,"excluded_history":excluded,"duplicates_removed":duplicates,"snapshot_sha256":snapshot["content_sha256"],"no_odds_input":True,"method":METHOD,
 "limitations":"ORtg/DRtg use matched possession exposure. Pace needs known duration; overtime is normalized to 48 minutes. Four Factors are descriptive; projected PPP and side-count gap are uncalibrated hypotheses. Scoring-possession percentage requires play-by-play scoring possession counts. No validated probability adjustment."}

def markdown(report):
 out=["## NBA — Quintetos, eficiencia y posesiones","","**Historial observado y proyección exploratoria; no sustituyen titulares confirmados ni probabilidades validadas.**",""]
 for gid,g in report["games"].items():
  out.append("### "+gid+" · "+g["projection_basis"])
  out.append("| Equipo | Quinteto confirmado | ORtg | DRtg | Posesiones del equipo | PPP esperado | Puntos esperados | Muestra ritmo | % posesiones anotadas |")
  out.append("|---|---|---:|---:|---:|---:|---:|---:|---:|")
  for team,stats in g["teams"].items():
   pred=g["projections"][team]
   selected=g["matchup_inputs"][team]
   fmt=lambda v:"—" if v is None else f"{v:.3f}"
   starters=", ".join(stats["confirmed_starters"]) if stats["confirmed_starters"] else "No verificado"
   out.append(f'| {team} | {starters} | {fmt(selected["offensive_rating"])} | {fmt(selected["defensive_rating"])} | {fmt(pred["possessions_projected"])} | {fmt(pred["matchup_points_per_possession"])} | {fmt(pred["projected_points"])} | {stats["duration_sample_games"]}/{stats["sample_games"]} | — |')
  out.extend(["","Four Factors del historial ESPN (fracción y n de juegos útiles):",
              "| Equipo/lado | eFG | TOV/posesión | ORB% | FTA/FGA |","|---|---:|---:|---:|---:|"])
  for team,stats in g["teams"].items():
   for side,metrics in stats["four_factors"].items():
    values=["— ("+str(v["sample_games"])+")" if v["value"] is None else f'{v["value"]:.3f} ({v["sample_games"]})' for v in metrics.values()]
    out.append("| "+team+" / "+side+" | "+" | ".join(values)+" |")
  out.append(f'\\n**Total de posesiones de ambos equipos:** {g["projected_combined_team_possessions"] if g["projected_combined_team_possessions"] is not None else "—"} · **Ritmo proyectado (pace):** {g["projected_game_pace"] if g["projected_game_pace"] is not None else "—"}')
 out+=["","El pace representa aproximadamente las posesiones de cada equipo en 48 minutos; el total combinado suma las posesiones de ambos equipos. Las posesiones por lado pueden diferir ligeramente; la diferencia estimada se contrae y se limita a dos. Si falta duración, no se proyecta ritmo.","Las tasas por posesión de anotación requieren secuencias play-by-play; no equivalen a puntos/posesión."]
 return "\n".join(out)+"\n"
def main():
 p=argparse.ArgumentParser()
 for name in ("snapshot","history","observations","output","summary"):p.add_argument("--"+name,required=True)
 p.add_argument("--lineups")
 p.add_argument("--official-pace")
 a=p.parse_args()
 load=lambda path:json.loads(Path(path).read_text())
 report=build(load(a.snapshot),load(a.history),load(a.observations),load(a.lineups) if a.lineups else None,load(a.official_pace) if a.official_pace else None)
 for filename,contents in ((a.output,json.dumps(report,indent=2)),(a.summary,markdown(report))):
  path=Path(filename);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(contents)
 print(json.dumps({"games":len(report["games"]),"confirmed_games":sum(g["all_starters_confirmed"] for g in report["games"].values())}))
if __name__=="__main__":main()

