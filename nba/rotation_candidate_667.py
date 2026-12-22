"""NBA shadow rotation/production model. Never an ML probability adjustment.

Use only point-in-time current roster and dated, reconciled player boxscores.
Compare the same roster under two explicit assumptions; never infer active
status from silence, a projection, or a historical appearance.
"""
from collections import defaultdict, Counter
from datetime import datetime, timezone
import math

from starting_lineup_minutes import resolve_starter_ids
from rotation_allocation_adapter import project_nba_minutes

FIELDS = ("points", "rebounds", "assists", "turnovers")
METHOD = "rotation_role_conditioned_667_v1"


def stamp(value):
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return t.astimezone(timezone.utc) if t.tzinfo else None
    except (TypeError, ValueError):
        return None


def number(value, low=0, high=math.inf):
    return type(value) in (int, float) and math.isfinite(value) and low <= value <= high


def eligible_rows(rows, history, team, cutoff):
    """One observation per event/player. Conflicting revisions are excluded."""
    games = {}
    duplicate_games = set()
    for game in history:
        gid = str(game.get("game_id") or "")
        if gid in games:
            duplicate_games.add(gid)
        games[gid] = game
    groups = defaultdict(list)
    rejected = Counter()
    for row in rows:
        if row.get("team") != team:
            continue
        gid, pid = str(row.get("game_id") or ""), str(row.get("player_id") or "")
        event = games.get(gid, {})
        start, observed = stamp(event.get("tipoff_utc")), stamp(row.get("observed_at_utc"))
        home, away = event.get("home_team"), event.get("away_team")
        other = away if team == home else home
        if (not gid or not pid or gid in duplicate_games or team not in (home, away)
                or other == team or not other or stamp(row.get("tipoff_utc")) != start
                or row.get("opponent_team") not in (None, other)
                or not number(event.get("home_points")) or not number(event.get("away_points"))
                or event["home_points"] == event["away_points"]):
            rejected["event_identity_or_final"] += 1
            continue
        if not start or not observed or not start < observed <= cutoff:
            rejected["observation_time"] += 1
            continue
        m = row.get("minutes_played")
        if row.get("did_not_play") is True:
            continue
        if not number(m, 0.00001, 65):
            rejected["invalid_minutes"] += 1
            continue
        signature = (m, row.get("starter_reported_postgame"), *(row.get(f) for f in FIELDS))
        groups[(gid, pid)].append((signature, start, row))
    by_player = defaultdict(list)
    for (_, pid), candidates in groups.items():
        if any(r[0] != candidates[0][0] for r in candidates[1:]):
            rejected["conflicting_player_game"] += 1
            continue
        rejected["duplicate_player_game"] += len(candidates) - 1
        _, start, row = candidates[0]
        by_player[pid].append((start, row))
    return {pid: [r for _, r in sorted(items, key=lambda x: (x[0], str(x[1]["game_id"])))]
            for pid, items in by_player.items()}, dict(rejected)


def profile(rows, role):
    """Recent appearance baseline and shrunken estimated role minutes."""
    recent = rows[-5:]
    if len(recent) < 3:
        return None
    generic = sum(r["minutes_played"] for r in recent) / len(recent)
    role_rows = [r for r in rows[-15:] if r.get("starter_reported_postgame") is role] if role is not None else []
    n = len(role_rows)
    # Small role samples shrink toward generic; do not invent bench/starter data.
    role_weight = ((sum(r["minutes_played"] for r in role_rows) + 3 * generic) / (n + 3)
                   if n >= 2 else generic)
    rates = {}
    for field in FIELDS:
        valid = [r for r in recent if number(r.get(field))]
        rates[field] = (sum(r[field] for r in valid) / sum(r["minutes_played"] for r in valid)
                        if len(valid) >= 3 else None)
    return {"generic_minutes_weight": generic, "role_minutes_weight": role_weight,
            "appearance_count": len(recent), "role_sample_count": n,
            "role_adjustment_applied": n >= 2, "per_minute": rates}


def allocate(profiles, roster, out_ids, key):
    missing = [pid for pid in roster if pid not in out_ids and profiles.get(pid) is None]
    if missing:
        return {"status": "missing_eligible_player_history", "missing_player_ids": sorted(missing),
                "allocations": None}
    try:
        return project_nba_minutes({"roster_complete": True, "availability_source_verified": True,
        "players": [{"player_id": pid, "status": "out" if pid in out_ids else "available",
                     "max_units": player.get("max_minutes", 48),
                     "expected_weight": profiles[pid][key] if profiles.get(pid) else 0}
                    for pid, player in sorted(roster.items())]})
    except ValueError:
        return {"status": "invalid_allocation_input", "allocations": None}


def delta(before, after, profiles):
    if before is None or after is None:
        return None
    result = {}
    for f in FIELDS:
        contributions = []
        for pid in sorted(set(before) | set(after)):
            change = after.get(pid, 0) - before.get(pid, 0)
            if abs(change) < 1e-9:
                continue
            rate = (profiles.get(pid) or {}).get("per_minute", {}).get(f)
            if rate is None:
                contributions = None
                break
            contributions.append(change * rate)
        result[f] = round(sum(contributions), 4) if contributions is not None else None
    return result


def team_candidate(team, roster_evidence, availability, lineup, history, rows, issue, tip):
    cutoff = min(issue, tip)
    if issue >= tip:
        return {"status": "pregame_window_closed"}
    observed = stamp(roster_evidence.get("observed_at_utc"))
    if (not observed or observed > cutoff or not roster_evidence.get("source_url")
            or roster_evidence.get("roster_complete") is not True):
        return {"status": "current_roster_unverified"}
    members = roster_evidence.get("players") or []
    roster = {str(p.get("player_id") or ""): p for p in members}
    claims = availability.get("players") or []
    statuses = {str(p.get("player_id") or ""): p for p in claims}
    if (len(roster) != len(members) or "" in roster or len(roster) < 5
            or len(statuses) != len(claims) or set(statuses) != set(roster)
            or any(not number(p.get("max_minutes", 48), 0, 48) for p in roster.values())):
        return {"status": "roster_identity_or_cap_invalid"}
    states = {}
    for pid, entry in statuses.items():
        sources = entry.get("status_sources") or []
        # Require all sources used in the resolved status to precede issue.
        valid = [s for s in sources if s.get("url") and stamp(s.get("observed_at_utc"))
                 and stamp(s["observed_at_utc"]) <= cutoff]
        normalized = {"out" if s.get("status") in ("out", "inactive", "suspended") else
                      "available" if s.get("status") in ("active", "available") else "unknown"
                      for s in valid}
        state = entry.get("status")
        states[pid] = state if len(valid) == len(sources) and normalized == {state} and state in ("out", "available") else "unknown"
    out_ids = {pid for pid, status in states.items() if status == "out"}
    assumed_ids = sorted(pid for pid, status in states.items() if status == "unknown")
    lineup_time = stamp(lineup.get("observed_at_utc"))
    starter_ids = []
    if (lineup_time and lineup_time <= cutoff and lineup.get("source_url")
            and lineup.get("lineup_status") in ("projected", "confirmed")
            and lineup.get("sources_consistent") is not False):
        starter_ids = resolve_starter_ids(members, lineup.get("starters") or [])
    lineup_conflict = bool(set(starter_ids) & out_ids)
    if lineup_conflict:
        starter_ids = []
    histories, rejected = eligible_rows(rows, history, team, cutoff)
    profiles = {pid: profile(histories.get(pid, []), pid in starter_ids if starter_ids else None)
                for pid in roster}
    baseline = allocate(profiles, roster, set(), "generic_minutes_weight")
    availability_only = allocate(profiles, roster, out_ids, "generic_minutes_weight")
    role = allocate(profiles, roster, out_ids, "role_minutes_weight")
    b, a, r = (x.get("allocations") for x in (baseline, availability_only, role))
    player_projections = []
    for pid, player in sorted(roster.items()):
        profile_data = profiles.get(pid)
        minutes = r.get(pid) if r is not None else None
        rates = (profile_data or {}).get("per_minute", {})
        player_projections.append({"player_id": pid, "player": player.get("player"),
            "position": player.get("position_abbreviation"), "resolved_availability": states[pid],
            "lineup_role": ("starter" if pid in starter_ids else "nonstarter") if starter_ids else "unknown",
            "projected_minutes": minutes,
            "boxscore_output_proxy": {f: (round(minutes * rates[f], 3)
                if minutes is not None and rates.get(f) is not None else None) for f in FIELDS}})
    return {"status": "conditional_rotation_ready" if r is not None else "rotation_unavailable",
            "source_url": roster_evidence["source_url"], "observed_at_utc": roster_evidence["observed_at_utc"],
            "lineup_status": lineup.get("lineup_status") if starter_ids else "unusable",
            "lineup_source_url": lineup.get("source_url") if starter_ids else None,
            "lineup_observed_at_utc": lineup.get("observed_at_utc") if starter_ids else None,
            "starter_ids": starter_ids, "lineup_out_conflict": lineup_conflict,
            "verified_out_ids": sorted(out_ids), "assumed_available_ids": assumed_ids,
            "availability_is_conditional": bool(assumed_ids), "history_rejections": rejected,
            "profiles": profiles, "player_projections": player_projections, "baseline_all_roster_available": baseline,
            "availability_only": availability_only, "role_conditioned": role,
            "availability_production_delta": delta(b, a, profiles),
            "role_production_delta": delta(a, r, profiles),
            "combined_production_delta": delta(b, r, profiles),
            "production_is_boxscore_rate_proxy_not_causal": True,
            "probabilities_adjusted": False}


def build(snapshot, history, player_history, roster, availability, lineups):
    digest = snapshot["content_sha256"]
    if any(f.get("snapshot_sha256") != digest for f in (roster, availability, lineups)):
        raise ValueError("Rotation candidate snapshot mismatch")
    issue = stamp(snapshot.get("created_at_utc"))
    if not issue:
        raise ValueError("Rotation candidate requires issue timestamp")
    result = {}
    for game in snapshot["predictions"]:
        gid, tip = str(game["game_id"]), stamp(game["tipoff_utc"])
        if not tip:
            raise ValueError("Rotation candidate requires fixture timestamp")
        def get(feed, team):
            return feed.get("games", {}).get(gid, {}).get("teams", {}).get(team, {})
        result[gid] = {"method": METHOD, "teams": {
            team: team_candidate(team, get(roster, team), get(availability, team), get(lineups, team),
                                 history, player_history.get("players", []), issue, tip)
            for team in (game["home_team"], game["away_team"])},
            "no_odds_input": True, "probabilities_adjusted": False}
    return {"snapshot_sha256": digest, "games": result, "method": METHOD}
