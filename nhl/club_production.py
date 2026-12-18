"""Split multi-club skater production without inferring time on ice by strength."""
from collections import Counter, defaultdict
from datetime import date


def split_production(row, payload, season, cutoff, excluded=()):
    if str(payload["seasonId"]) != season or payload["gameTypeId"] != 2:
        raise ValueError("unexpected game log season or type")
    games = payload["gameLog"]
    if not games or len(games) != row["gamesPlayed"]:
        raise ValueError("incomplete game log")
    seen = set()
    clubs = defaultdict(Counter)
    for g in games:
        day = date.fromisoformat(g["gameDate"])
        limit = date.fromisoformat(cutoff)
        # An already-played club can appear in a former player's full log.
        # Reconcile the source totals, then remove that club entirely.
        if day > limit or (day == limit and g["teamAbbrev"] not in excluded):
            raise ValueError("late game")
        gid = str(g["gameId"])
        if (len(gid) != 10 or not gid.isdigit() or not gid.startswith(season[:4]+"02")
                or gid in seen):
            raise ValueError("duplicate, wrong season or late game")
        seen.add(gid)
        values = dict(goals=g["goals"], assists=g["assists"], shots=g["shots"],
                      penaltyMinutes=g["pim"], ppGoals=g["powerPlayGoals"],
                      ppPoints=g["powerPlayPoints"], shGoals=g["shorthandedGoals"],
                      shPoints=g["shorthandedPoints"])
        if any(type(v) is not int or v < 0 for v in values.values()):
            raise ValueError("invalid production")
        values["evGoals"] = values["goals"] - values["ppGoals"] - values["shGoals"]
        values["evPoints"] = values["goals"] + values["assists"] - values["ppPoints"] - values["shPoints"]
        if any(not 0 <= values[k+"Goals"] <= values[k+"Points"] for k in ("ev","pp","sh")):
            raise ValueError("inconsistent strength totals")
        clubs[g["teamAbbrev"]].update(values)
    if set(clubs) != set(row["teamAbbrevs"].split(",")):
        raise ValueError("game log club mismatch")
    if any(sum(v[k] for v in clubs.values()) != row[k] for k in values):
        raise ValueError("season and game log disagree")
    return {club: totals for club, totals in clubs.items() if club not in excluded}
