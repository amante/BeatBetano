"""Exact manpower goalie evidence and uncalibrated special-teams counterfactual.

State labels are from the defending goalie's perspective. Only identified
goalies, completed prior games, and goal/shot-on-goal events enter counts.
"""
import hashlib
import json
import math
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.request import Request, urlopen

from nhl.pulso_pregame_v7 import parse_utc
from nhl.pulso_goalie_history_251 import metrics

ROOT = "https://api-web.nhle.com/v1/gamecenter"
MAX_GAMES = 12  # bounded prospective research window, not a calibrated hyperparameter
STATES = ("5v5", "4v5", "3v5", "3v4", "5v4", "5v3", "4v3", "other")
GROUPS = {"PP": ("4v5", "3v5", "3v4"), "SH": ("5v4", "5v3", "4v3")}


def fetch(game_id):
    url = f"{ROOT}/{game_id}/play-by-play"
    with urlopen(Request(url, headers={"Accept": "application/json",
                 "User-Agent": "BeatBetano-research/1.0"}), timeout=15) as response:
        raw = response.read(3_000_001)
        if len(raw) > 3_000_000:
            raise ValueError("oversized play-by-play")
    return json.loads(raw), {"url": url, "sha256": hashlib.sha256(raw).hexdigest(),
                            "retrieved_at_utc": datetime.now(timezone.utc).isoformat()}


def prior_records(payload, cutoff, limit=MAX_GAMES):
    """No target-day games, invalid totals, duplicate IDs or non-regular games."""
    result = {}
    for row in payload.get("gameLog", []):
        gid = str(row.get("gameId", ""))
        if not re.fullmatch(r"\d{4}02\d{4}", gid):
            continue
        if gid in result:
            raise ValueError("duplicate goalie log game")
        summary = metrics({"gameLog": [row]}, cutoff)["season_to_date"]
        if summary["games"]:
            result[gid] = {"game_id": gid, "date": row["gameDate"],
                           "shots": summary["shots_against"],
                           "goals": summary["shots_against"] - summary["saves"]}
    rows = sorted(result.values(), key=lambda r: (r["date"], r["game_id"]))
    return rows if limit is None else rows[-limit:]


def empty():
    return {s: {"shots": 0, "goals": 0} for s in STATES}


def add(target, counts):
    for state, value in counts.items():
        target[state]["shots"] += value["shots"]
        target[state]["goals"] += value["goals"]


def parse_game(payload, gid, cutoff):
    """Parse exact skater counts, from goalie perspective, excluding shootouts."""
    if (str(payload.get("id")) != gid or payload.get("gameState") not in ("OFF", "FINAL")
            or not isinstance(payload.get("gameDate"), str) or payload["gameDate"] >= cutoff
            or payload.get("gameType") != 2):
        raise ValueError("game identity, finality, type or cutoff failed")
    away, home = payload["awayTeam"], payload["homeTeam"]
    ids = {away["id"]: away["abbrev"], home["id"]: home["abbrev"]}
    if len(ids) != 2:
        raise ValueError("team identity collision")
    roster = {r["playerId"]: r["teamId"] for r in payload["rosterSpots"]
              if r.get("positionCode") == "G"}
    if not roster:
        raise ValueError("missing goalie roster")
    team_counts = {code: empty() for code in ids.values()}
    goalie_counts = {}
    seen = set()
    for event in payload["plays"]:
        kind = event.get("typeDescKey")
        if kind not in ("goal", "shot-on-goal"):
            continue
        period = event.get("periodDescriptor", {}).get("periodType")
        if period == "SO":
            continue
        if period not in ("REG", "OT"):
            raise ValueError("unknown shot period")
        eid = event.get("eventId")
        if type(eid) is not int or eid in seen:
            raise ValueError("missing or repeated shot event identity")
        seen.add(eid)
        detail = event.get("details") or {}
        owner = detail.get("eventOwnerTeamId")
        situation = event.get("situationCode")
        if owner not in ids or not isinstance(situation, str) or not re.fullmatch(r"[01][0-6][0-6][01]", situation):
            raise ValueError("unknown shot situation or team")
        defending = home["id"] if owner == away["id"] else away["id"]
        ag, ask, hsk, hg = map(int, situation)
        in_net, other_in_net, own, opp = ((hg, ag, hsk, ask) if defending == home["id"]
                                         else (ag, hg, ask, hsk))
        pid = detail.get("goalieInNetId")
        if not in_net and not pid:
            continue  # empty net, not a goalie event
        if not in_net or type(pid) is not int or roster.get(pid) != defending:
            raise ValueError("goalie identity contradicts shot situation")
        state = f"{own}v{opp}"
        # Extra attacker/penalty-shot/other EV cases remain explicit, never 5v5.
        if not other_in_net or state not in STATES:
            state = "other"
        for counts in (goalie_counts.setdefault(pid, empty()), team_counts[ids[defending]]):
            counts[state]["shots"] += 1
            counts[state]["goals"] += kind == "goal"
    return {"date": payload["gameDate"], "goalies": goalie_counts, "teams": team_counts,
            "goalie_teams": {pid: ids[tid] for pid, tid in roster.items() if tid in ids}}


def fetch_batch(records, cutoff, fetcher=fetch, deadline_monotonic=None):
    """Fetch each prior game once; preserve a reason on all failures."""
    gids = sorted({r["game_id"] for rows in records.values() for r in rows})
    lock = threading.Lock()
    last = [0.]
    def one(gid):
        try:
            with lock:
                if deadline_monotonic is not None and time.monotonic() >= deadline_monotonic:
                    return gid, {"reason": "older_history_time_budget_exhausted"}
                delay = .20 - (time.monotonic() - last[0])
                if delay > 0:
                    time.sleep(delay)
                last[0] = time.monotonic()
            payload, source = fetcher(gid)
            if (source.get("url") != f"{ROOT}/{gid}/play-by-play"
                    or not re.fullmatch(r"[a-f0-9]{64}", str(source.get("sha256", "")))):
                raise ValueError("unattested play-by-play")
            parse_utc(source["retrieved_at_utc"])
            return gid, {"data": parse_game(payload, gid, cutoff), "source": source}
        except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
            return gid, {"reason": str(exc)[:120]}
    with ThreadPoolExecutor(max_workers=4) as pool:
        return dict(pool.map(one, gids))


def profiles(team, player_ids, records, batch, asof, start, sample_limit=MAX_GAMES):
    """One same-club team reference over deduplicated, reconciled prior games."""
    valid = {}
    included_team_games = set()
    for pid in set(player_ids):
        eligible = []
        for row in records.get(pid, []):
            gid = row["game_id"]
            item = batch.get(gid, {})
            data = item.get("data")
            if not data or data["date"] != row["date"]:
                continue
            stamp = parse_utc(item["source"]["retrieved_at_utc"])
            if not asof <= stamp < start:
                continue
            counts = data["goalies"].get(pid)
            if not counts or sum(v["shots"] for v in counts.values()) != row["shots"] or sum(v["goals"] for v in counts.values()) != row["goals"]:
                continue  # compare all attributed events against independent game-log totals
            eligible.append(gid)
            if data["goalie_teams"].get(pid) == team:
                included_team_games.add(gid)
        valid[pid] = eligible
    reference = empty()
    for gid in sorted(included_team_games):
        add(reference, batch[gid]["data"]["teams"][team])
    output = {}
    for pid in set(player_ids):
        states = empty()
        for gid in valid[pid]:
            add(states, batch[gid]["data"]["goalies"][pid])
        gids = sorted(set(valid[pid]) | included_team_games)
        output[pid] = {
            "kind": "nhl_goalie_strength_state_657", "official": False, "calibrated": False,
            "status": "observed" if valid[pid] else "unavailable",
            "player_id": pid, "team": team, "cutoff_exclusive": asof.date().isoformat(),
            "sample_limit_games_per_candidate": sample_limit,
            "requested_games": len(records.get(pid, [])), "reconciled_games": len(valid[pid]),
            "team_reference_games": len(included_team_games),
            "states": states, "team_reference_states": reference,
            "game_ids": valid[pid], "team_reference_game_ids": sorted(included_team_games),
            "sources": [{"game_id": gid, **batch[gid]["source"]} for gid in gids],
            "limitations": "Same-club reference is union of reconciled candidate games, not necessarily full team season. No xG/GSAx imputation."
        }
    return output


def eligible(profile, player_id, team, asof, start):
    """Reject stale, malformed, unidentified or poststart strength evidence."""
    if not isinstance(profile, dict) or (profile.get("kind"), profile.get("player_id"), profile.get("team"), profile.get("status")) != ("nhl_goalie_strength_state_657", player_id, team, "observed"):
        return False
    if profile.get("official") is not False or profile.get("calibrated") is not False or profile.get("cutoff_exclusive") != asof.date().isoformat():
        return False
    try:
        if not profile["sources"] or any(not asof <= parse_utc(s["retrieved_at_utc"]) < start or s["url"] != f'{ROOT}/{s["game_id"]}/play-by-play' or not re.fullmatch(r"[a-f0-9]{64}", s["sha256"]) for s in profile["sources"]):
            return False
        for key in ("states", "team_reference_states"):
            counts = profile[key]
            if set(counts) != set(STATES) or any(type(v["shots"]) is not int or type(v["goals"]) is not int or not 0 <= v["goals"] <= v["shots"] for v in counts.values()):
                return False
    except (KeyError, ValueError, TypeError):
        return False
    return True


def strength_factors(profile):
    """Raw candidate vs same-club goal rate using observed state shot exposure.

    Missing state coverage stays at reference rate, not an invented candidate
    value. A whole unsupported group returns None; v12 retains its factor there.
    """
    if not isinstance(profile, dict) or profile.get("status") != "observed":
        return {}
    output = {}
    for phase, states in GROUPS.items():
        rows = []
        for state in states:
            c, t = profile["states"][state], profile["team_reference_states"][state]
            if not t["shots"]:
                continue
            observed = c["shots"] > 0
            reference_rate = t["goals"] / t["shots"]
            candidate_rate = c["goals"] / c["shots"] if observed else None
            rows.append({"state": state, "candidate_shots": c["shots"], "candidate_goals": c["goals"],
                         "candidate_save_pct": 1-candidate_rate if observed else None,
                         "reference_shots": t["shots"], "reference_goals": t["goals"],
                         "reference_expected_goals": t["goals"],
                         "candidate_expected_goals_at_reference_exposure": t["shots"] * candidate_rate if observed else t["goals"],
                         "observed": observed})
        denominator = sum(r["reference_expected_goals"] for r in rows)
        numerator = sum(r["candidate_expected_goals_at_reference_exposure"] for r in rows)
        factor = numerator / denominator if denominator > 0 and any(r["observed"] for r in rows) else None
        output[phase] = {"factor": factor, "states": rows}
    return output


def special_team_shadow(scoring, goalie):
    """Replace—not multiply—the v12 goalie factor for special teams only."""
    rates = scoring.get("expected_goals_by_strength")
    old = scoring.get("components", {}).get("goalie_matchup_factor")
    factors = strength_factors(goalie.get("strength_state"))
    if not rates or not isinstance(old, (int, float)) or old <= 0:
        return None
    adjusted = dict(rates)
    for phase, audit in factors.items():
        factor = audit["factor"]
        if factor is not None:
            adjusted[phase] = rates[phase] / old * factor
    if not any(row["factor"] is not None for row in factors.values()):
        return None
    total = sum(adjusted.values())
    if not math.isfinite(total) or not 0 < total < 10:
        return None
    return {"expected_goals": total, "expected_goals_by_strength": adjusted,
            "components": dict(scoring["components"]), "strength_factors": factors}
