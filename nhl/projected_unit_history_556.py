"""Join RotoWire projected NHL units to strictly prior 5v5 unit history.

This is descriptive evidence for review. It does not estimate causal matchups or
change any model probability.
"""
from datetime import date, datetime, timezone


def _utc(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must include timezone")
    return parsed.astimezone(timezone.utc)


def _rate(count, toi):
    return round(count * 3600 / toi, 4) if toi else None


def _projected_units(side):
    players = side.get("players", []) if isinstance(side, dict) else []
    active = [p for p in players if isinstance(p, dict)
              and p.get("player_id") is not None
              and p.get("reported_status") not in {"OUT", "IR", "IR-LT", "IR-NR"}]
    groups = []
    for label, number_key, size, kind in (
        ("forward_trio", "projected_line_number", 3, "forward_trio"),
        ("defensive_pair", "projected_pair_number", 2, "defensive_pair"),
    ):
        numbers = sorted({p.get(number_key) for p in active if type(p.get(number_key)) is int})
        for number in numbers:
            members = [p for p in active if p.get(number_key) == number
                       and p.get("position_group") == ("forward" if size == 3 else "defense")]
            ids = sorted({str(p["player_id"]) for p in members})
            groups.append({
                "unit_type": kind, "unit_number": number, "player_ids": ids,
                "player_names": [p.get("resolved_name") or p.get("name") for p in members],
                "complete": len(ids) == size,
                "status": "complete" if len(ids) == size else "incomplete_projected_unit",
            })
    return groups


def _history_for_unit(report, team, target_date, kind, player_ids):
    expected = set(player_ids)
    totals = {"toi_seconds": 0, "games": set(), "shot_attempts_for": 0,
              "goals_for": 0, "shot_attempts_against": 0, "goals_against": 0}
    for game in report.get("games", []):
        try:
            game_date = date.fromisoformat(str(game.get("date", "")))
        except ValueError:
            continue
        if game_date >= target_date:
            continue
        if team not in {game.get("home"), game.get("away")}:
            continue
        deployment = game.get("unit_deployment")
        if not isinstance(deployment, dict) or deployment.get("status") != "measured":
            continue
        side = "home" if game.get("home") == team else "away"
        for row in deployment.get("units", []):
            if not isinstance(row, dict) or row.get("team_side") != side or row.get("unit_type") != kind:
                continue
            if set(str(x) for x in row.get("player_ids", [])) != expected:
                continue
            totals["toi_seconds"] += int(row.get("toi_seconds") or 0)
            totals["games"].add(str(game.get("game_id")))
            for metric in ("shot_attempts_for", "goals_for", "shot_attempts_against", "goals_against"):
                totals[metric] += int(row.get(metric) or 0)
    toi = totals["toi_seconds"]
    return {
        "status": "matched_prior_unit" if toi else "no_exact_prior_unit_match",
        "prior_game_count": len(totals["games"]),
        "prior_game_ids": sorted(totals["games"]),
        "toi_seconds": toi,
        **{key: value for key, value in totals.items()
           if key not in {"toi_seconds", "games"}},
        "shot_attempts_for_per_60": _rate(totals["shot_attempts_for"], toi),
        "goals_for_per_60": _rate(totals["goals_for"], toi),
        "shot_attempts_against_per_60": _rate(totals["shot_attempts_against"], toi),
        "goals_against_per_60": _rate(totals["goals_against"], toi),
    }


def build(rotowire, history, cutoff_utc):
    cutoff = _utc(cutoff_utc)
    if not isinstance(rotowire, dict) or rotowire.get("kind") != "nhl_rotowire_reconciled_pregame_v475":
        raise ValueError("Unexpected RotoWire evidence contract")
    if rotowire.get("official") is not False or rotowire.get("probabilities_modified") is not False:
        raise ValueError("RotoWire evidence must remain provider evidence")
    if not isinstance(history, dict) or history.get("kind") != "nhl_gamecenter_opponent_style_source_audit_v1":
        raise ValueError("Unexpected NHL unit-history contract")
    if history.get("line_pair_history", {}).get("same_day_outcomes_excluded") is not True:
        raise ValueError("Unit history must exclude same-day outcomes")
    created = history.get("created_at_utc")
    if not created or _utc(created) > cutoff:
        raise ValueError("Historical unit report was captured after forecast cutoff")
    result = []
    for game in rotowire.get("games", []):
        start = _utc(game.get("start_utc"))
        source_at = game.get("source", {}).get("captured_at_utc")
        if not source_at or _utc(source_at) >= start:
            continue
        target_date = start.date()
        sides = {}
        for team in (game.get("away"), game.get("home")):
            observation = game.get("teams", {}).get(team, {})
            units = _projected_units(observation)
            for unit in units:
                unit["historical_evidence"] = (
                    _history_for_unit(history, team, target_date,
                                      unit["unit_type"], unit["player_ids"])
                    if unit["complete"] else {"status": "incomplete_projected_unit"}
                )
            sides[team] = {
                "source": "RotoWire projected unit order reconciled to NHL roster IDs",
                "capture_status": observation.get("status"),
                "units": units,
            }
        result.append({
            "game_id": str(game.get("game_id")), "away": game.get("away"), "home": game.get("home"),
            "start_utc": game.get("start_utc"), "history_as_of_utc": created,
            "same_day_outcomes_excluded": True, "teams": sides,
            "probability_effect": False, "official": False,
            "limitations": [
                "The historical sample is an exact player-group match, not a matchup against today's opposing pair.",
                "Co-ice groups are inferred from historical shifts, not coach-assigned units.",
                "Historical rates are descriptive, uncalibrated, and do not change the forecast.",
            ],
        })
    return {
        "kind": "nhl_projected_unit_history_556",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "history_created_at_utc": created,
        "games": result, "probability_effect": False, "official": False,
    }

def main():
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser()
    parser.add_argument("--rotowire", required=True)
    parser.add_argument("--history", required=True)
    parser.add_argument("--cutoff-utc", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    rotowire = json.loads(Path(args.rotowire).read_text())
    history = json.loads(Path(args.history).read_text())
    result = build(rotowire, history, args.cutoff_utc)
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\\n")
    print(json.dumps({"games": len(result["games"]), "probability_effect": False}))


if __name__ == "__main__":
    main()
