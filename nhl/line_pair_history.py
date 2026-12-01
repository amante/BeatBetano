"""Descriptive NHL forward-trio and defensive-pair deployment evidence.

Uses official shifts and aligned play-by-play for completed games. Unit groupings
are inferred from concurrent position-tagged shifts, not asserted as coach line
assignments. Only 5v5 windows are included. These retrospective observations
belong to later game dates only and never change forecast probabilities.
"""
from collections import defaultdict
from itertools import combinations


def _walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def _value(event, keys):
    for node in _walk(event):
        if not isinstance(node, dict):
            continue
        for key in keys:
            if node.get(key) is not None:
                return node[key]
    return None


def _clock(value):
    if type(value) in (int, float) and value >= 0:
        return int(value)
    if not isinstance(value, str):
        return None
    parts = value.strip().split(":")
    if len(parts) == 2 and all(part.isdigit() for part in parts):
        minutes, seconds = map(int, parts)
        if seconds < 60:
            return minutes * 60 + seconds
    if len(parts) == 3 and all(part.isdigit() for part in parts):
        hours, minutes, seconds = map(int, parts)
        if minutes < 60 and seconds < 60:
            return hours * 3600 + minutes * 60 + seconds
    return None


def _position(row, position_by_player=None):
    aliases = {
        "f": "F", "forward": "F", "center": "F", "c": "F",
        "left wing": "F", "leftwing": "F", "lw": "F",
        "right wing": "F", "rightwing": "F", "rw": "F", "wing": "F", "w": "F",
        "d": "D", "defense": "D", "defenseman": "D",
        "defenceman": "D", "defence": "D",
        "g": "G", "goalie": "G", "goaltender": "G", "goalkeeper": "G",
    }
    for key in ("positionCode", "playerPosition", "position", "playerType"):
        value = row.get(key)
        if isinstance(value, str):
            normalized = " ".join(value.strip().lower().replace("_", " ").split())
            if normalized in aliases:
                return aliases[normalized]
    player_id = str(row.get("playerId")) if row.get("playerId") is not None else ""
    value = (position_by_player or {}).get(player_id)
    if isinstance(value, str):
        normalized = " ".join(value.strip().lower().replace("_", " ").split())
        if normalized in aliases:
            return aliases[normalized]
    return None


def _side(row, fixture):
    abbrev = row.get("teamAbbrev")
    if abbrev == fixture.get("home"):
        return "home"
    if abbrev == fixture.get("away"):
        return "away"
    team_id = str(row.get("teamId"))
    if team_id == str(fixture.get("home_team_id")):
        return "home"
    if team_id == str(fixture.get("away_team_id")):
        return "away"
    return None


def _active(intervals, period, start, end):
    active = {"home": {}, "away": {}}
    for row in intervals.get(period, []):
        if row["start"] <= start and row["end"] >= end:
            side, position = row["side"], row["position"]
            active[side].setdefault(position, set()).add(row["player_id"])
    return active


def _active_at(intervals, period, event_time):
    active = {"home": {}, "away": {}}
    for row in intervals.get(period, []):
        if row["start"] <= event_time < row["end"]:
            side, position = row["side"], row["position"]
            active[side].setdefault(position, set()).add(row["player_id"])
    return active


def _complete_units(active):
    return all(len(active[side].get("F", set())) == 3 and
               len(active[side].get("D", set())) == 2
               for side in ("home", "away"))


def _unit_key(side, kind, ids):
    return side, kind, tuple(sorted(ids))


def _empty_totals():
    return {"toi_seconds": 0, "game_ids": set(), "shot_attempts_for": 0,
            "goals_for": 0, "shot_attempts_against": 0, "goals_against": 0}


def _unit_rows(acc):
    rows = []
    for (side, kind, ids), value in sorted(acc.items()):
        toi = value["toi_seconds"]
        rows.append({
            "team_side": side, "unit_type": kind, "player_ids": list(ids),
            "toi_seconds": toi, "sample_games": sorted(value["game_ids"]),
            "shot_attempts_for": value["shot_attempts_for"],
            "goals_for": value["goals_for"],
            "shot_attempts_against": value["shot_attempts_against"],
            "goals_against": value["goals_against"],
            "shot_attempts_for_per_60": round(value["shot_attempts_for"] * 3600 / toi, 4) if toi else None,
            "goals_for_per_60": round(value["goals_for"] * 3600 / toi, 4) if toi else None,
            "shot_attempts_against_per_60": round(value["shot_attempts_against"] * 3600 / toi, 4) if toi else None,
            "goals_against_per_60": round(value["goals_against"] * 3600 / toi, 4) if toi else None,
        })
    return rows


def game_unit_metrics(events, shifts, fixture, position_by_player=None):
    intervals = defaultdict(list)
    position_rows = 0
    unclassified_rows = 0
    for row in shifts:
        if not isinstance(row, dict):
            continue
        side = _side(row, fixture)
        try:
            period = int(row.get("period"))
        except (TypeError, ValueError):
            continue
        start, end = _clock(row.get("startTime")), _clock(row.get("endTime"))
        player, position = row.get("playerId"), _position(row)
        if position in {"F", "D", "G"}:
            position_rows += 1
        else:
            unclassified_rows += 1
        if side is None or start is None or end is None or end <= start or player is None or position not in {"F", "D"}:
            continue
        intervals[period].append({"side": side, "start": start, "end": end,
                                  "player_id": str(player), "position": position})

    acc = defaultdict(_empty_totals)
    windows = 0
    for period, rows in intervals.items():
        boundaries = sorted({point for row in rows for point in (row["start"], row["end"])})
        for start, end in zip(boundaries, boundaries[1:]):
            if end <= start:
                continue
            active = _active(intervals, period, start, end)
            if not _complete_units(active):
                continue
            windows += 1
            for side in ("home", "away"):
                for kind, position, count in (("forward_trio", "F", 3), ("defensive_pair", "D", 2)):
                    ids = next(iter(combinations(sorted(active[side][position]), count)))
                    group = acc[_unit_key(side, kind, ids)]
                    group["toi_seconds"] += end - start
                    group["game_ids"].add(str(fixture.get("game_id")))

    aligned_events = 0
    for event in events:
        if not isinstance(event, dict):
            continue
        kind = str(event.get("typeDescKey", event.get("typeCode", ""))).strip().lower().replace("_", "-")
        if kind not in {"shot-on-goal", "missed-shot", "blocked-shot", "goal"}:
            continue
        descriptor = event.get("periodDescriptor")
        period = descriptor.get("number") if isinstance(descriptor, dict) else _value(event, ("period",))
        try:
            period = int(period)
        except (TypeError, ValueError):
            continue
        event_clock = _clock(_value(event, ("timeInPeriod", "periodTime")))
        if event_clock is None:
            continue
        active = _active_at(intervals, period, event_clock)
        if not _complete_units(active):
            continue
        owner = _value(event, ("eventOwnerTeamId",))
        if str(owner) == str(fixture.get("home_team_id")):
            attacking = "home"
        elif str(owner) == str(fixture.get("away_team_id")):
            attacking = "away"
        else:
            shooter = _value(event, ("shootingPlayerId", "scoringPlayerId"))
            shooter = str(shooter) if shooter is not None else ""
            matches = [side for side in ("home", "away")
                       if shooter in active[side].get("F", set()) | active[side].get("D", set())]
            attacking = matches[0] if len(matches) == 1 else None
        if attacking is None:
            continue
        aligned_events += 1
        defending = "away" if attacking == "home" else "home"
        is_goal = kind == "goal"
        for side in ("home", "away"):
            for unit_kind, position, count in (("forward_trio", "F", 3), ("defensive_pair", "D", 2)):
                ids = next(iter(combinations(sorted(active[side][position]), count)))
                row = acc[_unit_key(side, unit_kind, ids)]
                if side == attacking:
                    row["shot_attempts_for"] += 1
                    row["goals_for"] += int(is_goal)
                else:
                    row["shot_attempts_against"] += 1
                    row["goals_against"] += int(is_goal)
    units = _unit_rows(acc)
    return {
        "status": "measured" if units else "blocked_position_or_5v5_coverage",
        "retrospective_only": True, "probability_effect": False,
        "positioned_shift_rows": position_rows, "unclassified_shift_rows": unclassified_rows,
        "five_on_five_windows": windows, "aligned_shot_events_5v5": aligned_events,
        "units": units,
        "limitations": [
            "Only complete 5v5 windows with identifiable forward and defense positions are counted.",
            "Concurrent shifts infer co-ice trios and pairs; they do not prove coach-assigned lines or causal chemistry.",
            "Rates are descriptive and uncalibrated; no same-game forecast receives postgame data.",
        ],
    }


def attach_prior_unit_history(games):
    """Attach summaries from strictly earlier game dates; exclude same-day outcomes."""
    ordered = sorted(games, key=lambda game: (game.get("date", ""), game.get("start_utc") or "", str(game.get("game_id"))))
    history = {"home": defaultdict(_empty_totals), "away": defaultdict(_empty_totals)}
    by_date = defaultdict(list)
    for game in ordered:
        by_date[game.get("date", "")].append(game)
    for game_date in sorted(by_date):
        day_games = by_date[game_date]
        for game in day_games:
            prior = {}
            for side in ("away", "home"):
                team = game.get(side)
                matching = []
                for (stored_team, kind, ids), value in history[side].items():
                    if stored_team != team:
                        continue
                    toi = value["toi_seconds"]
                    matching.append({
                        "unit_type": kind, "player_ids": list(ids), "toi_seconds": toi,
                        "prior_game_count": len(value["game_ids"]), "prior_game_ids": sorted(value["game_ids"]),
                        "shot_attempts_for": value["shot_attempts_for"], "goals_for": value["goals_for"],
                        "shot_attempts_against": value["shot_attempts_against"], "goals_against": value["goals_against"],
                        "shot_attempts_for_per_60": round(value["shot_attempts_for"] * 3600 / toi, 4) if toi else None,
                        "goals_for_per_60": round(value["goals_for"] * 3600 / toi, 4) if toi else None,
                        "shot_attempts_against_per_60": round(value["shot_attempts_against"] * 3600 / toi, 4) if toi else None,
                        "goals_against_per_60": round(value["goals_against"] * 3600 / toi, 4) if toi else None,
                    })
                prior[side] = {"team": team, "status": "measured" if matching else "no_earlier_captured_units",
                               "as_of_game_date_exclusive": game_date,
                               "units": sorted(matching, key=lambda row: (row["unit_type"], -row["toi_seconds"], row["player_ids"]))}
            game["unit_history_before_game"] = {
                "status": "descriptive_prior_only", "same_day_games_excluded": True,
                "away": prior["away"], "home": prior["home"], "probability_effect": False,
            }
        for game in day_games:
            for unit in (game.get("unit_deployment") or {}).get("units", []):
                side = unit.get("team_side")
                team = game.get(side) if side in ("home", "away") else None
                if team is None:
                    continue
                key = (team, unit.get("unit_type"), tuple(sorted(str(pid) for pid in unit.get("player_ids", []))))
                target = history[side][key]
                target["toi_seconds"] += int(unit.get("toi_seconds", 0))
                for metric in ("shot_attempts_for", "goals_for", "shot_attempts_against", "goals_against"):
                    target[metric] += int(unit.get(metric, 0))
                target["game_ids"].update(str(item) for item in unit.get("sample_games", []))
    return {
        "games_with_prior_unit_data": sum(
            game["unit_history_before_game"]["home"]["status"] == "measured" or
            game["unit_history_before_game"]["away"]["status"] == "measured" for game in ordered),
        "games_with_measured_5v5_units": sum(
            (game.get("unit_deployment") or {}).get("status") == "measured" for game in ordered),
        "same_day_outcomes_excluded": True, "probability_effect": False,
        "note": "Prior-date descriptive evidence only; coverage is not a certification sample.",
    }
