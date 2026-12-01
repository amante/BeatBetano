"""Bounded NHL Gamecenter play-by-play coverage audit.

Downloads completed regular-season games only. The captured postgame event data
is evidence for future pregame features; it must never be used for the same
game's forecast. Raw responses are retained gzip-compressed with SHA-256 hashes.
"""
import argparse
import gzip
import hashlib
import json
import os
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from nhl.opponent_style_profile import game_profile, build_report as build_style_report
from nhl.line_pair_history import game_unit_metrics, attach_prior_unit_history

HOST = "https://api-web.nhle.com/v1"
SHIFT_HOST = "https://api.nhle.com/stats/rest/en"
MAX_RESPONSE_BYTES = 25_000_000
EVENT_TYPES = {
    "shot-on-goal", "missed-shot", "blocked-shot", "goal",
    "hit", "giveaway", "takeaway", "faceoff", "penalty",
}
FIELD_ALIASES = {
    "event_id": {"eventId", "id"},
    "event_type": {"typeDescKey", "typeCode"},
    "event_owner_team_id": {"eventOwnerTeamId"},
    "situation_code": {"situationCode", "homeSkaters", "awaySkaters"},
    "score_state": {"homeScore", "awayScore"},
    "period": {"periodDescriptor"},
    "time": {"timeInPeriod", "timeRemaining"},
    "x_coordinate": {"xCoord", "xCoordOrigin"},
    "y_coordinate": {"yCoord", "yCoordOrigin"},
    "shot_type": {"shotType"},
    "shooter": {"shootingPlayerId", "scoringPlayerId"},
    "goalie": {"goalieInNetId"},
    "rebound": {"rebound", "reboundFromEventId", "isRebound"},
    "on_ice": {"awayOnIce", "homeOnIce", "playersOnIce", "onIce"},
}


def fetch_json(url, timeout=25):
    request = Request(url, headers={
        "Accept": "application/json",
        "User-Agent": "BeatBetano-NHL-opponent-style-audit/1.0",
    })
    with urlopen(request, timeout=timeout) as response:
        raw = response.read(MAX_RESPONSE_BYTES + 1)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError("Official response exceeded size limit")
    return json.loads(raw), raw


def _nested_value(value, keys):
    for node in _walk(value):
        if not isinstance(node, dict):
            continue
        for key in keys:
            if node.get(key) is not None:
                return node[key]
    return None


def _clock_seconds(value):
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


def audit_shift_event_alignment(events, shifts, fixture):
    """Check whether shot shooters and goalies are present in same-time shifts."""
    by_side_period = {"home": {}, "away": {}}
    for shift in shifts:
        if not isinstance(shift, dict):
            continue
        team = shift.get("teamAbbrev")
        if team == fixture.get("home"):
            side = "home"
        elif team == fixture.get("away"):
            side = "away"
        else:
            team_id = str(shift.get("teamId"))
            if team_id == str(fixture.get("home_team_id")):
                side = "home"
            elif team_id == str(fixture.get("away_team_id")):
                side = "away"
            else:
                continue
        period = shift.get("period")
        try:
            period = int(period)
        except (TypeError, ValueError):
            continue
        start = _clock_seconds(shift.get("startTime"))
        end = _clock_seconds(shift.get("endTime"))
        player_id = shift.get("playerId")
        if start is None or end is None or end <= start or player_id is None:
            continue
        by_side_period[side].setdefault(period, []).append((start, end, str(player_id)))
    summary = {
        "shot_events": 0,
        "events_with_time_and_players": 0,
        "shooter_matches_active_shift": 0,
        "goalie_matches_opposing_shift": 0,
        "both_match": 0,
    }
    for event in events:
        if not isinstance(event, dict) or not _is_shot_event(event):
            continue
        summary["shot_events"] += 1
        descriptor = event.get("periodDescriptor")
        period = descriptor.get("number") if isinstance(descriptor, dict) else None
        if period is None:
            period = _nested_value(event, ("period",))
        try:
            period = int(period)
        except (TypeError, ValueError):
            continue
        event_time = _clock_seconds(_nested_value(event, ("timeInPeriod", "periodTime")))
        shooter = _nested_value(event, ("shootingPlayerId", "scoringPlayerId"))
        goalie = _nested_value(event, ("goalieInNetId",))
        if event_time is None or shooter is None or goalie is None:
            continue
        summary["events_with_time_and_players"] += 1
        active = {}
        for side in ("home", "away"):
            active[side] = {
                pid for start, end, pid in by_side_period[side].get(period, [])
                if start <= event_time < end
            }
        shooter_id, goalie_id = str(shooter), str(goalie)
        owner = _nested_value(event, ("eventOwnerTeamId",))
        if str(owner) == str(fixture.get("home_team_id")):
            attacking = "home"
        elif str(owner) == str(fixture.get("away_team_id")):
            attacking = "away"
        elif shooter_id in active["home"] and shooter_id not in active["away"]:
            attacking = "home"
        elif shooter_id in active["away"] and shooter_id not in active["home"]:
            attacking = "away"
        else:
            attacking = None
        if attacking is None:
            continue
        defending = "away" if attacking == "home" else "home"
        shooter_match = shooter_id in active[attacking]
        goalie_match = goalie_id in active[defending]
        summary["shooter_matches_active_shift"] += int(shooter_match)
        summary["goalie_matches_opposing_shift"] += int(goalie_match)
        summary["both_match"] += int(shooter_match and goalie_match)
    denominator = summary["events_with_time_and_players"]
    summary["both_match_rate"] = round(summary["both_match"] / denominator, 6) if denominator else None
    summary["status"] = "measurable" if denominator else "blocked_missing_event_ids_or_clock"
    summary["scope"] = "Shooter/goalie time alignment only; not full on-ice unit attribution."
    return summary


def capture_shift_chart(game_id, fixture, output_dir, events=None, position_by_player=None):
    """Capture official shifts for schema auditing; never infer same-game predictions."""
    limit = 1000
    start = 0
    total = None
    rows = []
    raw_pages = []
    urls = []
    try:
        while total is None or start < total:
            query = urlencode({
                "isAggregate": "false",
                "isGame": "false",
                "start": start,
                "limit": limit,
                "sort": json.dumps([
                    {"property": "period", "direction": "ASC"},
                    {"property": "shiftNumber", "direction": "ASC"},
                ], separators=(",", ":")),
                "cayenneExp": f"gameId={game_id}",
            })
            url = f"{SHIFT_HOST}/shiftcharts?{query}"
            payload, raw = fetch_json(url)
            raw_pages.append(raw)
            urls.append(url)
            data = payload.get("data")
            if not isinstance(data, list) or type(payload.get("total")) is not int:
                raise ValueError("Invalid NHL shift-chart response schema")
            if total is None:
                total = payload["total"]
            elif payload["total"] != total:
                raise ValueError("Shift-chart total changed during pagination")
            if len(data) > limit or (total and not data):
                raise ValueError("Incomplete NHL shift-chart pagination")
            rows.extend(data)
            start += len(data)
        if len(rows) != total:
            raise ValueError("Shift-chart row count mismatch")
        raw = b"\\n".join(raw_pages)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ValueError("Combined shift-chart response exceeded size limit")
        fields = set().union(*(set(row) for row in rows if isinstance(row, dict))) if rows else set()
        required = {"gameId", "playerId", "period", "startTime", "endTime", "duration"}
        if not ({"teamAbbrev", "teamId"} & fields):
            required.add("teamAbbrev or teamId")
        missing = sorted(key for key in required if key not in fields)
        distinct_players = len({str(row.get("playerId")) for row in rows if row.get("playerId") is not None})
        team_field = "teamAbbrev" if "teamAbbrev" in fields else "teamId" if "teamId" in fields else None
        team_counts = {}
        if team_field:
            for row in rows:
                value = row.get(team_field)
                if value is not None:
                    key = str(value)
                    team_counts[key] = team_counts.get(key, 0) + 1
        digest = hashlib.sha256(raw).hexdigest()
        raw_path = Path(output_dir) / f"{game_id}.json.gz"
        if rows:
            raw_path.parent.mkdir(parents=True, exist_ok=True)
            raw_path.write_bytes(gzip.compress(raw, mtime=0))
        return {
            "game_id": game_id,
            "status": "captured" if rows and not missing else "no_shifts" if not rows else "captured_schema_incomplete",
            "url": urls[0] if urls else None,
            "page_count": len(urls),
            "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
            "sha256": digest,
            "raw_file": str(raw_path) if rows else None,
            "row_count": len(rows),
            "distinct_players": distinct_players,
            "team_field": team_field,
            "team_counts": dict(sorted(team_counts.items())),
            "fields_present": sorted(fields),
            "required_fields_missing": missing,
            "event_alignment": audit_shift_event_alignment(events or [], rows, fixture),
            "unit_deployment": game_unit_metrics(events or [], rows, fixture, position_by_player),
            "fixture": {key: fixture.get(key) for key in ("date", "home", "away")},
        }
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as error:
        return {
            "game_id": game_id,
            "status": "fetch_or_schema_error",
            "url": urls[0] if urls else f"{SHIFT_HOST}/shiftcharts",
            "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
            "error": f"{type(error).__name__}: {str(error)[:240]}",
            "row_count": len(rows),
            "fixture": {key: fixture.get(key) for key in ("date", "home", "away")},
        }


def _walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def _player_positions(payload):
    """Read player positions from the official Gamecenter roster/boxscore shape."""
    result = {}
    for row in _walk(payload):
        if not isinstance(row, dict):
            continue
        player_id = row.get("playerId")
        position = row.get("positionCode", row.get("playerPosition", row.get("position")))
        if player_id is not None and isinstance(position, str) and position.strip():
            result[str(player_id)] = position.strip()
    by_game = payload.get("playerByGameStats") if isinstance(payload, dict) else None
    if isinstance(by_game, dict):
        for side in ("homeTeam", "awayTeam"):
            team = by_game.get(side)
            if not isinstance(team, dict):
                continue
            for group, position in (("forwards", "F"), ("defense", "D"),
                                    ("defensemen", "D"), ("goalies", "G")):
                players = team.get(group)
                if not isinstance(players, list):
                    continue
                for player in players:
                    if isinstance(player, dict) and player.get("playerId") is not None:
                        result[str(player["playerId"])] = position
    return result


def event_rows(payload):
    rows = payload.get("plays")
    if isinstance(rows, list) and all(isinstance(row, dict) for row in rows):
        return rows
    candidates = []
    for value in _walk(payload):
        if isinstance(value, dict) and (
            "eventId" in value or "typeDescKey" in value
        ) and any(key in value for key in ("details", "timeInPeriod", "periodDescriptor")):
            candidates.append(value)
    deduped = {}
    for row in candidates:
        key = row.get("eventId", row.get("id"))
        if key is not None:
            deduped[str(key)] = row
    return list(deduped.values())


def _all_keys(event):
    return {key for row in _walk(event) for key in row}


def _event_type(event):
    value = event.get("typeDescKey", event.get("typeCode", "unknown"))
    return str(value).strip().lower().replace("_", "-")


def _is_shot_event(event):
    kind = _event_type(event)
    return kind in {"shot-on-goal", "missed-shot", "blocked-shot", "goal"} or "shot" in kind


def audit(date_to, lookback_days=7, max_games=20, output_dir="nhl-opponent-style-audit"):
    if not 1 <= lookback_days <= 90:
        raise ValueError("lookback-days must be in 1..90")
    if not 1 <= max_games <= 1000:
        raise ValueError("max-games must be in 1..1000")
    end = date.fromisoformat(date_to)
    start = end - timedelta(days=lookback_days - 1)
    calendar_sources = []
    fixtures = []
    for offset in range(lookback_days):
        day = start + timedelta(days=offset)
        url = f"{HOST}/score/{day.isoformat()}"
        captured_at = datetime.now(timezone.utc).isoformat()
        try:
            payload, raw = fetch_json(url)
            captured_at = datetime.now(timezone.utc).isoformat()
            calendar_sources.append({
                "url": url,
                "sha256": hashlib.sha256(raw).hexdigest(),
                "retrieved_at_utc": captured_at,
            })
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as error:
            calendar_sources.append({
                "url": url, "retrieved_at_utc": captured_at,
                "error": f"{type(error).__name__}: {str(error)[:200]}",
            })
            continue
        for game in payload.get("games", []):
            if not isinstance(game, dict):
                continue
            if game.get("gameType") != 2 or game.get("gameState") not in {"OFF", "FINAL"}:
                continue
            gid = game.get("id")
            if type(gid) is not int or gid <= 0:
                continue
            home = game.get("homeTeam", {}).get("abbrev")
            away = game.get("awayTeam", {}).get("abbrev")
            home_id = game.get("homeTeam", {}).get("id")
            away_id = game.get("awayTeam", {}).get("id")
            if not home or not away or type(home_id) is not int or type(away_id) is not int:
                continue
            fixtures.append({
                "game_id": gid, "date": game.get("gameDate", day.isoformat()),
                "start_utc": game.get("startTimeUTC"), "home": home, "away": away,
                "home_team_id": home_id, "away_team_id": away_id,
                "home_goals": game.get("homeTeam", {}).get("score"),
                "away_goals": game.get("awayTeam", {}).get("score"),
            })
    fixtures.sort(key=lambda row: (row["date"], row["start_utc"] or "", row["game_id"]))
    selected = fixtures[-max_games:]
    root = Path(output_dir)
    raw_dir = root / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    games = []
    shift_charts = []
    shift_dir = root / "shifts"
    totals = Counter()
    type_counts = Counter()
    field_counts = Counter()
    event_counts = Counter()
    event_schema_keys = {}
    failures = []
    for fixture in selected:
        url = f"{HOST}/gamecenter/{fixture['game_id']}/play-by-play"
        retrieved = datetime.now(timezone.utc).isoformat()
        try:
            payload, raw = fetch_json(url)
            retrieved = datetime.now(timezone.utc).isoformat()
            rows = event_rows(payload)
            if not rows:
                raise ValueError("No recognizable event rows in play-by-play response")
            position_by_player = _player_positions(payload)
            position_source = "gamecenter_play_by_play" if position_by_player else None
            if not position_by_player:
                try:
                    boxscore, _ = fetch_json(f"{HOST}/gamecenter/{fixture['game_id']}/boxscore")
                    position_by_player = _player_positions(boxscore)
                    position_source = "gamecenter_boxscore" if position_by_player else "unavailable"
                except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError):
                    position_source = "unavailable"
            shift_result = capture_shift_chart(fixture["game_id"], fixture, shift_dir, rows, position_by_player)
            shift_charts.append(shift_result)
            digest = hashlib.sha256(raw).hexdigest()
            raw_path = raw_dir / f"{fixture['game_id']}.json.gz"
            raw_path.write_bytes(gzip.compress(raw, mtime=0))
            per_game = Counter()
            kinds = Counter()
            for event in rows:
                keys = _all_keys(event)
                kind = _event_type(event)
                kinds[kind] += 1
                event_schema_keys.setdefault(kind, set()).update(keys)
                per_game["events"] += 1
                if _is_shot_event(event):
                    per_game["shot_events"] += 1
                    for field, aliases in FIELD_ALIASES.items():
                        if aliases & keys:
                            per_game["shot_" + field] += 1
                for field, aliases in FIELD_ALIASES.items():
                    if aliases & keys:
                        per_game["any_" + field] += 1
            style_profile = game_profile(fixture, rows)
            record = {
                **fixture, "status": "captured", "url": url,
                "team_style_profile": style_profile,
                "retrieved_at_utc": retrieved, "sha256": digest,
                "raw_file": str(raw_path.relative_to(root)),
                "response_bytes": len(raw), "event_count": len(rows),
                "event_types": dict(sorted(kinds.items())),
                "field_coverage": dict(sorted(per_game.items())),
                "top_level_keys": sorted(payload.keys()) if isinstance(payload, dict) else [],
                "shift_chart": shift_result,
                "position_source": position_source,
                "unit_deployment": shift_result.get("unit_deployment"),
            }
            games.append(record)
            totals.update(per_game)
            type_counts.update(kinds)
            for field in FIELD_ALIASES:
                if per_game.get("shot_" + field):
                    event_counts[field] += 1
        except (HTTPError, URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as error:
            failures.append({
                **fixture, "url": url, "retrieved_at_utc": retrieved,
                "status": "fetch_or_schema_error",
                "error": f"{type(error).__name__}: {str(error)[:240]}",
            })
    unit_history_summary = attach_prior_unit_history(games)
    style_report = build_style_report([row["team_style_profile"] for row in games])
    report = {
        "kind": "nhl_gamecenter_opponent_style_source_audit_v1",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "date_window": {"from": start.isoformat(), "through": end.isoformat()},
        "sample_limit": max_games,
        "completed_regular_season_games_found": len(fixtures),
        "games_selected": len(selected),
        "games_captured": len(games),
        "games_failed": len(failures),
        "event_count": sum(row["event_count"] for row in games),
        "event_type_counts": dict(sorted(type_counts.items())),
        "event_field_names": {key: sorted(value) for key, value in sorted(event_schema_keys.items())},
        "games_with_shot_fields": dict(sorted(event_counts.items())),
        "field_names_under_review": {key: sorted(value) for key, value in FIELD_ALIASES.items()},
        "calendar_sources": calendar_sources,
        "games": games,
        "shift_charts": shift_charts,
        "shift_chart_games_captured": sum(row["status"] == "captured" for row in shift_charts),
        "shift_chart_games_schema_incomplete": sum(row["status"] == "captured_schema_incomplete" for row in shift_charts),
        "shift_chart_games_failed": sum(row["status"] == "fetch_or_schema_error" for row in shift_charts),
        "shift_chart_total_rows": sum(row.get("row_count", 0) for row in shift_charts),
        "line_pair_history": unit_history_summary,
        "shift_event_alignment": {
            "games_measurable": sum((row.get("event_alignment") or {}).get("status") == "measurable" for row in shift_charts),
            "shot_events_with_time_and_players": sum((row.get("event_alignment") or {}).get("events_with_time_and_players", 0) for row in shift_charts),
            "both_match": sum((row.get("event_alignment") or {}).get("both_match", 0) for row in shift_charts),
            "both_match_rate": round(
                sum((row.get("event_alignment") or {}).get("both_match", 0) for row in shift_charts)
                / max(1, sum((row.get("event_alignment") or {}).get("events_with_time_and_players", 0) for row in shift_charts)), 6
            ),
        },
        "team_style_profile": style_report,
        "failures": failures,
        "limitations": [
            "These are postgame observations; use them only as features for later games.",
            "Field presence is an inventory, not a claim that every NHL event is classified correctly.",
            "Only position-identified complete 5v5 groups are described; inferred co-ice groups are not coach-assigned lines, rates are not calibrated, and same-day results are excluded from earlier-game references.",
            "An absent rebound or on-ice field is reported as unavailable, never imputed.",
            "NHL EDGE public pages are curated outputs; this audit does not scrape or infer undocumented bulk exports.",
        ],
    }
    root.mkdir(parents=True, exist_ok=True)
    report_path = root / "report.json"
    report_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    lines = [
        "# NHL opponent-style source audit",
        "",
        f"- Ventana revisada: {start.isoformat()} a {end.isoformat()}",
        f"- Partidos regulares finalizados encontrados: {len(fixtures)}",
        f"- Seleccionados / capturados / fallidos: {len(selected)} / {len(games)} / {len(failures)}",
        f"- Eventos capturados: {report['event_count']}",
        "",
        "## Tipos de evento",
        "",
    ]
    lines.extend(f"- {key}: {value}" for key, value in sorted(type_counts.items()))
    lines.extend(["", "### Campos efectivos por tipo de evento", ""])
    for kind, keys in sorted(event_schema_keys.items()):
        if "shot" in kind or kind == "goal":
            lines.append(f"- {kind}: {', '.join(sorted(keys))}")
    lines.extend(["", "## Campos observados en eventos de tiro", ""])
    for field in FIELD_ALIASES:
        lines.append(f"- {field}: presente en {event_counts.get(field, 0)} de {len(games)} partidos capturados")
    lines.extend([
        "", "## Partidos capturados", "",
        "| Fecha | ID | Partido | Eventos | Tiros/eventos tiro |",
        "|---|---:|---|---:|---:|",
    ])
    for row in games:
        lines.append(
            f"| {row['date']} | {row['game_id']} | {row['away']} @ {row['home']} | "
            f"{row['event_count']} | {row['field_coverage'].get('shot_events', 0)} |"
        )
    lines.extend(["", "## Alineación temporal entre tiros y shift charts", ""])
    alignment = report["shift_event_alignment"]
    lines.append(f"- Eventos de tiro con hora e IDs: {alignment['shot_events_with_time_and_players']}")
    lines.append(f"- Coinciden tirador y arquero en los turnos activos: {alignment['both_match']} ({alignment['both_match_rate']:.1%})")
    lines.append("- Esta revisión no identifica todavía el trío ofensivo ni la pareja defensiva.")
    unit_summary = report["line_pair_history"]
    lines.extend(["", "## Despliegue histórico de líneas y parejas", ""])
    lines.append(f"- Partidos con ventanas 5v5 y posiciones identificables: {unit_summary['games_with_measured_5v5_units']}")
    lines.append(f"- Partidos con evidencia de unidades en fechas previas: {unit_summary['games_with_prior_unit_data']}")
    lines.append("- Métricas: TOI compartido y tiros/goles a favor y en contra por 60 minutos.")
    lines.append("- Solo evidencia descriptiva de turnos simultáneos; no modifica porcentajes ni certifica química o supresión.")
    lines.extend(["", "## Perfil descriptivo de ataque y defensa", ""])
    lines.append("Este perfil es pospartido y no modifica probabilidades.")
    lines.append("")
    lines.append("| Equipo | PJ | Ataque: a puerta / fallados / bloqueados / goles | Defensa: permitidos / fallados / bloqueados / goles | Ataque <25 ft / ubicados |")
    lines.append("|---|---:|---:|---:|---:|")
    for team, profile in sorted(style_report["teams"].items()):
        attack = profile["attack"]
        defense = profile["defense_allowed"]
        lines.append(
            f"| {team} | {attack['games']} | "
            f"{attack['shots_on_goal']} / {attack['missed_shots']} / {attack['blocked_shot_events']} / {attack['goals']} | "
            f"{defense['shots_on_goal']} / {defense['missed_shots']} / {defense['blocked_shot_events']} / {defense['goals']} | "
            f"{attack['distance_bins_ft'].get('0-25', 0)} / {attack['located_unblocked_shots']} |"
        )
    goal_checks = [
        (game, team, profile.get("goal_attribution_check", {}))
        for game in style_report["games"]
        for team, profile in game.get("team_profiles", {}).items()
    ]
    checked_goals = [check for _, _, check in goal_checks if check.get("matches_scoreboard") is not None]
    matched_goals = sum(check["matches_scoreboard"] is True for check in checked_goals)
    lines.extend(["", "## Validación de atribución de goles", ""])
    lines.append(f"- Equipos comparables contra el marcador oficial: {matched_goals} de {len(checked_goals)}")
    mismatches = [(game, team, check) for game, team, check in goal_checks
                  if check.get("matches_scoreboard") is False]
    if mismatches:
        lines.extend(["", "| Partido | Equipo | Goles PBP | Marcador oficial |", "|---|---|---:|---:|"])
        for game, team, check in mismatches:
            lines.append(
                f"| {game['away']} @ {game['home']} | {team} | "
                f"{check['play_by_play_goals']} | {check['official_final_goals']} |"
            )
    else:
        lines.append("- Sin discrepancias entre los goles atribuidos y el marcador oficial.")
    coordinate_rows = [row["team_style_profile"].get("coordinate_diagnostics", {}) for row in games]
    x_values = [value for row in coordinate_rows for value in (row.get("x_min"), row.get("x_max")) if value is not None]
    y_values = [value for row in coordinate_rows for value in (row.get("y_min"), row.get("y_max")) if value is not None]
    lines.extend(["", "## Diagnóstico de coordenadas", ""])
    lines.append(f"- Rango X observado: {min(x_values) if x_values else 'sin dato'} a {max(x_values) if x_values else 'sin dato'}")
    lines.append(f"- Rango Y observado: {min(y_values) if y_values else 'sin dato'} a {max(y_values) if y_values else 'sin dato'}")
    lines.append("- Las unidades y orientación de coordenadas siguen sin verificarse; los bins de distancia son solo descriptivos.")
    lines.extend(["", "## Límites", ""])
    lines.extend(f"- {item}" for item in report["limitations"])
    lines.extend(f"- {item}" for item in style_report["limitations"])
    markdown = "\n".join(lines) + "\n"
    (root / "report.md").write_text(markdown, encoding="utf-8")
    summary_path = Path(os.environ["GITHUB_STEP_SUMMARY"]) if os.environ.get("GITHUB_STEP_SUMMARY") else None
    if summary_path:
        with summary_path.open("a", encoding="utf-8") as summary:
            summary.write(markdown)
    print(markdown)
    print(json.dumps({
        "games_found": len(fixtures), "games_selected": len(selected),
        "games_captured": len(games), "games_failed": len(failures),
        "shift_charts_captured": report["shift_chart_games_captured"], "shift_chart_failures": report["shift_chart_games_failed"],
        "shift_rows": report["shift_chart_total_rows"], "events": report["event_count"], "output": str(report_path),
    }))
    if not games:
        raise RuntimeError("No play-by-play games were captured; inspect failures in report.json")
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--date-to", default=(date.today() - timedelta(days=1)).isoformat())
    parser.add_argument("--lookback-days", type=int, default=90)
    parser.add_argument("--max-games", type=int, default=1000)
    parser.add_argument("--output-dir", default="nhl-opponent-style-audit")
    args = parser.parse_args()
    audit(args.date_to, args.lookback_days, args.max_games, args.output_dir)


if __name__ == "__main__":
    main()
