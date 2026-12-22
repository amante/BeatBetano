"""Shadow-only joint score-path benchmark from the frozen #668 projections.

The empirical rotation/possession bootstrap remains a separate research model.
Here a maximum-entropy possession distribution provides a reproducible fallback
when observed scoring runs are not available in the daily issue. It is NOT an
estimate of observed scoring-possession frequency, nor calibrated.
"""
import hashlib
import math
import random
from datetime import datetime, timezone
from bisect import bisect_left

from model import dual_eligible
from prospective import utc
from score_path import number

METHOD = "synthetic_max_entropy_joint_score_path_669_v1"
SIMULATIONS = 12000
BASES = {"espn_recent_paired_boxscores", "nba_official_season_aggregate_fallback"}


def possession_distribution(ppp):
    """Maximum entropy on 0..4 points, constrained solely by expected PPP."""
    ppp = number(ppp, .3, 2.5, "PPP")
    lo, hi = -20., 20.
    for _ in range(60):
        mid = (lo + hi) / 2
        weights = [math.exp(mid * x) for x in range(5)]
        mean = sum(x * w for x, w in enumerate(weights)) / sum(weights)
        if mean < ppp:
            lo = mid
        else:
            hi = mid
    weights = [math.exp((lo + hi) / 2 * x) for x in range(5)]
    return [w / sum(weights) for w in weights]


def dual_screen(home, away):
    """Necessary ML balance only; never authorize alternative tickets."""
    return {"gap_percentage_points": round(abs(home-away)*100, 8),
            "necessary_balance_met": dual_eligible(home),
            "sufficient_conditions_verified": False,
            "authorized": False,
            "reason": "independent_validation_and_ticket_level_checks_required"}


def simulate(home, away, simulations=SIMULATIONS, seed=669):
    if type(simulations) is not int or not 100 <= simulations <= 100000:
        raise ValueError("Invalid simulation count")
    rng = random.Random(seed)
    pace = [number(t["possessions_projected"], 60, 140, "possessions") for t in (home, away)]
    if abs(pace[0]-pace[1]) > 2.001:
        raise ValueError("Inconsistent side possession gap")
    ppp = [number(t["matchup_points_per_possession"], .3, 2.5, "PPP") for t in (home, away)]
    cdf = []
    for value in ppp:
        p = possession_distribution(value)
        cdf.append([sum(p[:i+1]) for i in range(4)] + [1.])
    outcomes = dict.fromkeys(("home_ml", "away_ml", "home_plus20", "away_plus20",
                              "either_plus20", "both_plus20", "home_ml_and_home_plus20",
                              "away_ml_and_away_plus20"), 0)
    reg_sum = [0, 0]
    final_sum = [0, 0]
    lead_sum = [0, 0]
    overtime_games = 0
    for _ in range(simulations):
        points = [0, 0]
        leads = [0, 0]
        def score(side):
            points[side] += bisect_left(cdf[side], rng.random())
            leads[side] = max(leads[side], points[side]-points[1-side])
        def period(counts, first):
            for __ in range(min(counts)):
                score(first)
                score(1-first)
            for side in (0, 1):
                for __ in range(counts[side]-min(counts)):
                    score(side)
        # Common stochastic rounding preserves each marginal mean and limits
        # possession differences; distribute extra possessions over quarters.
        u = rng.random()
        counts = [int(p)+int(u < p-int(p)) for p in pace]
        quarter_counts = [[n//4+int(q<n%4) for q in range(4)] for n in counts]
        first = rng.randrange(2)
        for q in range(4):
            period([quarter_counts[0][q], quarter_counts[1][q]], (first+q)%2)
        for side in (0, 1):
            reg_sum[side] += points[side]
        overtime = 0
        while points[0] == points[1]:
            overtime += 1
            if overtime > 30:
                raise ValueError("Unresolved overtime")
            expected = sum(pace)/2*5/48
            n = max(1, int(expected)+int(rng.random() < expected-int(expected)))
            period([n, n], rng.randrange(2))
        overtime_games += int(overtime > 0)
        winner = int(points[1] > points[0])
        hp, ap = leads[0]>=20, leads[1]>=20
        for k,v in (("home_ml",winner==0),("away_ml",winner==1),
                    ("home_plus20",hp),("away_plus20",ap),("either_plus20",hp or ap),
                    ("both_plus20",hp and ap),("home_ml_and_home_plus20",winner==0 and hp),
                    ("away_ml_and_away_plus20",winner==1 and ap)):
            outcomes[k] += int(v)
        for side in (0, 1):
            final_sum[side] += points[side]
            lead_sum[side] += leads[side]
    probs = {k:v/simulations for k,v in outcomes.items()}
    means = lambda sums: dict(zip(("home","away"),(x/simulations for x in sums)))
    return {"probabilities":probs,"event_counts":outcomes,
            "monte_carlo_se":{k:math.sqrt(p*(1-p)/simulations) for k,p in probs.items()},
            "mean_regulation_points":means(reg_sum),"mean_final_points":means(final_sum),
            "mean_maximum_lead":means(lead_sum),"overtime_games":overtime_games,
            "simulations":simulations,"seed":seed,"includes_overtime":True,
            "dual":dual_screen(probs["home_ml"],probs["away_ml"])}


def build_game(fixture, efficiency, issued_at, *, simulations=SIMULATIONS, clock=None):
    clock = clock or (lambda: datetime.now(timezone.utc))
    result = {"method":METHOD,"status":"unavailable","probabilities":None,
              "calibrated":False,"production_approved":False,"no_odds_input":True,
              "model_probability_input":False,"observed_scoring_possession_rate":None,
              "projection_basis":efficiency.get("projection_basis"),
              "input_snapshot_at_utc":issued_at,"game_id":str(fixture["game_id"]),
              "tipoff_utc":fixture["tipoff_utc"]}
    try:
        tip = utc(fixture["tipoff_utc"])
        if utc(issued_at)>=tip or clock()>=tip:
            raise ValueError("already_started")
        if efficiency.get("projection_basis") not in BASES:
            raise ValueError("missing_paired_efficiency_projection")
        if efficiency.get("probability_adjustment_authorized") is not False:
            raise ValueError("invalid_efficiency_authorization")
        projections = efficiency["projections"]
        if set(projections) != {fixture["home_team"],fixture["away_team"]}:
            raise ValueError("projection_team_mismatch")
        home,away = (projections[fixture[k]] for k in ("home_team","away_team"))
        seed = int.from_bytes(hashlib.sha256((str(fixture["game_id"])+"|"+METHOD).encode()).digest()[:8],"big")
        simulated = simulate(home,away,simulations,seed)
        computed = clock()
        if computed>=tip:
            raise ValueError("simulation_completed_after_tipoff")
        result.update(simulated,status="synthetic_research_only",computed_at_utc=computed.isoformat(),
                      baseline_home_probability=fixture["hybrid_p_home"],
                      delta_from_baseline_percentage_points=round((simulated["probabilities"]["home_ml"]-fixture["hybrid_p_home"])*100,6))
    except (KeyError,TypeError,ValueError) as exc:
        result["reason"] = str(exc)[:180]
    return result
