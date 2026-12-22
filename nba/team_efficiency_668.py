"""One exposure-weighted statistical contract for regulation NBA score context.

Boxscore possessions are estimates, not verified possession sequences. Rates
are fractions except ratings (points per 100 possessions). Four Factors use
explicit denominator definitions; no factor is applied again as an ML modifier.
"""
import math

MIN_GAMES = 3
METHOD = "paired_boxscore_exposure_v2"


def finite(value, low=0, high=math.inf):
    return type(value) in (int, float) and math.isfinite(value) and low <= value <= high


def duration_minutes(period):
    return 48 + 5 * (period - 4) if type(period) is int and 4 <= period <= 12 else None


def valid_duration(value):
    return type(value) is int and 48 <= value <= 88 and (value - 48) % 5 == 0


def boxscore_counts(fga, fta, orb, tov, fgm=None, three_pm=None, ftm=None, drb=None):
    """Retain only finite integer counts, and reject impossible shooting splits."""
    counts = dict(fga=fga, fta=fta, orb=orb, tov=tov, fgm=fgm, three_pm=three_pm, ftm=ftm, drb=drb)
    counts = {k: int(v) if finite(v) and int(v) == v else None for k, v in counts.items()}
    if counts["fgm"] is not None and (counts["fga"] is None or counts["fgm"] > counts["fga"]):
        counts["fgm"] = counts["three_pm"] = None
    if counts["three_pm"] is not None and (counts["fgm"] is None or counts["three_pm"] > counts["fgm"]):
        counts["three_pm"] = None
    if counts["ftm"] is not None and (counts["fta"] is None or counts["ftm"] > counts["fta"]):
        counts["ftm"] = None
    return counts


def factors(pairs):
    """Four Factors with matched numerator/denominator coverage, separately by side."""
    def contributions(own, opponent):
        a, b = own.get("boxscore_counts") or {}, opponent.get("boxscore_counts") or {}
        fga, fgm, three = (a.get(k) for k in ("fga", "fgm", "three_pm"))
        orb, drb, fta, tov = a.get("orb"), b.get("drb"), a.get("fta"), a.get("tov")
        # Revalidate artifacts; do not trust arbitrary cached optional counts.
        a = boxscore_counts(fga, fta, orb, tov, fgm, three, a.get("ftm"), a.get("drb"))
        b = boxscore_counts(b.get("fga"), b.get("fta"), b.get("orb"), b.get("tov"),
                            b.get("fgm"), b.get("three_pm"), b.get("ftm"), drb)
        fga, fgm, three, orb, fta, tov = (a[k] for k in ("fga","fgm","three_pm","orb","fta","tov"))
        drb = b["drb"]
        # Shooting makes must reconcile with points when complete.
        scoring_ok = not all(a[k] is not None for k in ("fgm","three_pm","ftm")) or (
            2*a["fgm"] + a["three_pm"] + a["ftm"] == own["points"])
        return {
            "effective_fg_pct": (fgm + .5 * three, fga) if scoring_ok and all(v is not None for v in (fgm, three, fga)) and fga else None,
            "turnover_per_possession": (tov, own["possessions_estimated"]) if tov is not None and 0 <= tov <= own["possessions_estimated"] else None,
            "offensive_rebound_pct": (orb, orb + drb) if orb is not None and drb is not None and orb + drb > 0 else None,
            "free_throw_attempt_rate": (fta, fga) if fta is not None and fga else None,
        }
    result = {}
    for side, ordered in (("offense", pairs), ("defense_allowed", [(b,a) for a,b in pairs])):
        values = [contributions(a,b) for a,b in ordered]
        data = {}
        for key in ("effective_fg_pct","turnover_per_possession","offensive_rebound_pct","free_throw_attempt_rate"):
            observations = [v[key] for v in values if v[key] is not None]
            count = len(observations)
            exposure = sum(b for _,b in observations)
            data[key] = {"value": round(sum(a for a,_ in observations) / exposure, 6)
                         if count >= MIN_GAMES and exposure else None,
                         "sample_games": count, "denominator": exposure}
        result[side] = data
    return result


def aggregate(pairs):
    n = len(pairs)
    own_p = sum(a["possessions_estimated"] for a,_ in pairs)
    opp_p = sum(b["possessions_estimated"] for _,b in pairs)
    pts = sum(a["points"] for a,_ in pairs)
    opp_pts = sum(b["points"] for _,b in pairs)
    ortg = 100 * pts / own_p if n >= MIN_GAMES else None
    drtg = 100 * opp_pts / opp_p if n >= MIN_GAMES else None
    # Normalize only when the two sources agree on a valid completed duration.
    timed = [(a,b,a["duration_minutes"]) for a,b in pairs if valid_duration(a.get("duration_minutes"))
             and a.get("duration_minutes") == b.get("duration_minutes")]
    minutes = sum(m for _,_,m in timed)
    pace = (48 * sum((a["possessions_estimated"] + b["possessions_estimated"]) / 2 for a,b,_ in timed)
            / minutes if len(timed) >= MIN_GAMES else None)
    diff = (48 * sum(a["possessions_estimated"] - b["possessions_estimated"] for a,b,_ in timed)
            / minutes if len(timed) >= MIN_GAMES else None)
    return {"sample_games": n, "duration_sample_games": len(timed),
            "offensive_rating": ortg, "defensive_rating": drtg,
            "net_rating": ortg-drtg if ortg is not None and drtg is not None else None,
            "historical_possessions": own_p/n if n >= MIN_GAMES else None,
            "historical_points_per_possession": ortg/100 if ortg is not None else None,
            "regulation_pace": pace, "historical_possession_difference_per_48": diff,
            "offense_exposure_possessions": own_p, "defense_exposure_possessions": opp_p,
            "four_factors": factors(pairs),
            "scoring_possession_rate_pct": None}


def project(home, away):
    """Symmetric pace, small shrunken side-count difference, opponent PPP.

    Estimated counts can differ slightly. The two counts conserve total
    projected possessions. No independent two-pace game or extra factor bonus.
    """
    pace = None
    counts = [None, None]
    if home["regulation_pace"] is not None and away["regulation_pace"] is not None:
        pace = (home["regulation_pace"] + away["regulation_pace"]) / 2
        n = min(home["duration_sample_games"], away["duration_sample_games"])
        raw = (home["historical_possession_difference_per_48"] -
               away["historical_possession_difference_per_48"]) / 2
        gap = max(-2.0, min(2.0, raw * n / (n + 10)))
        counts = [pace + gap / 2, pace - gap / 2]
    projections = []
    for own, opp, poss in ((home, away, counts[0]), (away, home, counts[1])):
        ppp = ((own["offensive_rating"] + opp["defensive_rating"]) / 200
               if own["offensive_rating"] is not None and opp["defensive_rating"] is not None else None)
        projections.append({"possessions_projected": round(poss, 3) if poss is not None else None,
                            "matchup_points_per_possession": round(ppp, 6) if ppp is not None else None,
                            "projected_points": round(poss * ppp, 3) if poss is not None and ppp is not None else None})
    return pace, projections

# NBA franchise IDs, explicit crosswalk to the project's canonical team codes.
NBA_TEAM_IDS = dict(zip(range(1610612737,1610612767),
    ("ATL","BOS","CLE","NO","CHI","DAL","DEN","GS","HOU","LAC","LAL","MIA",
     "MIL","MIN","BKN","NY","ORL","IND","PHI","PHX","POR","SAC","SA","OKC",
     "TOR","UTAH","MEM","WSH","DET","CHA")))


def official_pair(source, home, away, issue, tip):
    """Official season aggregate fallback; never mix its rates with ESPN sample."""
    from datetime import date
    from zoneinfo import ZoneInfo
    from prospective import utc
    from team_identity import canonical
    if not source or not issue or source.get("status") != "observed_unvalidated" or source.get("no_odds_input") is not True:
        return None
    if source.get("source_url") != "https://stats.nba.com/stats/leaguedashteamstats":
        return None
    try:
        observed=utc(source["captured_at_utc"])
        league=ZoneInfo("America/New_York")
        cutoff=date.fromisoformat(source["cutoff_date"])
        target=utc(tip).astimezone(league).date()
        season_year=target.year if target.month>=7 else target.year-1
        if source.get("season") != f"{season_year}-{(season_year+1)%100:02d}":
            return None
        if observed > issue or observed >= utc(tip) or cutoff >= min(target, observed.astimezone(league).date()):
            return None
    except (KeyError,TypeError,ValueError):
        return None
    teams={}; seen=set()
    for row in source.get("teams", []):
        code=NBA_TEAM_IDS.get(row.get("TEAM_ID"))
        if code is None:continue
        if code in seen:return None
        seen.add(code)
        if (not finite(row.get("GP"),3,100) or not finite(row.get("PACE"),60,140)
                or not finite(row.get("OFF_RATING"),60,180) or not finite(row.get("DEF_RATING"),60,180)):
            continue
        teams[code]={"sample_games":row["GP"],"regulation_pace":row["PACE"],
                     "offensive_rating":row["OFF_RATING"],"defensive_rating":row["DEF_RATING"]}
    keys=(canonical(home),canonical(away))
    if not all(t in teams for t in keys):return None
    h,a=(teams[t] for t in keys)
    pace=(h["regulation_pace"]+a["regulation_pace"])/2
    projection={}
    for label,own,opp in ((home,h,a),(away,a,h)):
        ppp=(own["offensive_rating"]+opp["defensive_rating"])/200
        projection[label]={"possessions_projected":round(pace,3),"matchup_points_per_possession":round(ppp,6),
                           "projected_points":round(pace*ppp,3)}
    return {"source_url":source["source_url"],"observed_at_utc":source["captured_at_utc"],
            "cutoff_date":source["cutoff_date"],"season":source["season"],"teams":{home:h,away:a},
            "projections":projection,"projected_game_pace":round(pace,3),
            "method":"official_season_aggregate_no_side_gap"}
