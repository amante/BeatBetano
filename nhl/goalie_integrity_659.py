"""Pregame same-strength goalie candidate, with independently audited exposure.

The reference is the reconciled club candidate cohort, not full league xG.
Previous-season EDGE is separate and attenuated. Missing features are neutral
in this experimental comparison, preserving all pre-existing variants.
"""
import argparse
import json
import math
import re
from pathlib import Path
from nhl.goalie_strength_state_657 import STATES, GROUPS, empty, add, eligible
from nhl.goalie_edge_experimental_638 import index_capture
from nhl.pulso_goalie_edge_280 import season_5v5_metrics
from nhl.pulso_pregame_v7 import parse_utc

PRIOR = 80
OLDER = .5
PREVIOUS_WEIGHT = .25
PREVIOUS_CAP = 80  # effective shots, research-only


def supplemental_scenarios(report, scenarios, context):
    """Capture only newly identified roster candidates after line reconciliation."""
    asof = parse_utc(report["generated_at_utc"])
    observed = parse_utc(context["as_of_utc"])
    if context.get("kind") != "nhl_pregame_player_evidence_v1" or observed < asof:
        raise ValueError("untrusted supplemental context")
    original = {str(g["game_id"]): g for g in scenarios["games"]}
    sides = {str(g["game_id"]): g for g in context["games"]}
    out = []
    for f in report["games"]:
        gid = str(f["game_id"])
        game = original[gid]
        start = parse_utc(f["start_utc"])
        ctx = sides.get(gid, {})
        candidates = {}
        for code in (f["home"], f["away"]):
            seen = {c["player_id"] for c in game["goalie_candidates"][code]}
            result = []
            if observed < start and (ctx.get("home"), ctx.get("away"), ctx.get("start_utc")) == (f["home"], f["away"], f["start_utc"]):
                for c in ctx["teams"][code].get("supplemental_goalie_candidates", []):
                    pid = c.get("player_id")
                    if type(pid) is int and pid > 0 and pid not in seen and c.get("name"):
                        seen.add(pid)
                        result.append({"player_id":pid,"name":c["name"],"status":"projected","source":c.get("personnel_source","reconciled personnel")})
            candidates[code] = result
        out.append({"game_id":gid,"home":f["home"],"away":f["away"],"goalie_candidates":candidates})
    return {**scenarios,"games":out}


def prior_edge(capture, pid, asof, start):
    """Exact previous completed-season fields with a dated source certificate."""
    if not capture:
        return None
    current = capture.get("season","")
    if not re.fullmatch(r"\d{8}",current):
        return None
    y = int(current[:4])
    prior = f"{y-1}{y}"
    for p in capture.get("profiles",[]):
        if p.get("player_id") != pid or p.get("prior_completed_season") != prior:
            continue
        e = p.get("endpoints",{}).get("prior_season",{}).get("five_on_five",{})
        m = e.get("metadata",{})
        try:
            stamp = parse_utc(m["retrieved_at_utc"])
            if (e.get("status") != "observed" or e.get("season") != prior or not asof <= stamp < start
                or m.get("http_status") != 200 or m.get("url") != f"https://api-web.nhle.com/v1/edge/goalie-5v5-detail/{pid}/{prior}/2"
                or not re.fullmatch(r"[a-f0-9]{64}",m.get("sha256",""))):
                continue
            v = season_5v5_metrics(e.get("numeric_fields",{}))
            if v["shots_5v5"] and v["save_pct_5v5"] is not None:
                return {"season":prior,"shots":v["shots_5v5"],"save_pct":v["save_pct_5v5"],"source":m}
        except (KeyError,TypeError,ValueError):
            continue
    return None


def fixture_evidence(report, captures, edges, fixture):
    """Join independently attested profiles and replay rows by fixture and goalie."""
    asof = parse_utc(report["generated_at_utc"])
    start = parse_utc(fixture["start_utc"])
    gid = str(fixture["game_id"])
    found = {}
    rows = {}
    evidence_sources = {}
    for cap in captures:
        if not cap or cap.get("as_of_utc") != report["generated_at_utc"] or cap.get("odds_used") is not False:
            continue
        for g in cap["games"]:
            if str(g["game_id"]) != gid or (g["home"],g["away"]) != (fixture["home"],fixture["away"]):
                continue
            for team, candidates in g["teams"].items():
                for c in candidates:
                    pid = c["player_id"]
                    r,s = c.get("strength_state"),c.get("strength_season_658")
                    if eligible(r,pid,team,asof,start) and eligible(s,pid,team,asof,start) and set(r["game_ids"]) <= set(s["game_ids"]):
                        selected = {}
                        for v in cap.get("strength_reliability_replay_rows",[]):
                            if v["player_id"] == pid and v["game_id"] in s["game_ids"] and v["date"] < asof.date().isoformat():
                                selected[v["game_id"]] = v
                        totals,recent_totals = empty(),empty()
                        try:
                            for v in selected.values():
                                if set(v["states"])!=set(STATES) or any(type(c["shots"]) is not int or type(c["goals"]) is not int or not 0<=c["goals"]<=c["shots"] for c in v["states"].values()):
                                    raise ValueError("invalid per-game counts")
                                add(totals,v["states"])
                                if v["game_id"] in r["game_ids"]:add(recent_totals,v["states"])
                        except (KeyError,TypeError,ValueError):
                            continue
                        if set(selected) != set(s["game_ids"]) or totals != s["states"] or recent_totals != r["states"]:
                            continue
                        found[(team,pid)] = (r,s)
                        for source in s["sources"]:
                            evidence_sources[source["game_id"]]=source
                        for v in selected.values():
                            key=(pid,v["game_id"])
                            if key in rows and rows[key]!=v:
                                raise ValueError("conflicting goalie game evidence")
                            rows[key] = v
    edge_indexes = [index_capture(report,e) for e in edges if e]
    result = {}
    for (team,pid),(r,s) in found.items():
        club, peers, cohort = empty(),empty(),empty()
        for v in rows.values():
            if v["player_id"] != pid:
                add(cohort,v["states"])
            if v["team"] == team:
                add(club,v["states"])
                if v["player_id"] != pid:
                    add(peers,v["states"])
        edge = next((idx[(gid,team,pid)] for idx in edge_indexes if idx.get((gid,team,pid),{}).get("status")=="observed"),{})
        prior = next((v for e in edges if (v:=prior_edge(e,pid,asof,start))),None)
        result[(team,pid)] = {"status":"observed","recent":r["states"],"season":s["states"],
             "club":club,"peers":peers,"cohort":cohort,"prior_edge":prior,"sources":list(evidence_sources.values()),
             "reconciliation":{"edge_shots_5v5":edge.get("shots_5v5"),"pbp_shots_5v5":s["states"]["5v5"]["shots"],
                 "edge_minus_pbp":edge["shots_5v5"]-s["states"]["5v5"]["shots"] if edge else None,
                 "edge_source":edge or None,"requested_games":s["requested_games"],"reconciled_games":s["reconciled_games"],
                 "game_ids":s["game_ids"],"pbp_by_game":[{"game_id":v["game_id"],"date":v["date"],"team":v["team"],"shots_5v5":v["states"]["5v5"]["shots"],"goals_5v5":v["states"]["5v5"]["goals"]} for v in rows.values() if v["player_id"]==pid and v["game_id"] in s["game_ids"]]}}
    return result


def state_rate(e,state):
    r,s,club,peers,cohort=(e[k][state] for k in ("recent","season","club","peers","cohort"))
    n0,k0=s["shots"]-r["shots"],s["goals"]-r["goals"]
    if not 0<=k0<=n0 or not club["shots"] or not 0<cohort["goals"]<cohort["shots"]:
        return None
    q=cohort["goals"]/cohort["shots"]
    ref=(club["goals"]+PRIOR*q)/(club["shots"]+PRIOR)
    prior=(peers["goals"]+PRIOR*q)/(peers["shots"]+PRIOR)
    n,k=r["shots"]+OLDER*n0,r["goals"]+OLDER*k0
    past=e.get("prior_edge") if state=="5v5" else None
    old=min(PREVIOUS_CAP,PREVIOUS_WEIGHT*past["shots"]) if past else 0
    if past:
        k+=old*(1-past["save_pct"])
    if not n+old:
        return None
    p=(k+PRIOR*prior)/(n+old+PRIOR)
    return {"state":state,"factor":p/ref,"goal_rate":p,"reference_rate":ref,"prior_rate":prior,
            "recent_shots":r["shots"],"older_shots":n0,"previous_season_effective_shots":old,
            "data_weight":(n+old)/(n+old+PRIOR),"reference_shots":club["shots"],
            "peer_shots":peers["shots"],"cohort_shots":cohort["shots"]}


def shadow(scoring,goalie):
    e=goalie.get("goalie_integrity_659") or {}
    components=scoring["components"]
    rates=scoring.get("expected_goals_by_strength")
    if not rates:
        old=components.get("opponent_goalie_factor")
        if not old or old<=0:return None
        return {"expected_goals":scoring["expected_goals"]/old,"expected_goals_by_strength":None,
                "components":dict(components),"strength_factors":{},"coverage":"aggregate_neutral"}
    old=components["goalie_matchup_factor"]
    ev=components.get("goalie_edge_5v5",{}).get("ev_goalie_factor",old)
    if old<=0 or ev<=0:return None
    audits={}
    adjusted={}
    for phase,states in {"EV":("5v5",),**GROUPS}.items():
        rows=[v for st in states if e and (v:=state_rate(e,st))]
        den=sum(v["reference_shots"]*v["reference_rate"] for v in rows)
        factor=sum(v["reference_shots"]*v["goal_rate"] for v in rows)/den if den else 1.
        audits[phase]={"factor":factor,"states":rows,"status":"estimated" if rows else "neutral_missing"}
        adjusted[phase]=rates[phase]/(ev if phase=="EV" else old)*factor
    total=sum(adjusted.values())
    if not math.isfinite(total) or not 0<total<10:return None
    return {"expected_goals":total,"expected_goals_by_strength":adjusted,"components":dict(components),
            "strength_factors":audits,"coverage":"state_estimates" if any(x["states"] for x in audits.values()) else "neutral_missing"}



def walk_forward(rows):
    """Paired shot-level diagnostic, strict date blocks, previous EDGE omitted.
    Current candidate sample only; cannot certify ML/RT or choose parameters.
    """
    from collections import defaultdict
    unique={}
    for row in rows:
        key=(row["player_id"],row["game_id"])
        if key in unique and unique[key]!=row:
            raise ValueError("conflicting replay row")
        unique[key]=row
    dates=defaultdict(list)
    for row in unique.values():dates[row["date"]].append(row)
    hist=[]
    stats=defaultdict(lambda: [0,0.,0.])
    for day in sorted(dates):
        for row in dates[day]:
            prior=[v for v in hist if v["season"]==row["season"]]
            mine=[v for v in prior if v["player_id"]==row["player_id"]]
            def total(items):
                out=empty()
                for v in items:add(out,v["states"])
                return out
            e={"recent":total(mine[-12:]),"season":total(mine),
               "club":total(v for v in prior if v["team"]==row["team"]),
               "peers":total(v for v in prior if v["team"]==row["team"] and v["player_id"]!=row["player_id"]),
               "cohort":total(v for v in prior if v["player_id"]!=row["player_id"])}
            for st in ("5v5",*GROUPS["PP"],*GROUPS["SH"]):
                n,k=row["states"][st]["shots"],row["states"][st]["goals"]
                a=state_rate(e,st)
                if not n or not a or not e["recent"][st]["shots"]:continue
                for name,p in (("raw_recent",e["recent"][st]["goals"]/e["recent"][st]["shots"]),("reference",a["reference_rate"]),("shrink_659",a["goal_rate"])):
                    for segment in ("all",st):
                        t=stats[(segment,name)];t[0]+=n;t[1]+=k*(1-p)**2+(n-k)*p*p
                        q=max(1e-6,min(1-1e-6,p));t[2]-=k*math.log(q)+(n-k)*math.log(1-q)
        hist.extend(sorted(dates[day],key=lambda v:v["game_id"]))
    return {"status":"diagnostic" if stats else "insufficient_history","prior_edge_included":False,
            "cohort":"current candidates; prior dates only; no ML/RT validation",
            "results":{st:{name:{"shots":n,"brier":b/n,"log_loss":ll/n} for (segment,name),(n,b,ll) in stats.items() if segment==st} for st in {k[0] for k in stats}}}

def main():
    from nhl.pulso_goalie_candidates_260 import collect, fetch_strength
    from nhl.pulso_goalie_edge_280 import capture
    p=argparse.ArgumentParser()
    for key in ("report","scenarios","context","out"):p.add_argument("--"+key,required=True)
    args=p.parse_args()
    def read(path):return json.loads(Path(path).read_text())
    report=read(args.report)
    scenarios=supplemental_scenarios(report,read(args.scenarios),read(args.context))
    h=collect(scenarios,report,strength_fetcher=fetch_strength)
    e=capture(report,scenarios)
    Path(args.out).write_text(json.dumps({"history":h,"edge":e},indent=2))
    print(json.dumps({"supplemental_candidates":h["distinct_candidate_ids"],"observed":h["observed_candidates"],"edge":e["candidate_goalies"]}))

if __name__=="__main__":main()
