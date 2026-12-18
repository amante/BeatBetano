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

def player_key(value):
    if type(value) not in (int, str) or not str(value).isascii() or not str(value).isdigit() or int(value) <= 0:
        raise ValueError("positive NHL player ID required")
    return str(int(value))


def predict(row, recent_weight=0.5, rest_weight=0.25):
    start = stamp(row["start_utc"])
    if stamp(row["captured_at_utc"]) >= start:
        raise ValueError("non-pregame snapshot")
    candidates = row["candidates"]
    ids = [player_key(c["player_id"]) for c in candidates]
    if not ids or len(ids) != len(set(ids)) or row.get("candidate_pool_complete") is not True:
        return None
    active = []
    for c in candidates:
        if stamp(c["observed_at_utc"]) >= start or stamp(c["observed_at_utc"]) > stamp(row["captured_at_utc"]):
            raise ValueError("future candidate evidence")
        if c["availability"] not in ("available", "out"):
            return None
        if type(c.get("provider_confirmed", False)) is not bool:
            return None
        if c.get("provider_confirmed") and c["availability"] == "out":
            return None
        if c["availability"] == "available":
            active.append(c)
    if not active:
        return None
    confirmed = [c for c in active if c.get("provider_confirmed") is True]
    if len(confirmed) > 1:
        return None
    if confirmed:
        return {i: float(i == player_key(confirmed[0]["player_id"])) for i in ids}
    return rotation_distribution(active, ids, recent_weight, rest_weight)


def rotation_distribution(active, ids, recent_weight=0.5, rest_weight=0.25):
    """Shared fixed heuristic for validated inputs and retrospective replay."""
    scores = {}
    for c in active:
        season, recent, rest = (c.get(k) for k in ("season_starts", "recent_starts", "rest_hours"))
        if any(type(x) not in (int,float) or not math.isfinite(x) or x < 0 for x in (season,recent,rest)):
            return None
        if recent > season or recent > 5:
            return None
        scores[player_key(c["player_id"])] = (season+1) ** (1-recent_weight) * (recent+1) ** recent_weight * math.exp(rest_weight*min(rest,96)/96)
    total = sum(scores.values())
    return {i:scores.get(i,0)/total for i in ids}

def summarize(pairs):
    """Multiclass Brier (sum), clipped log loss and top-choice reliability."""
    metrics = {}
    for name in ("baseline", "challenger"):
        brier = loss = 0.0
        bins = {}
        for pair in pairs:
            p, actual = pair[name], pair["actual"]
            # Unlisted starters form an implicit other class with zero mass.
            brier += sum((v - (i == actual)) ** 2 for i, v in p.items()) + (actual not in p)
            loss -= math.log(max(p.get(actual, 0), 1e-15))
            top = min(p, key=lambda i: (-p[i], int(i)))
            bucket = bins.setdefault(min(int(p[top] * 10), 9), [0, 0.0, 0])
            bucket[0] += 1
            bucket[1] += p[top]
            bucket[2] += top == actual
        n = len(pairs)
        metrics[name] = {
            "brier": brier / n if n else None,
            "log_loss": loss / n if n else None,
            "reliability": [
                {"lower": k / 10, "n": count, "confidence": conf / count, "accuracy": hits / count}
                for k, (count, conf, hits) in sorted(bins.items())
            ],
        }
    return {"eligible": len(pairs), "metrics": metrics,
            "missing_starter": sum(x["actual"] not in x["baseline"] for x in pairs)}


def evaluate(rows):
    """Fixed paired forecasts. Eligibility depends only on pregame inputs."""
    pairs = []
    seen = set()
    groups = {"confirmed": [], "unconfirmed": []}
    seasons = {}
    for row in sorted(rows, key=lambda r: stamp(r["start_utc"])):
        key = (str(row["game_id"]), row["team"].strip().upper())
        if key in seen:
            raise ValueError("duplicate game/team")
        seen.add(key)
        if stamp(row["label_observed_at_utc"]) <= stamp(row["start_utc"]):
            raise ValueError("label must follow puck drop")
        base = predict(row, 0, 0)
        alt = predict(row)
        if base is None or alt is None:
            continue
        pair = {"baseline": base, "challenger": alt, "actual": player_key(row["actual_starter_id"])}
        pairs.append(pair)
        confirmed = any(c.get("provider_confirmed") for c in row["candidates"])
        groups["confirmed" if confirmed else "unconfirmed"].append(pair)
        seasons.setdefault(str(row.get("season") or "unknown"), []).append(pair)
    return {
        **summarize(pairs), "total": len(seen), "excluded": len(seen) - len(pairs),
        "by_confirmation": {k: summarize(v) for k, v in groups.items()},
        "by_season": {k: summarize(v) for k, v in seasons.items()},
        "calibrated": False, "official": False,
    }
