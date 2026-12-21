"""Assemble strictly pregame, source-linked input bundles for NHL joint engine #320."""
import argparse, hashlib, json, math, re
from datetime import datetime, timezone, date, timedelta
from pathlib import Path
from urllib.parse import quote, urlencode
from nhl.season_stats import season_filter
from nhl.club_production import split_production
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from nhl.pulso_goalie_multisource_257 import TEAM_NAMES, norm
from nhl.joint_validation import overtime
from nhl.division_rivalry import estimate as estimate_division_rivalry, load_history as load_division_history
from nhl.goalie_starter_shadow import candidate_distribution
from nhl.goalie_edge_experimental_638 import index_capture as index_goalie_edge_capture
from nhl.goalie_strength_state_657 import eligible as strength_eligible
from nhl.goalie_integrity_659 import fixture_evidence
from nhl.personnel_integrity_660 import availability_ledger
from nhl.rivalry_history_660 import refresh as refresh_rivalry

API = "https://api.nhle.com/stats/rest/en"

def aggregate_fallback_required(lineup_missing, modeled_count, multi_team_player_count, *, complete_projected_lineup=False):
    """Use team totals only when this projected lineup cannot be modeled safely."""
    return bool(lineup_missing or modeled_count == 0 or (multi_team_player_count > 0 and not complete_projected_lineup))


def reconcile_incoming_with_modeled_lines(incoming, lines):
    """An OUT/IR or missing-stat removal cannot survive as an incoming skater."""
    ids = {p["player_id"] for line in lines for p in line["players"]}
    return [p for p in incoming if p["player_id"] in ids]


def blocker_category(reason):
    """Report captured projections separately from unavailable lineup sources."""
    text = str(reason).lower()
    if "projected lines captured but player identity unresolved" in text:
        return "lineup_identity_partial"
    if "projected lineup not captured" in text:
        return "lineup_source_missing"
    # Keep the established category for structural/incomplete evidence while
    # giving the user a more precise display status below.
    if "lineup evidence incomplete" in text or "projected" in text and ("incomplete" in text or "missing" in text):
        return "lineup_not_confirmed"
    return "other_input_unavailable"

def utc(value):
    d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if d.tzinfo is None: raise ValueError("Source timestamps must include timezone")
    return d.astimezone(timezone.utc)

def season_for(day):
    y, m = int(day[:4]), int(day[5:7]); start = y if m >= 7 else y - 1
    return f"{start}{start+1}"

def get_json(url):
    try:
        with urlopen(Request(url, headers={"Accept":"application/json", "User-Agent":"PULSO-NHL-joint/1.0"}), timeout=25) as r:
            raw = r.read(8_000_001)
            if len(raw) > 8_000_000: raise ValueError("Oversized official source")
    except HTTPError as error:
        details=error.read(4096).decode("utf-8","replace").replace("\n"," ")[:1000]
        raise ValueError(f"NHL Stats API HTTP {error.code} for {url}: {details}") from error
    return json.loads(raw), {"url":url,"sha256":hashlib.sha256(raw).hexdigest(),"retrieved_at_utc":datetime.now(timezone.utc).isoformat()}

def stat_rows(resource, season, cutoff, sort="playerId:ASC"):
    # These are season-summary tables, not per-game rows; gameDate is not a
    # valid dimension here. Keep the fixture cutoff by the source timestamp
    # gate in build(): every included game's start must be after every query.
    date.fromisoformat(cutoff)
    sort_field, separator, direction=sort.rpartition(":")
    if not separator or not sort_field.replace("_","").isalnum() or direction not in ("ASC","DESC"):
        raise ValueError("Invalid NHL Stats sort specification")
    sort_value=json.dumps([{"property":sort_field,"direction":direction}],separators=(",",":"))
    rows=[];start=0;total=None; sources=[]
    while total is None or start < total:
        q=urlencode({"isAggregate":"false","isGame":"false","start":start,"limit":100,"sort":sort_value,"cayenneExp":season_filter(season)},quote_via=quote)
        url=f"{API}/{resource}?{q}"; payload,meta=get_json(url); data=payload.get("data")
        if not isinstance(data,list) or type(payload.get("total")) is not int: raise ValueError("Invalid NHL Stats response: "+resource)
        if any(str(row.get("seasonId")) != season for row in data):
            raise ValueError("Wrong NHL Stats season: "+resource)
        if total is None: total=payload["total"]
        if payload["total"]!=total or len(data)>100 or (total and not data): raise ValueError("Incomplete NHL Stats pagination: "+resource)
        rows.extend(data);sources.append(meta);start+=len(data)
    if len(rows)!=total: raise ValueError("NHL Stats row count mismatch: "+resource)
    return rows,sources

def number(row,key,positive=False):
    x=row.get(key)
    if type(x) not in (int,float) or not math.isfinite(x) or x < 0 or (positive and x<=0): raise ValueError("Missing/invalid NHL stat "+key)
    return x

def normalize_toi(row):
    # The Stats REST timeonice report uses abbreviated strength columns.
    result = dict(row)
    for prefix, legacy in (("ev","evenStrength"), ("pp","powerPlay"), ("sh","shorthanded")):
        field = prefix + "TimeOnIcePerGame"
        if field in row:
            result[legacy + "TimeOnIcePerGame"] = row[field]
    return result


def toi(value, *, allow_missing=False, label="TOI", seconds=False):
    # NHL stats can return null for zero PP/PK usage. When EV alone is null,
    # player_record derives it from the official total minus PP and PK TOI.
    # Total TOI remains required; no missing total is imputed.
    if value is None or (isinstance(value, str) and not value.strip()):
        if allow_missing:
            return 0.0
        raise ValueError("Missing NHL time-on-ice value for " + label)
    if type(value) in (float,int) and math.isfinite(value) and value>=0:
        return value/60 if seconds or value>100 else value
    if isinstance(value,str):
        value=value.strip()
        if ":" in value:
            mm,ss=value.split(":",1)
            if mm.isdigit() and ss.isdigit() and int(ss)<60:return int(mm)+int(ss)/60
        elif value.isdigit():
            numeric=int(value)
            return numeric/60 if seconds or numeric>100 else float(numeric)
    raise ValueError("Invalid NHL time-on-ice value for " + label + ": " + repr(value))

def projected_unresolved_names(groups):
    """Only projected forward/defense slots count against lineup identity."""
    return [person.get("name") or str(person.get("player_id") or "unknown")
            for field in ("forwards", "defense")
            for line in (groups.get(field) or [])
            for person in line
            if not person.get("identity_resolved") or person.get("player_id") is None]


def is_known_goalie(person, code, goalie_candidates, goalie_index):
    pid = person.get("player_id")
    position = str(person.get("position") or person.get("position_code") or "").strip().upper()
    return position in ("G", "GOALIE") or (pid is not None and (
        str(pid) in {str(g.get("player_id")) for g in goalie_candidates}
        or (str(pid), code) in goalie_index))


def build(report, context, changes, goalies, special, cutoff, division_history=None, division_history_source=None, return_to_play=None, rotowire=None, schedule_context=None, goalie_edge=None, goalie_research=None, refresh_rivalry_history=False):
    fixtures={str(g["game_id"]):g for g in report.get("games",[])}
    if len(fixtures)!=len(report.get("games",[])): raise ValueError("Duplicate schedule fixture")
    edge_index=index_goalie_edge_capture(report,goalie_edge) if goalie_edge is not None else {}
    if context.get("kind")!="nhl_pregame_player_evidence_v1" or changes.get("kind")!="nhl_projected_lineup_changes_v1": raise ValueError("Wrong lineup evidence contract")
    if goalies.get("kind")!="nhl_all_goalie_candidates_history_260": raise ValueError("Wrong goalie history contract")
    day=date.fromisoformat(cutoff); season=season_for(cutoff)
    return_by_game={}
    if (isinstance(return_to_play,dict) and return_to_play.get("kind")=="nhl_return_to_play_v1"
            and return_to_play.get("date")==cutoff):
        return_by_game={str(item.get("game_id")):item for item in return_to_play.get("games",[])
                        if isinstance(item,dict) and item.get("game_id") is not None}
    rotowire_by_game={}
    if rotowire is not None:
        if (rotowire.get("kind")!="nhl_rotowire_reconciled_pregame_v475"
                or rotowire.get("official") is not False
                or rotowire.get("probabilities_modified") is not False):
            raise ValueError("Wrong RotoWire evidence contract")
        rotowire_by_game={str(item.get("game_id")):item for item in rotowire.get("games",[])
                          if isinstance(item,dict) and item.get("game_id") is not None}
        if len(rotowire_by_game)!=len(rotowire.get("games",[])):
            raise ValueError("Duplicate RotoWire fixture")
    schedule_by_game={}
    if schedule_context is not None:
        if schedule_context.get("kind")!="nhl_official_schedule_context_v1":
            raise ValueError("Wrong schedule-context evidence contract")
        schedule_as_of=utc(schedule_context.get("as_of_utc"))
        schedule_rows=schedule_context.get("games")
        if not isinstance(schedule_rows,list):
            raise ValueError("Missing captured schedule-context games")
        for row in schedule_rows:
            gid=str(row.get("game_id") or "")
            fixture=fixtures.get(gid)
            if not fixture or gid in schedule_by_game:
                raise ValueError("Invalid or duplicate schedule-context fixture")
            if (row.get("home"),row.get("away"),row.get("start_utc")) != (
                    fixture.get("home"),fixture.get("away"),fixture.get("start_utc")):
                raise ValueError("Schedule-context fixture identity mismatch")
            start=utc(fixture["start_utc"])
            if schedule_as_of>=start:
                raise ValueError("Schedule context captured after puck drop")
            sides=row.get("teams")
            if not isinstance(sides,dict):
                raise ValueError("Missing schedule-context team records")
            for team in (fixture["home"],fixture["away"]):
                side=sides.get(team)
                if not isinstance(side,dict):
                    raise ValueError("Missing schedule-context side")
                if side.get("status")=="observed_schedule_context":
                    source=side.get("source") or {}
                    expected_prefix="https://api-web.nhle.com/v1/club-schedule-season/"+team+"/"
                    if not str(source.get("url") or "").startswith(expected_prefix):
                        raise ValueError("Unexpected official schedule URL")
                    if not re.fullmatch(r"[a-f0-9]{64}",str(source.get("sha256") or "")):
                        raise ValueError("Missing schedule-source digest")
                    retrieved=utc(source.get("retrieved_at"))
                    if retrieved>=start or retrieved>schedule_as_of:
                        raise ValueError("Schedule source outside pregame capture window")
            schedule_by_game[gid]=row
        if set(schedule_by_game)!=set(fixtures):
            raise ValueError("Schedule-context fixture coverage mismatch")
    if division_history is None:
        history_path=Path(__file__).resolve().parents[1]/"reports/nhl/goalie-candidate-2026-11-02/evidence/labels.csv"
        if history_path.is_file():
            division_history,division_history_source=load_division_history(history_path)
        else:
            division_history,division_history_source=[],None
    rivalry_history,rivalry_source=division_history,division_history_source
    if refresh_rivalry_history:
        rivalry_history,rivalry_source=refresh_rivalry(division_history,division_history_source,cutoff,get_json)
    skaters,s1=stat_rows("skater/summary",season,cutoff)
    toi_rows,s2=stat_rows("skater/timeonice",season,cutoff)
    teams,s3=stat_rows("team/summary",season,cutoff,"teamId:ASC")
    pp_rows,s4=stat_rows("team/powerplay",season,cutoff,"teamId:ASC")
    pk_rows,s5=stat_rows("team/penaltykill",season,cutoff,"teamId:ASC")
    penalty_rows,s6=stat_rows("team/penalties",season,cutoff,"teamId:ASC")
    goalie_stats,s7=stat_rows("goalie/summary",season,cutoff)
    # Stats API source observations must precede the earliest included fixture.
    observed=max(utc(x["retrieved_at_utc"]) for x in s1+s2+s3+s4+s5+s6+s7)
    name_to_code={norm(v):k for k,v in TEAM_NAMES.items()}
    def index_teams(rows):
        result={}
        for row in rows:
            code=name_to_code.get(norm(row.get("teamFullName","")))
            if not code or code in result: raise ValueError("Unmapped/duplicate NHL team summary identity")
            result[code]=row
        return result
    pp_index=index_teams(pp_rows);pk_index=index_teams(pk_rows);penalty_index=index_teams(penalty_rows)
    excluded = set(special.get("excluded_current_day_teams", []))
    prior_pk = [row for code, row in pk_index.items() if code not in excluded]
    league_opps=sum(number(x,"timesShorthanded") for x in prior_pk)
    league_pp_goals=sum(number(x,"ppGoalsAgainst") for x in prior_pk)
    if not league_opps: raise ValueError("League PK opportunity sample is empty")
    league_pk_rate=league_pp_goals/league_opps
    player={}
    for row in skaters:
        pid=str(row.get("playerId"))
        if not pid.isdigit() or pid in player: raise ValueError("Invalid/duplicate NHL player stats identity")
        player[pid]=row
    toi_by_id={str(x.get("playerId")):normalize_toi(x) for x in toi_rows}
    if len(toi_by_id)!=len(toi_rows): raise ValueError("Duplicate NHL TOI identity")
    team_by_code=index_teams(teams)
    # Only recover the residual team ledger. Traded skaters without club-specific
    # EV/PP/PK minutes remain excluded from individual projections.
    requested = {f[k] for f in fixtures.values() for k in ("home", "away")}
    traded = [r for r in skaters if "," in str(r.get("teamAbbrevs"))
              and requested.intersection(r["teamAbbrevs"].split(","))]

    def recover(row):
        pid = row["playerId"]
        try:
            url = f"https://api-web.nhle.com/v1/player/{pid}/game-log/{season}/2"
            payload, source = get_json(url)
            return pid, (split_production(row, payload, season, cutoff, excluded), source)
        except (OSError, ValueError, KeyError, TypeError):
            return pid, None

    with ThreadPoolExecutor(max_workers=4) as executor:
        splits = dict(executor.map(recover, traded))
    goalie_rows_by_identity={}
    for row in goalie_stats:
        pid=row.get("playerId"); code=row.get("teamAbbrevs")
        if type(pid) is not int or not isinstance(code,str) or not code:
            raise ValueError("Invalid NHL goalie summary identity")
        goalie_rows_by_identity.setdefault((str(pid),code),[]).append(row)
    goalie_games={str(g["game_id"]):g for g in goalies.get("games",[])}
    change_games={str(g["game_id"]):g for g in changes.get("games",[])}
    context_games={str(g["game_id"]):g for g in context.get("games",[])}
    output=[]; blocked=[]
    def player_record(person,code):
        pid=str(person.get("player_id"));s=player.get(pid);t=toi_by_id.get(pid)
        if not s or not t: raise ValueError(code+" missing official prior player/TOI stats for "+str(person.get("name")))
        abbrevs=str(s.get("teamAbbrevs",""))
        if abbrevs != code: raise ValueError(code+" player season stats are multi-team or wrong-team: "+str(person.get("name")))
        gp=number(s,"gamesPlayed",True)
        pp=toi(t.get("powerPlayTimeOnIcePerGame"),allow_missing=True,label="PP",seconds=True)
        pk=toi(t.get("shorthandedTimeOnIcePerGame"),allow_missing=True,label="PK",seconds=True)
        total=toi(t.get("timeOnIcePerGame"),label="total",seconds=True)
        raw_ev=t.get("evenStrengthTimeOnIcePerGame")
        if raw_ev is None or (isinstance(raw_ev,str) and not raw_ev.strip()):
            ev=total-pp-pk
            if ev < -1.5:
                raise ValueError("Cannot derive EV TOI from official total, PP and PK values for "+str(person.get("name")))
            ev=max(0.0,ev)
            ev_source="derived_official_total_minus_PP_and_PK"
        else:
            ev=toi(raw_ev,label="EV",seconds=True)
            ev_source="official_even_strength_time_on_ice_per_game"
        minutes={"EV":ev,"PP":pp,"PK":pk}
        minute_sources={"EV":ev_source,"PP":"official_power_play_time_on_ice_per_game_or_explicit_zero",
                        "PK":"official_shorthanded_time_on_ice_per_game_or_explicit_zero"}
        prod={k:number(s,k) for k in ("goals","assists","shots","penaltyMinutes","evGoals","ppGoals","shGoals","evPoints","ppPoints","shPoints")}
        return {"player_id":int(pid),"name":person.get("name") or s.get("skaterFullName"),"team_abbrevs":code,"position":s.get("positionCode"),"availability":"active","games_played":gp,"minutes_per_game":minutes,"minutes_per_game_sources":minute_sources,"total_minutes_per_game":total,"production":prod}
    for gid,f in fixtures.items():
        start=utc(f["start_utc"])
        if start <= observed or start <= utc(report["generated_at_utc"]): continue
        for captured_at in (context.get("as_of_utc"), changes.get("as_of_utc", report["generated_at_utc"]), goalies.get("as_of_utc"), special.get("as_of_utc")):
            if captured_at and utc(captured_at) >= start: raise ValueError("Pregame evidence captured after puck drop")
        try:
            cg=context_games.get(gid); lg=change_games.get(gid); gg=goalie_games.get(gid); rg=rotowire_by_game.get(gid)
            game_fallback_reasons=[]
            if not cg or (cg.get("home"),cg.get("away"))!=(f["home"],f["away"]):
                cg={"home":f["home"],"away":f["away"],"teams":{}}
                game_fallback_reasons.append("No hay captura de alineaciones identificable para este partido.")
            if not gg or (gg.get("home"),gg.get("away")) not in ((None,None),(f["home"],f["away"])):
                gg={"teams":{}}
                game_fallback_reasons.append("No hay historial individual verificable de porteros.")
            if lg and (lg.get("home"),lg.get("away")) not in ((None,None),(f["home"],f["away"])):
                lg=None
                game_fallback_reasons.append("La comparación de alineaciones corresponde a otro partido.")
            if rg and ((rg.get("home"),rg.get("away"))!=(f["home"],f["away"])
                       or rg.get("start_utc")!=f["start_utc"]):
                raise ValueError("RotoWire fixture identity mismatch")
            if rg and rg.get("source",{}).get("captured_at_utc") and utc(rg["source"]["captured_at_utc"])>=start:
                raise ValueError("late RotoWire evidence")
            change_teams=(lg or {}).get("teams",{})
            sides={};unknown=[];split_sources={}
            editorial_source=cg.get("editorial_source")
            if not editorial_source or not editorial_source.get("sha256") or not editorial_source.get("url") or not cg.get("feature_as_of_utc"):
                game_fallback_reasons.append("No hay procedencia editorial fechada para validar líneas.")
            for code in (f["home"],f["away"]):
                side=cg["teams"].get(code) or {}; diff=change_teams.get(code); teamrow=team_by_code.get(code); sp=special.get("teams",{}).get(code)
                groups=side.get("projected")
                if not isinstance(groups,dict):
                    groups={}
                lineup_conflict=bool(side.get("availability_conflict"))
                lineup_missing=lineup_conflict or not (groups.get("forwards") or groups.get("defense"))
                fallback_reasons=list(game_fallback_reasons)
                if side.get("fallback_personnel"):
                    fallback_reasons.append("Personal estimado experimentalmente; no son tríos ni parejas confirmados.")
                if lineup_conflict: fallback_reasons.append("La proyección de líneas contradice el reporte de disponibilidad.")
                if lineup_missing: fallback_reasons.append("No hay alineación proyectada identificable.")
                coverage=side.get("projected_skaters_identity_coverage",{})
                projected_partial=(lineup_missing or bool(projected_unresolved_names(groups))
                                   or not groups.get("forwards") or not groups.get("defense"))
                unresolved_names=projected_unresolved_names(groups)
                if lineup_missing:
                    unknown.append(code+" projected lineup missing or contradictory; team aggregate fallback; player props and lineup effects omitted")
                    diff={"new_in_projection":[],"out_of_projection":[]}
                if not diff or diff.get("status")!="projected_changes_observed_not_calibrated":
                    fallback_reasons.append("No hay comparación verificable con la alineación anterior.")
                    if not lineup_missing: unknown.append(code+" prior-lineup comparison unavailable; no removals inferred")
                    diff={"new_in_projection":[],"out_of_projection":[]}
                if projected_partial:
                    if not unresolved_names:
                        unresolved_names=[
                            person.get("name")
                            for group_name in ("forwards","defense")
                            for row in (groups.get(group_name) or [])
                            for person in row
                            if not person.get("identity_resolved")
                        ]
                    if unresolved_names:
                        unknown.append(code+" projected skaters excluded (identity unresolved): "+", ".join(str(name) for name in unresolved_names[:12]))
                    if lineup_missing or not diff or diff.get("status")!="projected_changes_observed_not_calibrated":
                        if not lineup_missing:
                            unknown.append(code+" prior-lineup comparison unavailable; no removals inferred")
                        diff={"new_in_projection":[],"out_of_projection":[]}
                if not teamrow: raise ValueError(code+" official team stats unavailable")
                if sp and sp.get("games_played") != teamrow.get("gamesPlayed"):
                    unknown.append(code+" PP/PK games disagree with team summary")
                    sp = None
                if not sp:
                    fallback_reasons.append("Faltan estadísticas oficiales de PP/PK para "+code+".")
                    sp={"source_status":"unavailable","games_played":0,"powerplay_goals":0,"powerplay_opportunities":0,"opponent_powerplay_goals":0,"times_shorthanded":0}
                elif number(sp,"powerplay_opportunities")<=0 or number(sp,"times_shorthanded")<=0:
                    fallback_reasons.append("La muestra oficial de PP/PK está incompleta para "+code+".")
                lines=[]
                coverage_counts={}
                for unit,field in (("forwards","forwards"),("defense","defense")):
                    raw=groups.get(field)
                    expected=12 if unit=="forwards" else 6
                    if not isinstance(raw,list) or len(raw)!=(4 if unit=="forwards" else 3):
                        fallback_reasons.append("La proyección de "+field+" está incompleta.")
                        raw=[]
                    resolved_count=sum(1 for line in raw for person in line if person.get("identity_resolved") and person.get("player_id") is not None)
                    coverage_counts[unit]=dict(expected=expected,captured=sum(len(line) for line in raw),resolved=resolved_count,
                                                       ev_toi_derived=sum(1 for line in raw for person in line if person.get("identity_resolved") and person.get("player_id") is not None and player.get(str(person.get("player_id"))) and toi_by_id.get(str(person.get("player_id"))) and (toi_by_id[str(person.get("player_id"))].get("evenStrengthTimeOnIcePerGame") is None or not str(toi_by_id[str(person.get("player_id"))].get("evenStrengthTimeOnIcePerGame")).strip())))
                    if coverage_counts[unit]["captured"] < expected:
                        fallback_reasons.append("Faltan plazas de "+unit+" en la alineación capturada.")
                        unknown.append(code+" "+unit+" projected slots not captured: "+str(expected-coverage_counts[unit]["captured"]))
                    def safe_player_record(person,reason):
                        try:
                            return player_record(person,code)
                        except (KeyError,TypeError,ValueError) as error:
                            fallback_reasons.append("Hay jugadores sin estadísticas individuales atribuibles con certeza.")
                            unknown.append(code+" "+reason+" excluded for "+str(person.get("name") or person.get("player_id"))+": "+str(error)[:140])
                            return None
                    if unresolved_names:
                        fallback_reasons.append("Hay identidades de jugadores de la alineación sin resolver.")
                    for i,line in enumerate(raw,1):
                        resolved=[person for person in line if person.get("identity_resolved") and person.get("player_id") is not None]
                        modeled=[record for record in (safe_player_record(person,"projected player history") for person in resolved) if record]
                        lines.append({"unit":unit,"line":i,"players":modeled})
                if not any(item["players"] for item in lines) and not lineup_missing:
                    unknown.append(code+" projected lineup has no resolved identities; using team aggregate baseline only; player props and lineup-specific effects omitted")
                    fallback_reasons.append("No hay identidades de patinadores utilizables.")
                    lineup_missing=True
                    diff={"new_in_projection":[],"out_of_projection":[]}
                captured_ids={person["player_id"] for line in lines for person in line["players"]}
                incoming=[]
                for x in diff.get("new_in_projection",[]):
                    if x.get("player_id") in captured_ids:
                        record=safe_player_record({"player_id":x.get("player_id"),"name":x.get("name")},"incoming player history")
                        if record: incoming.append(record)
                    else:
                        unknown.append(code+" incoming skater omitted from adjustment; absent from identified projected lines: "+str(x.get("name") or x.get("player_id")))
                outgoing=[]
                for x in diff.get("out_of_projection",[]):
                    p=safe_player_record({"player_id":x.get("player_id"),"name":x.get("name")},"outgoing player history")
                    if p: p["position"]="D" if x.get("position_group")=="defense" else "F";outgoing.append(p)
                absent=[]
                injured_goalie_ids=set()
                editorial_unavailable_ids=set()
                for field in ("injuries","scratches"):
                    names=groups.get(field)
                    if names is None:
                        fallback_reasons.append("Falta la captura de "+field+" para confirmar disponibilidad.")
                        unknown.append(code+" "+field+" source missing"); continue
                    for person in names:
                        if not person.get("identity_resolved"):
                            fallback_reasons.append("Hay una baja o ausencia sin identidad verificable.")
                            unknown.append(code+" unresolved "+field+": "+str(person.get("name"))); continue
                        pid=person.get("player_id")
                        if is_known_goalie(person,code,gg.get("teams",{}).get(code,[]),goalie_rows_by_identity):
                            if field=="injuries" and pid is not None:
                                injured_goalie_ids.add(str(pid))
                            unknown.append(code+" goalie availability excluded from skater availability: "+str(person.get("name")))
                            fallback_reasons.append("Se detectó una baja de portero; no se atribuye como baja de patinador.")
                            continue
                        if type(pid) is int: editorial_unavailable_ids.add(pid)
                        p=safe_player_record(person,field+" player history")
                        if p: p["availability"]="injury" if field=="injuries" else "scratch";absent.append(p)
                # Add only explicit RotoWire OUT/IR statuses after identity and team-history reconciliation.
                # Absence from a provider list is never interpreted as availability.
                rw_side=(rg or {}).get("teams",{}).get(code,{})
                rw_injuries=rw_side.get("injuries") or {}
                rw_out_ids=set()
                if rw_side.get("capture_status")=="captured" and rw_injuries.get("status")=="observed":
                    for report_row in rw_injuries.get("players",[]):
                        if not isinstance(report_row,dict):
                            continue
                        reported=str(report_row.get("reported_status") or "").strip().upper()
                        if reported not in ("OUT","IR","IR-LT","IR-NR"):
                            continue
                        report_name=report_row.get("resolved_name") or report_row.get("name") or "Jugador sin nombre"
                        identity_status=report_row.get("identity_status")
                        pid=report_row.get("player_id")
                        if type(pid) is not int or identity_status not in ("exact","unique_initial_and_surname"):
                            fallback_reasons.append("RotoWire reportó una baja sin identidad reconciliada para "+str(report_name)+".")
                            unknown.append(code+" RotoWire unavailable player unresolved: "+str(report_name)+" ("+reported+")")
                            continue
                        position=str(report_row.get("position_group") or report_row.get("position_observation") or "").strip().upper()
                        if position in ("G","GOALIE","GOALIE"):
                            injured_goalie_ids.add(str(pid))
                            unknown.append(code+" RotoWire goalie injury tracked in goalie scenarios, not skater availability: "+str(report_name))
                            continue
                        rw_out_ids.add(pid)
                        record=safe_player_record({"player_id":pid,"name":report_name},"RotoWire unavailable player")
                        if not record:
                            continue
                        record["availability"]="injury"
                        record["availability_source"]="RotoWire explicit "+reported
                        record["reported_status"]=reported
                        if not any(item.get("player_id")==pid for item in absent):
                            absent.append(record)
                removed_from_projection=[]
                unavailable_ids_from_sources=rw_out_ids | editorial_unavailable_ids
                if unavailable_ids_from_sources:
                    for line in lines:
                        retained=[]
                        for player_row in line["players"]:
                            if player_row["player_id"] in unavailable_ids_from_sources:
                                removed_from_projection.append(player_row)
                            else:
                                retained.append(player_row)
                        line["players"]=retained
                    existing_out={item.get("player_id") for item in outgoing}
                    for player_row in removed_from_projection:
                        player_row["position"]="D" if player_row.get("position")=="D" else "F"
                        if player_row.get("player_id") not in existing_out:
                            outgoing.append(player_row)
                            existing_out.add(player_row.get("player_id"))
                    if removed_from_projection:
                        unknown.append(code+" Source-reported unavailable players removed from projected skaters; unfilled minutes remain in team baseline: "+", ".join(item["name"] for item in removed_from_projection))
                reserve_used=[]
                if side.get("fallback_personnel"):
                    used_ids={p["player_id"] for line in lines for p in line["players"]}
                    unavailable_ids={p.get("player_id") for p in absent} | unavailable_ids_from_sources
                    for p in side.get("fallback_reserves", []):
                        pid=p.get("player_id")
                        if pid in used_ids or pid in unavailable_ids or not p.get("identity_resolved"):
                            continue
                        unit={"forward":"forwards","defense":"defense"}.get(p.get("position_group"))
                        width=3 if unit=="forwards" else 2
                        slot=next((line for line in lines if unit and line["unit"]==unit and len(line["players"])<width),None)
                        if slot is None:
                            continue
                        record=safe_player_record(p,"experimental reserve")
                        if record:
                            slot["players"].append(record)
                            used_ids.add(pid)
                            reserve_used.append({"player_id":pid,"name":record["name"],"source":p.get("personnel_source")})
                previous_incoming=incoming
                incoming=reconcile_incoming_with_modeled_lines(incoming, lines)
                if len(previous_incoming)!=len(incoming):
                    unknown.append(code+" incoming lineup adjustment omitted for players absent from final modeled personnel")
                availability_audit=[]
                out_statuses=("OUT","IR","IR-LT","IR-NR")
                for report_row in (rw_injuries.get("players",[]) if isinstance(rw_injuries.get("players"),list) else []):
                    if not isinstance(report_row,dict):
                        continue
                    reported=str(report_row.get("reported_status") or "").strip().upper() or None
                    pid=report_row.get("player_id")
                    identity_status=report_row.get("identity_status")
                    position=str(report_row.get("position_group") or report_row.get("position_observation") or "").strip().upper()
                    is_goalie=position in ("G","GOALIE")
                    if reported not in out_statuses:
                        decision="informational_status_not_removed" if reported else "status_missing_not_removed"
                    elif identity_status not in ("exact","unique_initial_and_surname") or type(pid) is not int:
                        decision="out_status_identity_unresolved_not_removed"
                    elif is_goalie:
                        decision="goalie_status_routed_to_goalie_context"
                    elif pid not in rw_out_ids:
                        decision="out_status_not_eligible_identity_gate"
                    elif any(player_row.get("player_id")==pid for player_row in removed_from_projection):
                        decision="out_status_removed_from_projected_skaters"
                    else:
                        decision="out_status_player_not_in_projected_lines"
                    availability_audit.append({
                        "player_id":pid if type(pid) is int else None,
                        "name":report_row.get("resolved_name") or report_row.get("name"),
                        "reported_status":reported,
                        "identity_status":identity_status,
                        "decision":decision,
                    })
                candidates=gg.get("teams",{}).get(code,[]);glist=[]
                team_games=number(teamrow,"gamesPlayed",True)
                for g in candidates:
                    try:
                        if g.get("status")!="observed": raise ValueError("history unavailable")
                        pid=str(g["player_id"])
                        if pid in injured_goalie_ids: continue
                        stat_rows_for_goalie=goalie_rows_by_identity.get((pid,code),[])
                        if len(stat_rows_for_goalie)>1: raise ValueError("duplicate goalie start history")
                        games_started=number(stat_rows_for_goalie[0],"gamesStarted") if stat_rows_for_goalie else 0
                        if games_started>team_games: raise ValueError("goalie starts exceed team games")
                        goalie_stats=g["metrics"]["season_to_date"]
                        glist.append({"player_id":g["player_id"],"name":g["name"],"status":"observed","candidate_status":g.get("candidate_status"),"independently_confirmed_starter":False,"provider_confirmed_starter":False,"provider_status":None,"provider_confirmation_source":None,"games_started_before_cutoff":games_started,"team_games_played_before_cutoff":team_games,"metrics":{"last_5_games":g["metrics"].get("last_5_games"),"season_to_date":{"shots_against":goalie_stats["shots_against"],"saves":goalie_stats["saves"]}}})
                    except (KeyError,TypeError,ValueError) as error:
                        fallback_reasons.append("Falta historial individual verificable de un portero.")
                        unknown.append(code+" goalie candidate omitted: "+str(error)[:120])
                # New exact-manpower research evidence is optional; never block v12.
                for goalie in glist:
                    raw_candidate=next((g for g in candidates if g.get("player_id")==goalie["player_id"]), {})
                    strength=raw_candidate.get("strength_state")
                    if strength_eligible(strength, goalie["player_id"], code, utc(report["generated_at_utc"]), start):
                        goalie["strength_state"]=strength
                        season_strength=raw_candidate.get("strength_season_658")
                        if strength_eligible(season_strength, goalie["player_id"], code, utc(report["generated_at_utc"]), start):
                            goalie["strength_season_658"]=season_strength
                # Add provider-observed current roster candidates with dated
                # same-club NHL season summary when the game-log path missed them.
                # No forced normalization of historical starts or invented form.
                existing_goalies={g.get("player_id") for g in glist}
                for g in side.get("supplemental_goalie_candidates",[]):
                    pid=g.get("player_id")
                    if type(pid) is not int or pid in existing_goalies or str(pid) in injured_goalie_ids:
                        continue
                    try:
                        rows=goalie_rows_by_identity.get((str(pid),code),[])
                        if len(rows)!=1:
                            continue
                        row=rows[0]
                        starts=number(row,"gamesStarted")
                        shots=number(row,"shotsAgainst",True)
                        saves=number(row,"saves")
                        if not 0<=saves<=shots or not 0<=starts<=team_games:
                            continue
                        glist.append(dict(player_id=pid,name=g["name"],status="observed",
                            candidate_status="experimental_current_personnel_official_summary",
                            independently_confirmed_starter=False,provider_confirmed_starter=False,
                            provider_status=None,provider_confirmation_source=None,
                            games_started_before_cutoff=starts,team_games_played_before_cutoff=team_games,
                            metrics={"last_5_games":None,"season_to_date":{"shots_against":shots,"saves":saves}}))
                        existing_goalies.add(pid)
                    except (KeyError,TypeError,ValueError):
                        continue
                if not glist:
                    shots_against=number(teamrow,"shotsAgainstPerGame",True)
                    goals_against=number(teamrow,"goalsAgainstPerGame")
                    saves_per_game=shots_against-goals_against
                    if saves_per_game<0: raise ValueError(code+" invalid team aggregate goalie proxy")
                    glist=[{"player_id":None,"name":"Promedio defensivo del equipo (sin portero identificado)","status":"observed","candidate_status":"team_aggregate_save_rate_proxy","independently_confirmed_starter":False,"games_started_before_cutoff":0,"team_games_played_before_cutoff":team_games,"starter_probability":None,"metrics":{"season_to_date":{"shots_against":shots_against,"saves":saves_per_game}}}]
                    fallback_reasons.append("Se usa la tasa defensiva oficial como referencia de portería, sin atribuirla a un jugador.")
                rw_goalie=rw_side.get("goalie") if isinstance(rw_side,dict) else None
                rw_status=str((rw_goalie or {}).get("reported_status") or "").strip().upper()
                rw_goalie_id=(rw_goalie or {}).get("player_id")
                rw_identity=(rw_goalie or {}).get("identity_status")
                rw_confirmed=rw_status=="CONFIRMED" and type(rw_goalie_id) is int and rw_identity in ("exact","unique_initial_and_surname")
                matched_provider_goalie=next((g for g in glist if g.get("player_id")==rw_goalie_id),None) if rw_confirmed else None
                if rw_confirmed and matched_provider_goalie:
                    for g in glist:
                        selected=g is matched_provider_goalie
                        g["provider_confirmed_starter"]=selected
                        g["provider_status"]="CONFIRMED" if selected else None
                        g["provider_confirmation_source"]="RotoWire" if selected else None
                        g["starter_probability"]=1.0 if selected else 0.0
                    candidate_starts=sum(g["games_started_before_cutoff"] for g in glist)
                    goalie_start_distribution={"status":"source_confirmed_provider","method":"RotoWire_reported_CONFIRMED_identity_reconciled_to_same_team_goalie_history","source":"RotoWire","provider_status":"CONFIRMED","player_id":rw_goalie_id,"provider_confirmed":True,"independently_confirmed":False,"team_games_played":team_games,"candidate_starts":candidate_starts,"probabilities_sum_to_one":True}
                else:
                    if rw_confirmed:
                        unknown.append(code+" RotoWire reports a confirmed goalie, but identity has no reconciled same-team history; goalie scenario remains historical/unresolved")
                    candidate_starts=sum(g["games_started_before_cutoff"] for g in glist)
                    complete_start_coverage=(candidate_starts==team_games)
                    for g in glist:
                        g["starter_probability"]=g["games_started_before_cutoff"]/team_games if complete_start_coverage else None
                    goalie_start_distribution={"status":"complete_empirical_share" if complete_start_coverage else "incomplete_candidate_coverage","method":"candidate_games_started_divided_by_team_games_played","team_games_played":team_games,"candidate_starts":candidate_starts,"probabilities_sum_to_one":complete_start_coverage,"provider_confirmed":False,"independently_confirmed":False}
                goalie_start_distribution["shadow_candidate_distribution"]=candidate_distribution(glist, team_games, rw_goalie_id if rw_confirmed and matched_provider_goalie else None)
                try:
                    integrity=fixture_evidence(report,[goalies,(goalie_research or {}).get("history")],
                        [goalie_edge,(goalie_research or {}).get("edge")],f)
                except (KeyError,ValueError,TypeError,ArithmeticError):
                    integrity={}
                for goalie in glist:
                    goalie_id=goalie.get("player_id")
                    goalie["goalie_integrity_659"]=integrity.get((code,goalie_id))
                    goalie["edge_goalie_metrics"]=edge_index.get((gid,code,goalie_id),{
                        "status":"unavailable","provider":"NHL EDGE","player_id":goalie_id,
                        "save_pct_5v5":None,"save_pct_high_danger":None,"goals_against_average":None,
                        "source_url":None,"source_sha256":None,"retrieved_at_utc":None,
                        "reason":"no_source_attested_5v5_metric_for_candidate",
                        "applied_to_experimental_probability":False})
                if groups.get("injuries") is None or groups.get("scratches") is None:
                    fallback_reasons.append("El reporte de disponibilidad está incompleto.")
                    unknown.append(code+" incomplete availability report")
                exact=[r for r in skaters if r.get("teamAbbrevs")==code]
                multi=[r for r in skaters if code in str(r.get("teamAbbrevs","")).split(",") and r.get("teamAbbrevs")!=code]
                recovered = []
                unresolved = []
                for row in multi:
                    split = splits.get(row["playerId"])
                    if not split or code not in split[0] or utc(split[1]["retrieved_at_utc"]) >= start:
                        unresolved.append(row)
                        continue
                    recovered.append(split[0][code])
                    split_sources[row["playerId"]] = split[1]
                if unresolved:
                    fallback_reasons.append("Falta desglose por club de jugadores traspasados.")
                    unknown.append(code+" incomplete multi-team skater production")
                totals={k:sum(number(r,k) for r in exact + recovered) for k in ("goals","assists","shots","penaltyMinutes","evGoals","evPoints","ppGoals","ppPoints","shGoals","shPoints")}
                # Keep a full, identity-safe team skater pool for the aggregate
                # fallback. RotoWire's PP units can then affect the experimental
                # goal rate even when 5v5 line combinations are unavailable.
                team_roster_skaters=[]
                for stats_row in skaters:
                    if stats_row.get("teamAbbrevs")!=code or str(stats_row.get("positionCode","")).upper()=="G":
                        continue
                    person={"player_id":stats_row.get("playerId"),"name":stats_row.get("skaterFullName")}
                    try:
                        team_roster_skaters.append(player_record(person,code))
                    except (KeyError,TypeError,ValueError):
                        continue
                gp=number(teamrow,"gamesPlayed",True)
                penaltyrow=penalty_index.get(code)
                if not penaltyrow: raise ValueError(code+" official team penalty stats unavailable")
                team_pim_total=number(penaltyrow,"penaltyMinutes")
                modeled_count=sum(len(line["players"]) for line in lines)
                projected_slots=sum(item["expected"] for item in coverage_counts.values())
                complete_projected_lineup=(not side.get("fallback_personnel") and not lineup_missing and not unresolved_names and modeled_count==projected_slots)
                # Historical transfers elsewhere in the season do not invalidate
                # a complete, individually resolved projected lineup. Partial
                # lineups still use team aggregates when their residual baseline
                # cannot be attributed safely.
                aggregate_only=aggregate_fallback_required(lineup_missing, modeled_count, len(unresolved),
                                                           complete_projected_lineup=complete_projected_lineup)
                sides[code]={"projected_lines":lines,"lineup_source":side.get("lineup_source"),
                    "lineup_coverage":{"partial":aggregate_only or modeled_count<projected_slots,"mode":"team_aggregate_fallback" if aggregate_only else ("experimental_personnel_estimate" if side.get("fallback_personnel") else ("identified_partial_lineup" if modeled_count<projected_slots else "projected_lineup")),
                        "fallback_reasons":list(dict.fromkeys(fallback_reasons)),
                        "expected_skaters":projected_slots,
                        "captured_skaters":sum(item["captured"] for item in coverage_counts.values()),
                        "modeled_skaters":modeled_count,"ev_toi_derived_player_count":sum(item["ev_toi_derived"] for item in coverage_counts.values()),
                        "excluded_names":unresolved_names,"by_unit":coverage_counts,"experimental_reserves_used":reserve_used},
                    "lineup_changes":{"new_in_projection":incoming,"out_of_projection":outgoing},
                    "unavailable_players":absent,"personnel_integrity_660":availability_ledger(groups,rw_side,candidates,lines,glist,absent,{"lineup":editorial_source,"rotowire":(rg or {}).get("source")},season_stats=player,team=code),"availability_audit":{"provider":"RotoWire","capture_status":rw_side.get("capture_status"),"report_status":rw_injuries.get("status"),"source_captured_at_utc":(rg or {}).get("source",{}).get("captured_at_utc"),"players":availability_audit,"probabilities_modified":False},"goalie_candidates":glist,"goalie_start_distribution":goalie_start_distribution,
                    "team_summary":teamrow,"special_teams":{"source_status":sp.get("source_status","observed"),"games_played":sp["games_played"],"powerplay_goals":sp["powerplay_goals"],"powerplay_opportunities":sp["powerplay_opportunities"],"opponent_powerplay_goals":sp["opponent_powerplay_goals"],"times_shorthanded":sp["times_shorthanded"]},
                    "team_roster_penalty_minutes":{"total":team_pim_total,"games_played":gp,"unattributed_multi_team_players":0,"source":"official_team_penalties_report"},
                    "team_roster_production":{"player_rows":len(exact)+len(recovered),"club_splits":len(recovered),"games_played":gp,"totals":totals,"unattributed_multi_team_players":len(unresolved)},"team_roster_skaters":team_roster_skaters,
                    "rotowire_pregame":(rg.get("teams",{}).get(code) if rg else None),
                    "rotowire_market_observation":(rg.get("market_observation") if rg else None),
                    "rotowire_source":(rg.get("source") if rg else None),
                    "schedule":dict(schedule_by_game.get(gid,{}).get("teams",{}).get(code) or
                         {"status":"source_unavailable","applied_to_probability":False},
                         team_code=code,is_home=code==f["home"],
                         feature_as_of_utc=(schedule_context or {}).get("as_of_utc"),
                         probability_effect_applied=False),"_unknown":unknown}
            for code,side in sides.items():
                if side["lineup_coverage"]["mode"]!="team_aggregate_fallback":
                    continue
                # Preserve the opposing side's individually resolved lineup.
                side["projected_lines"]=[]
                side["lineup_changes"]={"new_in_projection":[],"out_of_projection":[]}
                side["unavailable_players"]=[]
                unknown.extend(side["lineup_coverage"].get("fallback_reasons",[]))
            return_game=return_by_game.get(gid,{})
            return_teams=return_game.get("teams",{}) if isinstance(return_game,dict) else {}
            for code in (f["home"],f["away"]):
                return_team=return_teams.get(code,{})
                if not return_team or not isinstance(return_team,dict) or not isinstance(return_team.get("players",{}),dict):
                    return_team={"status":"source_unavailable","players":{},"source_manifest":[]}
                sides[code]["return_to_play"]=return_team
            cutoff_for_engine=cutoff
            # cutoff is an exclusive UTC calendar date. Equality is safe: it excludes
            # all games on the fixture date; captured_at below still enforces pregame timing.
            if date.fromisoformat(cutoff_for_engine)>start.date(): raise ValueError("source cutoff date is after fixture UTC date")
            captured=datetime.now(timezone.utc)
            if captured>=start: raise ValueError("Assembly completed after puck drop")
            manifest=s1+s2+s3+s4+s5+s6+s7+list(split_sources.values())
            if rg and rg.get("source",{}).get("url") and rg.get("source",{}).get("page_sha256"):
                stamp=utc(rg["source"].get("captured_at_utc"))
                if stamp>=start: raise ValueError("late RotoWire source")
                manifest.append({"url":rg["source"]["url"],"sha256":rg["source"]["page_sha256"],"retrieved_at_utc":stamp.isoformat(),"provider":"RotoWire","source_role":"primary_pregame_observation"})
            for code in (f["home"],f["away"]):
                for goalie in sides[code]["goalie_candidates"]:
                    strength_sources={source["game_id"]:source for key in ("strength_state", "strength_season_658") for source in (goalie.get(key) or {}).get("sources", [])}
                    integrity=goalie.get("goalie_integrity_659") or {}
                    strength_sources.update({source["game_id"]:source for source in integrity.get("sources",[])})
                    prior=(integrity.get("prior_edge") or {}).get("source")
                    if prior:
                        manifest.append({"url":prior["url"],"sha256":prior["sha256"],"retrieved_at_utc":prior["retrieved_at_utc"],"source_role":"experimental_goalie_prior_season_659"})
                    for source in strength_sources.values():
                        manifest.append({"url":source["url"],"sha256":source["sha256"],
                                         "retrieved_at_utc":source["retrieved_at_utc"],
                                         "source_role":"experimental_goalie_strength_state"})
                schedule_source=sides[code].get("schedule",{}).get("source") or {}
                if schedule_source.get("url") and schedule_source.get("sha256"):
                    stamp=utc(schedule_source.get("retrieved_at"))
                    if stamp>=start: raise ValueError("late schedule-context source")
                    manifest.append({"url":schedule_source["url"],"sha256":schedule_source["sha256"],
                                     "retrieved_at_utc":stamp.isoformat(),"source_role":"rest_travel_home_context"})
                for source in sides[code].get("return_to_play",{}).get("source_manifest",[]):
                    stamp=source.get("retrieved_at_utc") or source.get("retrieved_at")
                    if stamp and source.get("url"):
                        retrieved=utc(stamp)
                        if retrieved<start:
                            manifest.append({"url":source["url"],"sha256":source.get("sha256"),
                                             "retrieved_at_utc":retrieved.isoformat()})
            for code in (f["home"], f["away"]):
                for source in cg["teams"].get(code, {}).get("fallback_sources", []):
                    stamp=utc(source.get("captured_at_utc") or source.get("retrieved_at"))
                    if stamp>=start: raise ValueError("late fallback lineup evidence")
                    manifest.append({"url":source["url"], "sha256":source["sha256"],
                                     "retrieved_at_utc":stamp.isoformat(), "source_role":"experimental_personnel_fallback"})
            editor=cg.get("editorial_source")
            if editor and editor.get("sha256") and editor.get("url") and cg.get("feature_as_of_utc"):
                editorial_at=utc(editor.get("captured_at_utc") or cg["feature_as_of_utc"])
                if editorial_at>=start: raise ValueError("late editorial lineup capture")
                manifest.append({"url":editor["url"],"sha256":editor["sha256"],"retrieved_at_utc":editorial_at.isoformat()})
            for source in special.get("sources",[])+([special["cutoff_check_source"]] if special.get("cutoff_check_source") else []):
                stamp=source.get("retrieved_at_utc") or source.get("retrieved_at")
                if stamp:
                    if utc(stamp)>=start: raise ValueError("late special-team source")
                    manifest.append({"url":source.get("url"),"sha256":source.get("sha256"),"retrieved_at_utc":utc(stamp).isoformat()})
            for code in (f["home"],f["away"]):
                ref=(change_games.get(gid) or {}).get("teams",{}).get(code,{}).get("reference_source")
                if ref and ref.get("retrieved_at"):
                    if utc(ref["retrieved_at"])>=start: raise ValueError("late prior-lineup reference")
                    manifest.append({"url":ref.get("url"),"sha256":ref.get("sha256"),"retrieved_at_utc":utc(ref["retrieved_at"]).isoformat()})
            # In team-aggregate mode, incomplete PP/PK counts are an explicit
            # omission; the aggregate baseline does not consume those rates.
            goalie_sources=[]
            for code in (f["home"],f["away"]):
                for g in (goalie_games.get(gid) or {}).get("teams",{}).get(code,[]):
                    if g.get("status")=="observed":
                        meta=g.get("source",{}); stamp=utc(meta.get("retrieved_at", ""))
                        if stamp>=start: raise ValueError("post-start goalie statistics")
                        goalie_sources.append({"url":meta.get("url"),"sha256":meta.get("sha256"),"retrieved_at_utc":stamp.isoformat()})
            manifest+=goalie_sources
            for code in (f["home"],f["away"]):
                for goalie in sides[code].get("goalie_candidates",[]):
                    edge=goalie.get("edge_goalie_metrics") or {}
                    if edge.get("status")=="observed":
                        manifest.append({"url":edge["source_url"],"sha256":edge["source_sha256"],
                                         "retrieved_at_utc":edge["retrieved_at_utc"],
                                         "provider":"NHL EDGE","source_role":"goalie_5v5_save_percentage"})
            if any(utc(x["retrieved_at_utc"])>=start for x in manifest): raise ValueError("Post-start source")
            # Keep supplemental outcomes out of the separately validated OT history.
            if refresh_rivalry_history and (rivalry_source.get("refresh_status")!="complete" or any(utc(x["retrieved_at_utc"])>=start for x in rivalry_source.get("refresh_sources",[]))):
                division_rivalry=estimate_division_rivalry(f["home"],f["away"],cutoff_for_engine,[],rivalry_source)
                division_rivalry["reason"]="rivalry_refresh_incomplete_or_late"
            else:
                if refresh_rivalry_history:
                    manifest.extend(dict(x,provider="NHL",source_role="prior_regular_season_rivalry") for x in rivalry_source.get("refresh_sources",[]))
                division_rivalry=estimate_division_rivalry(f["home"],f["away"],cutoff_for_engine,rivalry_history,rivalry_source)
            ot = overtime(division_history, min(cutoff_for_engine, captured.date().isoformat()))
            ot["source_sha256"] = (division_history_source or {}).get("sha256")
            output.append({"ot_history":ot,"kind":"nhl_joint_match_inputs_v1","game_id":gid,"home":f["home"],"away":f["away"],"start_utc":f["start_utc"],"cutoff_exclusive":cutoff_for_engine,"captured_at_utc":captured.isoformat(),"poststart_reconstruction":False,"league_context":{"powerplay_goals_allowed_per_opportunity":league_pk_rate},"division_rivalry":division_rivalry,"teams":sides,"unknowns":unknown,"source_manifest":manifest})
        except (KeyError,TypeError,ValueError) as e:
            reason=str(e)[:240]
            category=blocker_category(reason)
            blocked.append({"game_id":gid,"home":f["home"],"away":f["away"],
                            "category":category,
                            "status":("Proyección capturada; faltan identidades" if category=="lineup_identity_partial" else
                                      "Fuente de alineaciones no disponible" if category=="lineup_source_missing" else
                                      "Proyección de alineación incompleta" if category=="lineup_not_confirmed" else
                                      "Escenario integrado pendiente"),
                            "reason":reason})
    return {"kind":"nhl_joint_match_input_batch_v321","date":cutoff,"season":season,"generated_at_utc":datetime.now(timezone.utc).isoformat(),"games":output,"blocked_games":blocked,"official":False,"calibrated":False,"odds_used":False,
            "shot_quality_history_661":{"status":(rivalry_source or {}).get("refresh_status","unavailable"),"source":rivalry_source,
                                        "rows":rivalry_history if refresh_rivalry_history and (rivalry_source or {}).get("refresh_status")=="complete" else []}}

def main():
    p=argparse.ArgumentParser()
    for key in ("report","context","changes","goalies","special-teams","output"):p.add_argument("--"+key,required=True)
    p.add_argument("--refresh-rivalry-history",action="store_true");p.add_argument("--cutoff",required=True);p.add_argument("--return-to-play");p.add_argument("--rotowire");p.add_argument("--schedule-context");p.add_argument("--goalie-edge");p.add_argument("--goalie-research");a=p.parse_args()
    def read(path):return json.loads(Path(path).read_text())
    return_data=read(a.return_to_play) if a.return_to_play else None
    rotowire_data=read(a.rotowire) if a.rotowire else None
    schedule_data=read(a.schedule_context) if a.schedule_context else None
    edge_data=read(a.goalie_edge) if a.goalie_edge else None
    result=build(read(a.report),read(a.context),read(a.changes),read(a.goalies),read(a.special_teams),a.cutoff,
                 return_to_play=return_data,rotowire=rotowire_data,schedule_context=schedule_data,goalie_edge=edge_data,goalie_research=read(a.goalie_research) if a.goalie_research and Path(a.goalie_research).exists() else None,refresh_rivalry_history=a.refresh_rivalry_history)
    out=Path(a.output);out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps({"inputs":len(result["games"]),"blocked":len(result["blocked_games"]),"calibrated":False}))
if __name__=="__main__":main()

