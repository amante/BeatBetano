"""Attach strictly prior 5v5 trio/pair deployment evidence to an NHL slate.

This is historical team evidence only. It is not joined to today's projected
lines, does not identify a confirmed roster, and never adjusts probabilities.
"""
from collections import defaultdict
from datetime import date, datetime, timezone


def _utc(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must include timezone")
    return parsed.astimezone(timezone.utc)


def _rate(count, toi_seconds):
    return round(count * 3600 / toi_seconds, 4) if toi_seconds else None


def _team_history(report, team, target_date):
    totals = {}
    measured_games = set()
    for game in report.get("games", []):
        try:
            game_date = date.fromisoformat(str(game.get("date", "")))
        except ValueError:
            continue
        if game_date >= target_date:
            continue
        deployment = game.get("unit_deployment")
        if not isinstance(deployment, dict) or deployment.get("status") != "measured":
            continue
        game_id = str(game.get("game_id", ""))
        side = "home" if game.get("home") == team else "away" if game.get("away") == team else None
        if side is None:
            continue
        team_units = [
            row for row in deployment.get("units", [])
            if isinstance(row, dict) and row.get("team_side") == side
        ]
        if not team_units:
            continue
        measured_games.add(game_id)
        for unit in team_units:
            kind = unit.get("unit_type")
            ids = tuple(sorted(str(value) for value in unit.get("player_ids", [])))
            if kind not in {"forward_trio", "defensive_pair"} or not ids:
                continue
            key = (kind, ids)
            value = totals.setdefault(key, {
                "toi_seconds": 0,
                "game_ids": set(),
                "shot_attempts_for": 0,
                "goals_for": 0,
                "shot_attempts_against": 0,
                "goals_against": 0,
            })
            value["toi_seconds"] += int(unit.get("toi_seconds") or 0)
            value["game_ids"].update(str(item) for item in unit.get("sample_games", [game_id]))
            for metric in ("shot_attempts_for", "goals_for", "shot_attempts_against", "goals_against"):
                value[metric] += int(unit.get(metric) or 0)

    summary = {}
    top_units = {}
    for kind in ("forward_trio", "defensive_pair"):
        groups = []
        toi = 0
        metrics = {key: 0 for key in (
            "shot_attempts_for", "goals_for", "shot_attempts_against", "goals_against"
        )}
        for (unit_kind, player_ids), value in totals.items():
            if unit_kind != kind:
                continue
            toi += value["toi_seconds"]
            for metric in metrics:
                metrics[metric] += value[metric]
            groups.append({
                "player_ids": list(player_ids),
                "prior_game_count": len(value["game_ids"]),
                "prior_game_ids": sorted(value["game_ids"]),
                "toi_seconds": value["toi_seconds"],
                **{metric: value[metric] for metric in metrics},
                "shot_attempts_for_per_60": _rate(value["shot_attempts_for"], value["toi_seconds"]),
                "goals_for_per_60": _rate(value["goals_for"], value["toi_seconds"]),
                "shot_attempts_against_per_60": _rate(value["shot_attempts_against"], value["toi_seconds"]),
                "goals_against_per_60": _rate(value["goals_against"], value["toi_seconds"]),
            })
        groups.sort(key=lambda row: (-row["toi_seconds"], row["player_ids"]))
        summary[kind] = {
            "group_count": len(groups),
            "shared_toi_seconds": toi,
            "shot_attempts_for": metrics["shot_attempts_for"],
            "goals_for": metrics["goals_for"],
            "shot_attempts_against": metrics["shot_attempts_against"],
            "goals_against": metrics["goals_against"],
            "shot_attempts_for_per_60": _rate(metrics["shot_attempts_for"], toi),
            "goals_for_per_60": _rate(metrics["goals_for"], toi),
            "shot_attempts_against_per_60": _rate(metrics["shot_attempts_against"], toi),
            "goals_against_per_60": _rate(metrics["goals_against"], toi),
        }
        top_units[kind] = groups[:3]

    return {
        "team": team,
        "status": "measured" if measured_games else "no_prior_measured_units",
        "measured_prior_games": len(measured_games),
        "forward_trio_history": summary["forward_trio"],
        "defensive_pair_history": summary["defensive_pair"],
        "top_historical_groups_by_shared_toi": top_units,
        "current_projected_lineup_joined": False,
    }


def attach_game_history(report, target_date, home, away, forecast_as_of):
    target = date.fromisoformat(str(target_date))
    if not isinstance(report, dict):
        return {
            "status": "backfill_unavailable",
            "target_game_date_exclusive": target.isoformat(),
            "same_day_results_excluded": True,
            "probability_effect": False,
            "current_projected_lineup_joined": False,
            "home": {"team": home, "status": "unavailable"},
            "away": {"team": away, "status": "unavailable"},
        }
    created_at = report.get("created_at_utc")
    if not created_at:
        raise ValueError("Backfill report is missing its capture timestamp")
    if _utc(created_at) > _utc(forecast_as_of):
        raise ValueError("Backfill report was captured after forecast cutoff")
    if report.get("kind") != "nhl_gamecenter_opponent_style_source_audit_v1":
        raise ValueError("Unexpected NHL backfill report")
    if report.get("line_pair_history", {}).get("same_day_outcomes_excluded") is not True:
        raise ValueError("Backfill report does not confirm same-day exclusion")
    home_history = _team_history(report, home, target)
    away_history = _team_history(report, away, target)
    has_evidence = home_history["measured_prior_games"] > 0 or away_history["measured_prior_games"] > 0
    return {
        "status": "descriptive_prior_only" if has_evidence else "no_prior_measured_units",
        "source_created_at_utc": created_at,
        "source_window": report.get("date_window"),
        "target_game_date_exclusive": target.isoformat(),
        "same_day_results_excluded": True,
        "probability_effect": False,
        "current_projected_lineup_joined": False,
        "home": home_history,
        "away": away_history,
        "limitations": [
            "Historical groups are inferred from co-occurring 5v5 shifts, not official coach-assigned lines.",
            "Historical groups are not joined to the current projected or confirmed lineup.",
            "Descriptive rates are not calibrated and do not change win probabilities or goal projections.",
        ],
    }


def _fmt(value):
    return "—" if value is None else f"{value:.2f}"


def markdown_for_slate(slate):
    lines = [
        "## NHL · Historial 5v5 de tríos y parejas",
        "",
        "Solo partidos anteriores a la jornada; no es la alineación actual y no modifica porcentajes.",
        "",
        "| Partido | Equipo | PJ 5v5 medibles | Tríos GF/60 | Tríos GA/60 | Parejas GF/60 | Parejas GA/60 |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for game in slate.get("events", []):
        evidence = game.get("line_pair_history_evidence") or {}
        for side in ("away", "home"):
            team = evidence.get(side, {})
            trio = team.get("forward_trio_history", {})
            pair = team.get("defensive_pair_history", {})
            lines.append(
                f"| {game.get('away_team')} @ {game.get('home_team')} | {team.get('team', '—')} | "
                f"{team.get('measured_prior_games', 0)} | {_fmt(trio.get('goals_for_per_60'))} | "
                f"{_fmt(trio.get('goals_against_per_60'))} | {_fmt(pair.get('goals_for_per_60'))} | "
                f"{_fmt(pair.get('goals_against_per_60'))} |"
            )
    if len(lines) == 6:
        lines.extend(["| — | — | 0 | — | — | — | — |"])
    lines.extend([
        "",
        "Los grupos identifican jugadores por IDs de NHL; este reporte aún no reconcilia nombres ni los proyectados para hoy.",
        "Uso descriptivo pregame con corte por fecha. Sin ajuste al modelo ni certificación predictiva.",
    ])
    return "\n".join(lines) + "\n"
