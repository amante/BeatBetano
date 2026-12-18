"""NHL research only. Replay regulation outcomes and paired OT/rivalry ablations."""
import json
import math
from collections import Counter, defaultdict
from datetime import date
from itertools import groupby
from pathlib import Path

from nhl.division_rivalry import estimate, load_history
from nhl.goal_process import calculate


def overtime(rows, cutoff):
    """League home rate conditional on a regulation draw. Exclude same-day labels."""
    seen = set()
    wins = 0
    for r in rows:
        if (r.get("data_class") != "POSTGAME_LABELS_NOT_PREGAME_FEATURES"
                or r.get("rt_result") != "draw" or r.get("ml_winner") not in ("home", "away")
                or not r.get("game_id") or str(r["game_id"])[4:6] != "02"):
            continue
        try:
            day = date.fromisoformat(r["date"])
            if day >= date.fromisoformat(cutoff) or int(r["rt_home_goals"]) != int(r["rt_away_goals"]):
                continue
        except (ValueError, KeyError, TypeError):
            continue
        if r["game_id"] in seen:
            raise ValueError("Duplicate overtime label")
        seen.add(r["game_id"])
        wins += r["ml_winner"] == "home"
    return dict(cutoff_exclusive=cutoff, games=len(seen), home_wins=wins,
                home= wins / len(seen) if seen else .5)


def check(m):
    rt, ml = m["regulation"], m["illustrative_ml"]
    first, lead = m["first_to_three_goal_lead"], m["three_goal_lead"]
    dual, strong = m["double_chance_regulation"], m["strong_win_regulation"]
    eps = 2e-5
    for group in (rt, ml, first, lead, dual, strong):
        if not all(0 <= x <= 1 for x in group.values()):
            raise ValueError("Invalid market probability")
    if abs(sum(rt.values())-1) > eps or abs(sum(ml.values())-1) > eps or sum(first.values()) > 1+eps:
        raise ValueError("Invalid probability mass")
    for s in ("home", "away"):
        if (not rt[s]-eps <= ml[s] <= dual[s]+eps or abs(dual[s]-rt[s]-rt["draw"]) > eps
                or strong[s] > rt[s]+eps or first[s] > lead[s]+eps or lead[s] > sum(first.values())+eps):
            raise ValueError("Inconsistent regulation, ML or lead outcomes")


def replay(rows):
    """Expanding team scoring means. Evaluate every variant on identical eligible games."""
    totals = defaultdict(Counter)
    history, scores, seen = [], defaultdict(lambda: defaultdict(list)), set()
    for day, batch in groupby(sorted(rows, key=lambda r: r["date"]), key=lambda r: r["date"]):
        batch = list(batch)
        ot = overtime(history, day)["home"]
        for r in batch:
            gid = r["game_id"]
            if gid in seen or r["data_class"] != "POSTGAME_LABELS_NOT_PREGAME_FEATURES":
                raise ValueError("Invalid or duplicate label")
            seen.add(gid)
            h, a = r["home"], r["away"]
            def rate(x, y):
                return (x["gf"]/x["n"] + y["ga"]/y["n"])/2
            if not totals[h]["n"] or not totals[a]["n"]:
                continue
            x, y = rate(totals[h], totals[a]), rate(totals[a], totals[h])
            delta = estimate(h, a, day, history).get("expected_goal_differential_delta") or 0
            if not all(0 < z < 10 for z in (x,y,x+delta/2,y-delta/2)):
                continue
            base = calculate(x, y)
            adjusted = calculate(x+delta/2, y-delta/2) if delta else base
            for name, m, q in (("base",base,.5), ("ot",base,ot), ("rivalry",adjusted,.5),
                               ("both",adjusted,ot)):
                check(m)
                out = scores[gid[:4], name]
                rt = m["regulation"]
                out["ml"].append((rt["home"]+rt["draw"]*q, r["ml_winner"]=="home"))
                for side in ("home","away"):
                    out["rt_"+side].append((rt[side],r["rt_result"]==side))
                    out["dual_"+side].append((m["double_chance_regulation"][side],r["rt_result"] in (side,"draw")))
                    out["lead_"+side].append((m["three_goal_lead"][side],r[side+"_reached_plus3"]=="True"))
                    out["first_"+side].append((m["first_to_three_goal_lead"][side],r["first_to_plus3"]==side))
                    margin = int(r["rt_home_goals"])-int(r["rt_away_goals"])
                    out["strong_"+side].append((m["strong_win_regulation"][side],(margin if side=="home" else -margin)>=2))
                out["draw"].append((rt["draw"], r["rt_result"]=="draw"))
        for r in batch:
            x,y = int(r["rt_home_goals"]),int(r["rt_away_goals"])
            totals[r["home"]].update(n=1,gf=x,ga=y)
            totals[r["away"]].update(n=1,gf=y,ga=x)
        history.extend(batch)

    def metrics(pairs):
        n = len(pairs)
        return dict(n=n, brier=sum((p-y)**2 for p,y in pairs)/n,
                    log_loss=-sum(math.log(max(1e-15,p if y else 1-p)) for p,y in pairs)/n,
                    reliability=[(len(b),sum(p for p,y in b)/len(b),sum(y for p,y in b)/len(b))
                                 for _,g in groupby(sorted(pairs),lambda t:min(9,int(t[0]*10)))
                                 if (b:=list(g))])
    return {f"{season}_{variant}":{key:metrics(v) for key,v in data.items()}
            for (season,variant),data in scores.items()}


if __name__ == "__main__":
    path = Path(__file__).resolve().parents[1]/"reports/nhl/goalie-candidate-2026-11-02/evidence/labels.csv"
    rows, source = load_history(path)
    print(json.dumps(dict(source=source, results=replay(rows)), allow_nan=False))


def form_split(saves, shots, recent):
    """Pool disjoint windows by actual shots. Season already includes the latest five."""
    if not isinstance(recent, dict):
        return None
    n, k = recent.get("shots_against"), recent.get("saves")
    if not all(type(x) in (int, float) and math.isfinite(x) for x in (n,k)):
        return None
    if not (0 < n <= shots and 0 <= k <= n and 0 <= saves-k <= shots-n):
        return None
    return dict(recent_sv=k/n, previous_sv=(saves-k)/(shots-n) if shots>n else None,
                recent_weight=n/shots, pooled_sv=saves/shots)


def audit_scenario(markets, history, cutoff, **variants):
    """Unpromoted historical OT alternative, separate from the existing rest model."""
    rt = markets["regulation"]
    result = dict(official=False, calibrated=False, delta_pp={}, ot=None)
    for name, alternative in variants.items():
        check(alternative)
        result["delta_pp"][name] = {
            key: {s:100*(markets[key][s]-p) for s,p in alternative[key].items()}
            for key in ("illustrative_ml", "regulation", "strong_win_regulation",
                        "double_chance_regulation", "three_goal_lead", "first_to_three_goal_lead")}
    if history and history.get("games") and history.get("source_sha256"):
        if date.fromisoformat(history["cutoff_exclusive"]) > date.fromisoformat(cutoff):
            raise ValueError("Future overtime inputs")
        wins, n = history["home_wins"], history["games"]
        if type(n) is not int or type(wins) is not int or not 0 <= wins <= n or n <= 0:
            raise ValueError("Invalid OT counts")
        q = wins/n
        p = rt["home"] + rt["draw"]*q
        result["ot"] = dict(history, home=q, ml_home=p, ml_away=1-p,
                            delta_vs_even_pp=100*rt["draw"]*(q-.5))
    return result
