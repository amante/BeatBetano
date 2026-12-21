"""Research-only strength-state shrinkage and date-blocked shot diagnostics.

The 657 recent-window comparison remains unchanged. This candidate uses
disjoint recent and older season counts, not a second copy of recent shots.
No odds, fitted ML calibration or automatic promotion.
"""
import math
from collections import defaultdict
from nhl.goalie_strength_state_657 import GROUPS, STATES, empty, add

PRIOR_SHOTS = 40
OLDER_WEIGHT = 0.5
GRID = (20, 40, 80)
RECENT_GAMES = 12


def estimate(recent, older, reference, prior_shots=PRIOR_SHOTS):
    """Return smoothed goal probability and exposure, or None without reference."""
    n = recent["shots"] + OLDER_WEIGHT * older["shots"]
    k = recent["goals"] + OLDER_WEIGHT * older["goals"]
    if not reference["shots"] or not 0 < reference["goals"] < reference["shots"]:
        return None
    rate = reference["goals"] / reference["shots"]
    return {"goal_rate": (k + prior_shots * rate) / (n + prior_shots),
            "reference_rate": rate, "effective_shots": n,
            "data_weight": n / (n + prior_shots), "prior_shots": prior_shots,
            "recent_shots": recent["shots"], "older_shots": older["shots"]}


def factors(profile, season):
    if not profile or not season or profile.get("status") != "observed" or season.get("status") != "observed":
        return {}
    if not set(profile["game_ids"]).issubset(season["game_ids"]):
        return {}
    output = {}
    for phase, states in GROUPS.items():
        rows = []
        for state in states:
            r, s, t = profile["states"][state], season["states"][state], season["team_reference_states"][state]
            older = {k: s[k] - r[k] for k in ("shots", "goals")}
            if not 0 <= older["goals"] <= older["shots"]:
                return {}
            e = estimate(r, older, t)
            if e is None:
                continue  # no identifiable relative rate
            rows.append({"state": state, **e, "candidate_save_pct": 1-e["goal_rate"],
                         "reference_shots": t["shots"], "reference_goals": t["goals"],
                         "candidate_expected_goals_at_reference_exposure": t["shots"]*e["goal_rate"]})
        den = sum(x["reference_goals"] for x in rows)
        num = sum(x["candidate_expected_goals_at_reference_exposure"] for x in rows)
        output[phase] = {"factor": num/den if den and any(x["effective_shots"] > 0 for x in rows) else None,
                         "states": rows}
    return output


def reliability_shadow(scoring, goalie):
    rates = scoring.get("expected_goals_by_strength")
    old = scoring.get("components", {}).get("goalie_matchup_factor")
    audits = factors(goalie.get("strength_state"), goalie.get("strength_season_658"))
    if not rates or not isinstance(old, (int, float)) or old <= 0:
        return None
    adjusted = dict(rates)
    for phase, audit in audits.items():
        if audit["factor"] is not None:
            adjusted[phase] = rates[phase] / old * audit["factor"]
    if not any(row["factor"] is not None for row in audits.values()):
        return None
    total = sum(adjusted.values())
    if not math.isfinite(total) or not 0 < total < 10:
        return None
    return {"expected_goals": total, "expected_goals_by_strength": adjusted,
            "components": dict(scoring["components"]), "strength_factors": audits}


def _sum(rows):
    out = empty()
    for row in rows:
        add(out, row["states"])
    return out


def walk_forward(rows):
    """Selected current-candidate cohort, not independent-season ML validation.

    One goalie/game row, strict date blocks. Score same supported shots across
    team reference, raw last 12 and fixed shrinkage grid. No future date enters
    forecasts and no parameter is selected for the production shadow.
    """
    unique = {}
    for row in rows:
        key = (row["player_id"], row["game_id"])
        if key in unique and unique[key] != row:
            raise ValueError("conflicting duplicate goalie game")
        unique[key] = row
    days = defaultdict(list)
    for row in unique.values():
        days[row["date"]].append(row)
    history = []
    stats = defaultdict(lambda: {"shots": 0, "goals": 0, "brier_sum": 0., "log_loss_sum": 0., "bins": defaultdict(lambda: [0, 0., 0])})
    scored_dates = set()
    for day in sorted(days):
        for row in days[day]:
            personal = [r for r in history if r["player_id"] == row["player_id"] and r["season"] == row["season"]]
            recent = _sum(personal[-RECENT_GAMES:])
            older = _sum(personal[:-RECENT_GAMES])
            team = _sum(r for r in history if r["team"] == row["team"] and r["season"] == row["season"])
            for state in STATES:
                if state == "other":
                    continue
                actual = row["states"][state]
                n, k = actual["shots"], actual["goals"]
                if not n or not recent[state]["shots"]:
                    continue
                estimates = {a: estimate(recent[state], older[state], team[state], a) for a in GRID}
                if estimates[PRIOR_SHOTS] is None:
                    continue
                probabilities = {"team_reference": estimates[PRIOR_SHOTS]["reference_rate"],
                                 "raw_recent": recent[state]["goals"]/recent[state]["shots"],
                                 **{f"shrink_{a}": e["goal_rate"] for a,e in estimates.items()}}
                scored_dates.add(day)
                for name, p in probabilities.items():
                    q = min(1-1e-6, max(1e-6,p))
                    for segment in ("all", state, *(phase for phase, members in GROUPS.items() if state in members)):
                        s = stats[(segment, name)]
                        s["shots"] += n
                        s["goals"] += k
                        s["brier_sum"] += k*(1-p)**2+(n-k)*p*p
                        s["log_loss_sum"] -= k*math.log(q)+(n-k)*math.log(1-q)
                        b = s["bins"][min(9,int(p*10))]
                        b[0] += n
                        b[1] += n*p
                        b[2] += k
        history.extend(sorted(days[day], key=lambda r: r["game_id"]))
    results = {}
    for (segment,name),s in stats.items():
        n = s["shots"]
        results.setdefault(segment,{})[name] = {
            "shots": n, "goals": s["goals"], "brier": s["brier_sum"]/n,
            "log_loss": s["log_loss_sum"]/n,
            "reliability": [{"bin": i, "shots": b[0], "mean_prediction": b[1]/b[0],
                             "observed_goal_rate": b[2]/b[0]} for i,b in sorted(s["bins"].items())]}
    return {"kind": "nhl_goalie_strength_shot_walkforward_658",
            "status": "diagnostic" if scored_dates else "insufficient_history",
            "distinct_goalie_games": len(unique), "scored_dates": len(scored_dates),
            "first_date": min(days, default=None), "last_date": max(days, default=None),
            "fixed_prior_shots": PRIOR_SHOTS, "older_weight": OLDER_WEIGHT,
            "results": results, "official": False, "calibrated": False, "odds_used": False,
            "limitations": "Current eligible candidate cohort; historical selection bias, shot-level diagnostics only. Same-day labels excluded; no independent-season or ML/RT validation."}
