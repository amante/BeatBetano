"""Offline challenger for starter selection. Inputs must be frozen pregame.
No market inputs; no production weights are modified.
"""
import math
from datetime import datetime

def stamp(value):
    t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if t.tzinfo is None:
        raise ValueError("timezone required")
    return t

def predict(row, recent_weight=0.5, rest_weight=0.25):
    start = stamp(row["start_utc"])
    if stamp(row["captured_at_utc"]) >= start:
        raise ValueError("non-pregame snapshot")
    candidates = row["candidates"]
    ids = [str(c["player_id"]) for c in candidates]
    if not ids or len(ids) != len(set(ids)) or not row.get("candidate_pool_complete"):
        return None
    active = []
    for c in candidates:
        if stamp(c["observed_at_utc"]) >= start or stamp(c["observed_at_utc"]) > stamp(row["captured_at_utc"]):
            raise ValueError("future candidate evidence")
        if c["availability"] not in ("available", "out"):
            return None
        if c["availability"] == "available":
            active.append(c)
    if not active:
        return None
    confirmed = [c for c in active if c.get("provider_confirmed") is True]
    if len(confirmed) > 1:
        return None
    if confirmed:
        return {i: float(i == str(confirmed[0]["player_id"])) for i in ids}
    scores = {}
    for c in active:
        season, recent, rest = (c.get(k) for k in ("season_starts", "recent_starts", "rest_hours"))
        if any(type(x) not in (int,float) or not math.isfinite(x) or x < 0 for x in (season,recent,rest)):
            return None
        if recent > season or recent > 5:
            return None
        scores[str(c["player_id"])] = (season+1) ** (1-recent_weight) * (recent+1) ** recent_weight * math.exp(rest_weight*min(rest,96)/96)
    total = sum(scores.values())
    return {i:scores.get(i,0)/total for i in ids}

def evaluate(rows):
    """Paired chronological evaluation of fixed baseline and challenger.
    No parameter fitting; labels must be supplied separately from snapshots.
    """
    sums = {k: {"brier":0., "log_loss":0.} for k in ("baseline","challenger")}
    n = 0
    seen = set()
    for row in sorted(rows,key=lambda r:stamp(r["start_utc"])):
        key = (row["game_id"],row["team"])
        if key in seen:
            raise ValueError("duplicate game/team")
        seen.add(key)
        if stamp(row["label_observed_at_utc"]) <= stamp(row["start_utc"]):
            raise ValueError("label must be postgame")
        base = predict(row,0,0)
        alt = predict(row)
        if base is None or alt is None:
            continue
        actual = str(row["actual_starter_id"])
        # A missing actual starter is a coverage failure, not a successful prediction.
        if actual not in base:
            continue
        n += 1
        for name,p in (("baseline",base),("challenger",alt)):
            sums[name]["brier"] += sum((v-float(i==actual))**2 for i,v in p.items())
            sums[name]["log_loss"] -= math.log(max(p[actual],1e-15))
    return {"eligible":n,"total":len(rows),"excluded":len(rows)-n,
            "metrics":{k:{m:v/n if n else None for m,v in x.items()} for k,x in sums.items()},
            "calibrated":False,"official":False}
