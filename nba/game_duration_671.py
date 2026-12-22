"""Recover regulation or overtime duration from completed ESPN evidence.

ESPN summary headers may omit status.period. Recover from matching period
linescores or the explicit end-game play, never from the word Final alone.
Disagreement leaves duration missing rather than silently assuming 48 minutes.
"""
import re
from team_efficiency_668 import duration_minutes


def integer(value):
    if type(value) is int and value>=0:
        return value
    if isinstance(value,str) and re.fullmatch(r"[0-9]+",value):
        return int(value)
    if type(value) is float and value>=0 and value.is_integer():
        return int(value)
    return None


def linescore_periods(comp, finals):
    scores={}
    for c in comp.get("competitors",[]):
        side=c.get("homeAway")
        if side not in ("home","away") or side in scores:
            return None
        lines=c.get("linescores")
        if not isinstance(lines,list):
            return None
        points=[integer(x.get("value",x.get("displayValue"))) if isinstance(x,dict) else integer(x) for x in lines]
        if any(p is None for p in points) or sum(points)!=finals[side] or integer(c.get("score"))!=finals[side]:
            return None
        # When explicit period ordinals exist, they must be contiguous.
        for i,line in enumerate(lines,1):
            if isinstance(line,dict) and "period" in line and integer(line["period"])!=i:
                return None
        scores[side]=points
    if set(scores)!={"home","away"} or len(scores["home"])!=len(scores["away"]):
        return None
    count=len(scores["home"])
    if duration_minutes(count) is None:
        return None
    # Each completed regulation/OT period before the last overtime must tie.
    if any(sum(scores["home"][:i])!=sum(scores["away"][:i]) for i in range(4,count)):
        return None
    return count


def play_periods(plays, finals):
    if not isinstance(plays,list) or not plays:
        return None
    periods=set()
    end=[]
    for play in plays:
        if not isinstance(play,dict):
            return None
        period=play.get("period")
        p=integer(period.get("number")) if isinstance(period,dict) else integer(period)
        if p is None or not 1<=p<=12:
            return None
        periods.add(p)
        kind=play.get("type") or {}
        if not isinstance(kind,dict):
            continue
        if str(kind.get("id"))=="402" or str(kind.get("text","")).strip().lower()=="end game":
            clock=play.get("clock")
            value=clock.get("displayValue") if isinstance(clock,dict) else clock
            if str(value) not in ("0","0.0","0.00","0:00","00:00","PT0S","PT0.0S"):
                return None
            if (integer(play.get("homeScore")),integer(play.get("awayScore")))!=(finals["home"],finals["away"]):
                return None
            end.append(p)
    if not end or len(set(end))!=1:
        return None
    count=end[0]
    if duration_minutes(count) is None or periods!=set(range(1,count+1)):
        return None
    return count


def resolve(comp,payload,finals):
    if comp.get("status",{}).get("type",{}).get("completed") is not True:
        return None,"not_final"
    if (set(finals)!={"home","away"} or any(integer(x) is None for x in finals.values())
        or finals["home"]==finals["away"]):
        return None,"invalid_final_score"
    for row in comp.get("competitors",[]):
        side=row.get("homeAway")
        if side in finals and integer(row.get("score"))!=integer(finals[side]):
            return None,"header_boxscore_conflict"
    candidates={}
    header=integer(comp.get("status",{}).get("period"))
    if duration_minutes(header) is not None:
        candidates["espn_final_status_period"]=header
    lines=linescore_periods(comp,finals)
    if lines is not None:
        candidates["espn_reconciled_linescores"]=lines
    path=play_periods(payload.get("plays"),finals)
    if path is not None:
        candidates["espn_reconciled_end_game_play"]=path
    if not candidates:
        return None,"missing_verified_period"
    if len(set(candidates.values()))!=1:
        return None,"conflicting_period_evidence"
    return duration_minutes(next(iter(candidates.values()))),"+".join(candidates)
