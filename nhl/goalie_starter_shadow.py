"""Experimental starter-share diagnostics; never modifies production weights."""
import math

def candidate_distribution(candidates, team_games, confirmed_id=None):
    ids = [c.get("player_id") for c in candidates]
    counts = [c.get("games_started_before_cutoff") for c in candidates]
    result = {"experimental": True, "calibrated": False, "weights": None,
              "coverage": None, "status": "unavailable"}
    if not ids or any(type(i) is not int for i in ids) or len(set(ids)) != len(ids):
        return result
    if confirmed_id in ids:
        return dict(result, status="provider_confirmed", weights={str(i): float(i == confirmed_id) for i in ids})
    if type(team_games) not in (int, float) or not math.isfinite(team_games) or team_games <= 0:
        return result
    if any(type(n) not in (int, float) or not math.isfinite(n) or n < 0 or n != int(n) for n in counts):
        return result
    total = sum(counts)
    if total > team_games or total <= 0:
        return result
    return dict(result, coverage=total/team_games,
                status="complete_historical_share" if total == team_games else "conditional_on_listed_candidates",
                weights={str(i): n/total for i,n in zip(ids,counts)},
                unrepresented_historical_share=1-total/team_games)
