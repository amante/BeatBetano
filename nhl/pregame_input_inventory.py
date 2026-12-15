"""Fixture-level audit of captured NHL pregame inputs and data gaps.

This is a transparency/readiness artifact. It does not calculate or promote
probabilities and never labels contextual evidence as a model feature.
"""
import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from nhl.pulso_pregame_v7 import parse_utc
from multisport.module_effects import build_effect, stable_module_id
from multisport.source_quality import assess_source_quality


SUGGESTED = {
    "venue": "https://api-web.nhle.com/v1/schedule/",
    "goalie": "https://www.rotowire.com/hockey/nhl-lineups.php",
    "lines": "https://www.nhl.com/news/nhl-lineup-projections-2026-27-season",
    "injuries": "https://www.rotowire.com/hockey/nhl-lineups.php",
    "player_form": "https://api-web.nhle.com/v1/player/",
    "travel_leg": "https://api-web.nhle.com/v1/club-schedule-season/",
    "rivalry": "https://api-web.nhle.com/v1/standings/",
    "special_teams": "https://api.nhle.com/stats/rest/en/team/",
    "officials": "https://api-web.nhle.com/v1/gamecenter/",
}


def read(path):
    return json.loads(Path(path).read_text()) if path else None


def read_forecasts(directory):
    if not directory:
        return {}
    records = {}
    for path in sorted(Path(directory).glob("*.json")):
        item = read(path)
        record = item.get("record", {}) if isinstance(item, dict) else {}
        if record.get("market") != "ml":
            continue
        gid = str(record.get("game_id"))
        if gid in records:
            raise ValueError("Duplicate frozen ML forecast")
        records[gid] = record
    return records


def index(rows, key="game_id"):
    if not isinstance(rows, list):
        return {}
    result = {}
    for row in rows:
        gid = str(row[key])
        if gid in result:
            raise ValueError("Duplicate game ID in source")
        result[gid] = row
    return result


def _source(url=None, captured=None):
    return {"url": url, "captured_at_utc": captured}


def _evidence_certainty(value, status):
    """Expose provider certainty without promoting it to independent confirmation."""
    reported=set()
    independent=False
    stack=[value]
    while stack:
        node=stack.pop()
        if isinstance(node, dict):
            for key in ("reported_status", "provider_status", "status_observation", "level"):
                item=node.get(key)
                if isinstance(item, str) and item.strip():
                    reported.add(item.strip().upper())
            independent |= any(node.get(key) is True for key in
                               ("independent_confirmation", "independently_confirmed",
                                "confirmacion_independiente", "officially_confirmed"))
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    if independent:
        level="independently_confirmed"
    elif "CONFIRMED" in reported:
        level="provider_reported_confirmed"
    elif reported.intersection({"LIKELY", "EXPECTED", "PROBABLE"}):
        level="provider_reported_probable"
    elif reported.intersection({"OUT", "IR", "IR-LT", "IR-NR", "DOUBTFUL"}):
        level="provider_reported_unavailable"
    elif status in ("captured", "partial"):
        level="observed_not_independently_confirmed"
    else:
        level=status
    return {"level":level,"reported_statuses":sorted(reported),
            "independent_confirmation":independent}


def _row(label, category, status, value, source=None, used=False,
         use_note="Evidencia capturada; no se integró a una probabilidad.",
         gap=None, suggested_source_url=None, probability_scope=None):
    source_row=source or _source()
    entered=bool(used)
    if probability_scope is None and entered:
        probability_scope=("base" if label=="Historial previo usado por el baseline"
                           else "experimental")
    if probability_scope not in (None, "base", "experimental"):
        raise ValueError("Unknown probability scope")
    if not entered and probability_scope is not None:
        raise ValueError("An unapplied input cannot claim a probability scope")
    status_map={"missing":"missing","blocked":"blocked","partial":"captured_not_used",
                 "not_applicable":"not_applicable"}
    effect_status=("applied_baseline" if entered and probability_scope=="base" else
                   "applied_experimental" if entered and probability_scope=="experimental" else
                   status_map.get(status,"captured_not_used"))
    effect_data=value.get("model_effect",{}) if isinstance(value,dict) else {}
    before=effect_data.get("probability_before",effect_data.get(
        "baseline_probability_home",effect_data.get("baseline_ml_home")))
    after=effect_data.get("probability_after",effect_data.get(
        "scenario_probability_home",effect_data.get("scenario_ml_home")))
    if before is None or after is None:
        before=after=None
    market_map={
        "forecast":["moneyline"], "travel_leg":["moneyline"],
        "goalie":["moneyline","regulation","plus3"],
        "lines":["moneyline","regulation","plus3"],
        "injuries":["moneyline","regulation","plus3"],
        "special_teams":["moneyline","regulation","plus3"],
        "rivalry":["moneyline","regulation","plus3"],
    }
    module_effect=build_effect(
        stable_module_id(category+"_"+label), effect_status,
        entered_prediction=entered,
        target_markets=market_map.get(category,[]),
        probability_before=before,probability_after=after,
        evidence=source_row,
        validation_state="experimental" if effect_status=="applied_experimental" else "not_evaluated",
        reason=gap or use_note,
    )
    return {
        "label": label,
        "category": category,
        "status": status,
        "value": value,
        "source": source_row,
        "used_in_base_probability": entered and probability_scope=="base",
        "used_in_experimental_probability": entered and probability_scope=="experimental",
        "probability_scope": probability_scope,
        "evidence_certainty": _evidence_certainty(value,status),
        "module_effect": module_effect,
        "use_note": use_note,
        "gap": gap,
        "suggested_source_url": suggested_source_url if suggested_source_url is not None else SUGGESTED.get(category) if status != "captured" else None,
    }


def _identity_matches(row, fixture):
    return all(str(row.get(k)) == str(fixture.get(k)) for k in ("home", "away", "start_utc"))


def build(report, schedule, pregame, lineups, schedule_context, team_form,
          special_teams, exposure, minute_ml, publication, run_id, as_of,
          training_records=None, rotowire=None, projected_lineups=None):
    if report.get("data_kind") != "source_readiness_only" or report.get("official_predictions") != 0:
        raise ValueError("Expected a source-readiness NHL report")
    now = parse_utc(as_of)
    fixtures = {str(g["game_id"]): g for g in report.get("games", [])}
    if len(fixtures) != len(report.get("games", [])):
        raise ValueError("Duplicate report fixture")
    scheduled = index(schedule.get("fixtures", [])) if schedule else {}
    pre = index(pregame.get("games", [])) if pregame else {}
    line = index(lineups.get("records", [])) if lineups else {}
    contexts = index(schedule_context.get("games", [])) if schedule_context else {}
    forms = index(team_form.get("games", [])) if team_form else {}
    absences = index(exposure.get("games", [])) if exposure else {}
    scenarios = index(minute_ml.get("games", [])) if minute_ml else {}
    published = index(publication.get("games", [])) if publication else {}
    rotowire_games = index(rotowire.get("games", [])) if rotowire else {}
    projected_lineup_games = index(projected_lineups.get("games", [])) if projected_lineups else {}
    training_records = training_records or {}
    if publication and str(publication.get("run_id")) != str(run_id):
        published = {}
    team_special = special_teams.get("teams", {}) if special_teams else {}
    games = []

    for gid, fixture in fixtures.items():
        game = {"game_id": gid, "home": fixture["home"], "away": fixture["away"],
                "start_utc": fixture["start_utc"], "as_of_utc": as_of, "groups": []}
        sched = scheduled.get(gid)
        if sched and not _identity_matches({"home": sched.get("home"), "away": sched.get("away"),
                                             "start_utc": sched.get("scheduled_start")}, fixture):
            sched = None
        rows = []
        start = parse_utc(fixture["start_utc"])
        base_prediction = published.get(gid)
        if base_prediction and not _identity_matches(base_prediction, fixture): base_prediction = None
        rotowire_game = rotowire_games.get(gid)
        if rotowire_game and (not _identity_matches(rotowire_game, fixture) or
                              not rotowire_game.get("source", {}).get("captured_at_utc") or
                              parse_utc(rotowire_game["source"]["captured_at_utc"]) >= start):
            rotowire_game = None
        if sched and parse_utc(schedule.get("captured_at", "1970-01-01T00:00:00Z")) >= start:
            sched = None
        # The NHL calendar fixture is the authority for local time and venue.
        if sched:
            venue = sched.get("venue")
            rows.append(_row("Hora y recinto", "venue", "captured" if venue else "partial",
                             {"start_utc": fixture["start_utc"], "venue": venue,
                              "home_team": fixture["home"]},
                             _source(schedule.get("source_urls", [None])[0] if schedule.get("source_urls") else None,
                                     schedule.get("captured_at")),
                             gap=None if venue else "El calendario no entregó el recinto."))
        else:
            rows.append(_row("Hora y recinto", "venue", "missing",
                             {"start_utc": fixture["start_utc"], "venue": None},
                             gap="No se pudo unir el calendario oficial a este partido."))

        pregame_game = pre.get(gid)
        if pregame_game and (not _identity_matches(pregame_game, fixture) or parse_utc(pregame_game.get("feature_as_of_utc", "1970-01-01T00:00:00Z")) >= start):
            pregame_game = None
        line_game = line.get(gid)
        if line_game and (not _identity_matches(line_game, fixture) or parse_utc(line_game.get("frozen_at_utc", "1970-01-01T00:00:00Z")) >= start):
            line_game = None
        projected_game = projected_lineup_games.get(gid)
        projected_as_of = (projected_game or {}).get("feature_as_of_utc") or (projected_lineups or {}).get("as_of_utc")
        if projected_game and (not _identity_matches(projected_game, fixture) or not projected_as_of or parse_utc(projected_as_of) >= start):
            projected_game = None

        # NHL.com is the primary source for projected lines and defensive pairs.
        # RotoWire supplements goalie, availability and special-team observations.
        sides = {}
        if pregame_game or rotowire_game or projected_game:
            for team in (fixture["away"], fixture["home"]):
                side = (pregame_game or {}).get("teams", {}).get(team, {})
                lineup_side = (projected_game or {}).get("teams", {}).get(team) or side
                proj = lineup_side.get("projected") or {}
                rw_side = (rotowire_game or {}).get("teams", {}).get(team, {})
                rw_source = (rotowire or {}).get("source", {})
                rw_players = rw_side.get("players", []) if rw_side.get("capture_status") == "captured" else []
                rw_forwards = [p for p in rw_players if p.get("position_observation") in ("C", "LW", "RW")]
                rw_defense = [p for p in rw_players if p.get("position_observation") in ("LD", "RD")]
                use_rw_roster = bool(rw_players)
                use_rw_forwards, use_rw_defense = bool(rw_forwards), bool(rw_defense)
                forwards, defense = proj.get("forwards"), proj.get("defense")
                editorial = ((projected_game or {}).get("editorial_source")
                             or lineup_side.get("lineup_source")
                             or (pregame_game or {}).get("editorial_source") or {})
                source_url = rw_source.get("url") if use_rw_roster else editorial.get("url")
                source_at = rw_source.get("captured_at_utc") if use_rw_roster else (pregame_game or {}).get("feature_as_of_utc")
                goalie = rw_side.get("goalie") if rw_side.get("capture_status") == "captured" else None
                goalie_names = ([goalie.get("resolved_name") or goalie.get("name")] if goalie and goalie.get("name") else
                                [p.get("name") for p in (proj.get("goalies") or []) if p.get("name")])
                goalie_status = goalie.get("reported_status") if goalie else side.get("goalie_provider_status")
                rw_injuries = rw_side.get("injuries") or {}
                use_rw_injuries = rw_side.get("capture_status") == "captured" and rw_injuries.get("status") == "observed"
                injuries = rw_injuries.get("players") if use_rw_injuries else proj.get("injuries")
                injury_source_url = rw_source.get("url") if use_rw_injuries else editorial.get("url")
                injury_source_at = rw_source.get("captured_at_utc") if use_rw_injuries else (pregame_game or {}).get("feature_as_of_utc")
                scratches = proj.get("scratches")
                captured_at = source_at
                source_url = source_url or side.get("goalie_source")
                sides[team] = side
                if use_rw_roster:
                    captured_at, source_url = rw_source.get("captured_at_utc"), rw_source.get("url")
                def unit_measure(units, expected_units, expected_players):
                    if not isinstance(units, list):
                        units = []
                    captured = sum(len(unit) for unit in units if isinstance(unit, list))
                    resolved = sum(1 for unit in units if isinstance(unit, list) for person in unit
                                   if isinstance(person, dict) and person.get("identity_resolved") is True
                                   and person.get("player_id") is not None)
                    complete = len(units) == expected_units and captured == expected_players and resolved == expected_players
                    return {"captured": captured, "resolved": resolved, "expected": expected_players,
                            "unit_count": len(units), "expected_units": expected_units, "complete": complete}
                editorial_url = editorial.get("url")
                editorial_at = (projected_as_of or (pregame_game or {}).get("feature_as_of_utc"))
                attack_measure = unit_measure(forwards, 4, 12)
                attack_uses_nhl = bool(forwards)
                attack_source = _source(editorial_url, editorial_at) if attack_uses_nhl else _source(rw_source.get("url"), rw_source.get("captured_at_utc"))
                attack = {"team": team, "projected_lines": forwards if attack_uses_nhl else None,
                          "players": None if attack_uses_nhl else (rw_forwards or None),
                          "source_grouping": "NHL.com · delanteros organizados por línea" if attack_uses_nhl else "RotoWire · jugadores por posición, sin trios de línea",
                          "coverage": attack_measure if attack_uses_nhl else None,
                          "complete": attack_measure["complete"] if attack_uses_nhl else False}
                attack_status = ("captured" if attack_measure["complete"] else "partial") if attack_uses_nhl else "partial" if rw_forwards else "missing"
                attack_gap = (None if attack_measure["complete"] else
                              f"NHL.com: {attack_measure['captured']}/{attack_measure['expected']} plazas capturadas y "
                              f"{attack_measure['resolved']}/{attack_measure['expected']} identidades resueltas; "
                              "se conservan las líneas conocidas y no se sustituyen por una lista sin agrupación.") if attack_uses_nhl else (
                              "NHL.com no entregó líneas para este equipo; RotoWire sólo permite mostrar jugadores por posición." if rw_forwards else
                              "No hay líneas proyectadas capturadas en las fuentes pregame.")
                rows.append(_row("Delanteros / líneas de ataque", "lines", attack_status,
                                 attack, attack_source, gap=attack_gap))
                defense_measure = unit_measure(defense, 3, 6)
                defense_uses_nhl = bool(defense)
                defense_source = _source(editorial_url, editorial_at) if defense_uses_nhl else _source(rw_source.get("url"), rw_source.get("captured_at_utc"))
                defense_value = {"team": team, "projected_pairs": defense if defense_uses_nhl else None,
                                 "players": None if defense_uses_nhl else (rw_defense or None),
                                 "source_grouping": "NHL.com · pares defensivos" if defense_uses_nhl else "RotoWire · defensores por posición, sin pares",
                                 "coverage": defense_measure if defense_uses_nhl else None,
                                 "complete": defense_measure["complete"] if defense_uses_nhl else False}
                defense_status = ("captured" if defense_measure["complete"] else "partial") if defense_uses_nhl else "partial" if rw_defense else "missing"
                defense_gap = (None if defense_measure["complete"] else
                               f"NHL.com: {defense_measure['captured']}/{defense_measure['expected']} plazas capturadas y "
                               f"{defense_measure['resolved']}/{defense_measure['expected']} identidades resueltas; "
                               "se conservan los pares conocidos y no se sustituyen por una lista sin agrupación.") if defense_uses_nhl else (
                               "NHL.com no entregó pares para este equipo; RotoWire sólo permite mostrar defensores por posición." if rw_defense else
                               "No hay pares defensivos proyectados capturados en las fuentes pregame.")
                rows.append(_row("Pares defensivos", "lines", defense_status,
                                 defense_value, defense_source, gap=defense_gap))
                for pp_label, pp_key in (("Power play 1", "power_play_1"), ("Power play 2", "power_play_2")):
                    unit = rw_side.get(pp_key) or {}
                    pp_players = unit.get("players") if unit.get("status") == "observed" else None
                    rows.append(_row(pp_label, "lines", "captured" if pp_players is not None else "missing",
                                     {"team": team, "players": pp_players}, _source(source_url, captured_at),
                                     gap=None if pp_players is not None else "RotoWire no presentó esta unidad en la captura."))
                goalie_status = goalie.get("reported_status") if goalie else side.get("goalie_provider_status")
                goalie_captured = bool(goalie_names)
                goalie_confirmed = side.get("independent_starter_confirmation") is True
                rows.append(_row("Arquero y confirmación", "goalie",
                                 "captured" if goalie_captured else "missing",
                                 {"team": team, "candidatos": goalie_names, "provider_status": goalie_status,
                                  "confirmacion_independiente": goalie_confirmed,
                                  "historial": side.get("goalie_prior_statistics")},
                                 _source((rw_source.get("url") if goalie else side.get("goalie_source")),
                                         (rw_source.get("captured_at_utc") if goalie else side.get("goalie_source_captured_at"))),
                                 gap=None if goalie_confirmed else "Falta confirmar al titular con una fuente independiente.",
                                 suggested_source_url=None if goalie_confirmed else SUGGESTED["goalie"]))
                rows.append(_row("Bajas y descartados", "injuries",
                                 "captured" if injuries is not None and (scratches is not None or use_rw_injuries) else "partial" if injuries is not None or scratches is not None else "missing",
                                 {"team": team, "lesionados_reportados": injuries,
                                  "descartados_reportados": scratches},
                                 _source(injury_source_url, injury_source_at),
                                 gap=None if injuries is not None and (scratches is not None or use_rw_injuries) else "La fuente no confirmó la lista de bajas y descartados."))
        else:
            for team in (fixture["away"], fixture["home"]):
                sides[team] = {}
                for label, category in (("Delanteros / líneas de ataque", "lines"), ("Pares defensivos", "lines"),
                                        ("Power play 1", "lines"), ("Power play 2", "lines"),
                                        ("Arquero y confirmación", "goalie"), ("Bajas y descartados", "injuries")):
                    rows.append(_row(label, category, "missing", {"team": team}, gap="No se capturó evidencia pregame para el partido."))

        # Schedule and form signals are descriptive observations, not model inputs.
        game_context = contexts.get(gid)
        if game_context and (not _identity_matches(game_context, fixture) or
                             parse_utc((game_context.get("as_of_utc") or schedule_context.get("as_of_utc") or "1970-01-01T00:00:00Z")) >= start): game_context = None
        team_context_values = {}
        for team in (fixture["away"], fixture["home"]):
            context_side = (game_context or {}).get("teams", {}).get(team, {})
            team_context_values[team] = context_side
        rest_effect = (base_prediction or {}).get("module_effects", {}).get("rest", {})
        observed_context_count = sum(v.get("status") == "observed_schedule_context" for v in team_context_values.values())
        rows.append(_row("Descanso / B2B / cambio de sede", "travel_leg",
                         "captured" if observed_context_count == 2 else "partial" if observed_context_count or game_context else "missing",
                         {"teams": {t: {k: v.get(k) for k in ("status", "hours_between_starts", "rest_days_before_game", "back_to_back", "previous_venue", "venue", "venue_changed", "travel_km")} for t, v in team_context_values.items()},
                          "model_effect": rest_effect},
                         _source("https://api-web.nhle.com/v1/club-schedule-season/", (game_context or {}).get("as_of_utc")),
                         used=rest_effect.get("status") == "applied",
                         use_note="El descanso modifica Ganador solo cuando esta ejecución muestra el ajuste aplicado.",
                         gap="El calendario no prueba duración real de vuelo ni el efecto biológico del huso horario."))
        trip_fields=("trip_sequence_status", "previous_consecutive_road_games", "road_trip_game_number",
                     "previous_consecutive_home_games", "home_stand_game_number",
                     "returning_home_after_road_trip", "observed_road_venues")
        trip_known=sum(v.get("trip_sequence_status")=="observed_complete" for v in team_context_values.values())
        trip_status="captured" if trip_known==2 else "partial" if trip_known or game_context else "missing"
        rows.append(_row("Secuencia de gira y retorno a casa", "travel_leg", trip_status,
                         {"teams": {t: {k: v.get(k) for k in trip_fields} for t, v in team_context_values.items()},
                          "affects_prediction": False},
                         _source("https://api-web.nhle.com/v1/club-schedule-season/", (game_context or {}).get("as_of_utc")),
                         used=False,
                         use_note="Evidencia de calendario; aún no modifica el pronóstico.",
                         gap=None if trip_known==2 else "No se puede confirmar la secuencia completa: falta historial final reciente o el tramo comienza antes de la temporada disponible."))
        tz_fields=("timezone_shift_status", "previous_venue_timezone", "venue_timezone",
                   "previous_venue_utc_offset", "venue_utc_offset", "timezone_shift_hours",
                   "travel_direction_by_timezone")
        timezone_known=sum(v.get("timezone_shift_status")=="observed" for v in team_context_values.values())
        timezone_status="captured" if timezone_known==2 else "partial" if timezone_known or game_context else "missing"
        rows.append(_row("Cambio de huso horario por viaje", "travel_leg", timezone_status,
                         {"teams": {t: {k: v.get(k) for k in tz_fields} for t, v in team_context_values.items()},
                          "affects_prediction": False},
                         _source("https://api-web.nhle.com/v1/club-schedule-season/", (game_context or {}).get("as_of_utc")),
                         used=False,
                         use_note="Cambio de zona horaria observado en el calendario oficial; no implica por sí solo un efecto biológico ni mueve el porcentaje.",
                         gap=None if timezone_known==2 else "Falta un partido previo final o los datos oficiales de zona/offset de una sede."))
        rows.append(_row("Árbitros", "officials", "missing", None,
                         gap="No hay árbitros pregame capturados en este registro."))
        rows.append(_row("Rivalidad / división", "rivalry", "missing", None,
                         gap="No hay clasificador de rivalidad/división conectado a esta captura."))
        rows.append(_row("Racha reciente por jugador", "player_form", "missing", None,
                         gap="No se calculó una racha reciente individual para esta emisión."))

        historical = (line_game or {}).get("teams", {})
        individual = {}
        individual_ready = True
        for team in (fixture["away"], fixture["home"]):
            side = historical.get(team, {})
            group = side.get("groups", {}).get("projected_players", {})
            individual[team] = {"status": side.get("status"), "players_observed": group.get("observed_players", 0),
                                "players_expected": group.get("players", 0), "complete": group.get("complete", False),
                                "historical_production": group.get("observed_totals"),
                                "mean_historical_toi_minutes": group.get("mean_historical_toi_minutes")}
            individual_ready &= bool(group.get("complete"))
        rows.append(_row("Uso y producción histórica de la plantilla", "player_form",
                         "captured" if individual_ready else "partial" if any(v.get("players_observed") for v in individual.values()) else "missing",
                         individual, _source("nhl/learning/lineups/run-" + str(run_id) + ".json", (lineups or {}).get("frozen_at_utc")),
                         gap=None if individual_ready else "Faltan historiales o identidades de jugadores proyectados."))

        form_game = forms.get(gid)
        form_capture = (team_form or {}).get("source_retrieved_at_utc")
        if form_game and (not _identity_matches(form_game, fixture) or (form_capture and parse_utc(form_capture) >= start)): form_game = None
        form_sides = (form_game or {}).get("sides", {})
        observed_form = {t: form_sides.get(t, {}).get("features") for t in (fixture["away"], fixture["home"])}
        form_count = sum(v is not None for v in observed_form.values())
        rows.append(_row("Forma reciente del equipo", "player_form", "captured" if form_count == 2 else "partial" if form_count else "missing",
                         observed_form, _source((team_form or {}).get("source_url"), (team_form or {}).get("source_retrieved_at_utc")),
                         gap=None if form_count == 2 else "Falta la forma previa de uno o ambos equipos."))

        pp_pk = {t: team_special.get(t) for t in (fixture["away"], fixture["home"])}
        special_asof = (special_teams or {}).get("as_of_utc")
        if special_asof and parse_utc(special_asof) >= start:
            pp_pk = {t: None for t in (fixture["away"], fixture["home"])}
        pp_ready = all(isinstance(v, dict) and all(k in v for k in ("powerplay_goals", "powerplay_opportunities", "opponent_powerplay_goals", "times_shorthanded")) for v in pp_pk.values())
        rows.append(_row("Power play / penalty kill", "special_teams", "captured" if pp_ready else "partial" if any(pp_pk.values()) else "missing",
                         pp_pk, _source(next(iter((special_teams or {}).get("sources", [])), {}).get("url"), (special_teams or {}).get("as_of_utc")),
                         gap=None if pp_ready else "Conteos PP/PK incompletos para uno o ambos equipos."))

        exposure_game = absences.get(gid)
        if exposure_game and (not _identity_matches(exposure_game, fixture) or
                              parse_utc((exposure or {}).get("as_of_utc", "1970-01-01T00:00:00Z")) >= start): exposure_game = None
        exposure_sides = (exposure_game or {}).get("teams", {})
        lineup_effect = (base_prediction or {}).get("module_effects", {}).get("lineup_availability", {})
        replacement = {"teams": {t: exposure_sides.get(t) for t in (fixture["away"], fixture["home"])},
                       "model_effect": lineup_effect}
        exposure_statuses = [exposure_sides.get(t, {}).get("status") for t in (fixture["away"], fixture["home"])]
        replacement_ready = all(status in ("conditional_replacement_scenario", "no_observed_changes") for status in exposure_statuses)
        lineup_applied = lineup_effect.get("status") == "applied_experimental"
        lineup_block_reason = lineup_effect.get("reason") if lineup_effect.get("status") == "unavailable" else None
        replacement_status = "blocked" if lineup_block_reason else "captured" if replacement_ready else "partial" if any(replacement.values()) else "missing"
        replacement_note = ("Escenario experimental aplicado; ver bajas, reemplazos y fuentes por equipo." if lineup_applied else
                            "Escenario bloqueado: falta o no coincide evidencia nominal pregame." if lineup_block_reason else
                            "No hubo cambio de alineación observado." if replacement_ready else
                            "Exposición parcial; no alcanza para un escenario.")
        replacement_gap = lineup_block_reason or (None if replacement_ready else "Faltan historiales, identidades o evidencia de captura.")
        rows.append(_row("Aportes perdidos y reemplazos", "injuries", replacement_status,
                         replacement, _source("nhl/absence_exposure.py", (exposure or {}).get("as_of_utc")),
                         used=lineup_applied, use_note=replacement_note, gap=replacement_gap))

        scenario = scenarios.get(gid)
        if scenario and (not _identity_matches(scenario, fixture) or
                         parse_utc((minute_ml or {}).get("as_of_utc", "1970-01-01T00:00:00Z")) >= start): scenario = None
        scenario_present = scenario and scenario.get("status") == "experimental_minute_scenario"
        rows.append(_row("Goles y ML con reemplazos (escenario)", "injuries",
                         "captured" if scenario_present else "blocked" if scenario and scenario.get("status") == "blocked" else "missing",
                         scenario, _source("nhl/minute_adjusted_ml.py", (minute_ml or {}).get("as_of_utc")),
                         used=False, use_note="Escenario auxiliar; revisa el efecto de disponibilidad para ver si se aplicó a ML.",
                         gap=None if scenario_present else (scenario or {}).get("reason") or "No hay escenario de goles con reemplazos para este partido."))

        rows.append(_row("Porcentaje base publicado", "forecast", "captured" if base_prediction and base_prediction.get("status") == "experimental_forecast" else "missing",
                         {"status": (base_prediction or {}).get("status"), "model": (base_prediction or {}).get("model"),
                          "ml": (base_prediction or {}).get("ml")},
                         _source("frontend/data/nhl-daily-predictions-latest.json", None),
                         used=False, use_note="Resultado experimental; los efectos conectados se muestran en los módulos que esta corrida marca como aplicados.",
                         gap=None if base_prediction else "No se publicó un porcentaje base para este partido."))
        training = training_records.get(gid)
        if training and (training.get("home") != fixture["home"] or training.get("away") != fixture["away"] or
                         training.get("start_utc") != fixture["start_utc"] or
                         parse_utc(training.get("prediction_as_of_utc", "1970-01-01T00:00:00Z")) >= start):
            training = None
        training_ok = bool(training and isinstance(training.get("historical_prior_date_games"), int) and
                           isinstance(training.get("historical_labels_sha256"), str) and len(training["historical_labels_sha256"]) == 64)
        rows.append(_row("Historial previo usado por el baseline", "forecast", "captured" if training_ok else "missing",
                         {"modelo": (training or {}).get("model_version"),
                          "juegos_historicos_previos": (training or {}).get("historical_prior_date_games"),
                          "fecha_emision": (training or {}).get("prediction_as_of_utc")},
                         _source((training or {}).get("source_url"), (training or {}).get("prediction_as_of_utc")),
                         used=training_ok,
                         use_note="Aporta la base histórica; los ajustes pregame aplicados aparecen por separado en las filas de disponibilidad y descanso.",
                         gap=None if training_ok else "No se pudo vincular el registro congelado de entrenamiento."))

        for row in rows:
            source_row = row.get("source") or {}
            value = row.get("value") if isinstance(row.get("value"), dict) else {}
            status = row.get("status")
            coverage = {"captured": "complete", "partial": "partial", "missing": "missing"}.get(status, "unknown")
            players = value.get("players")
            observed_count = len(players) if isinstance(players, list) else None
            identity = "reconciled" if source_row.get("url") and source_row.get("captured_at_utc") and status in ("captured", "partial") else "unknown"
            consistency = value.get("sources_consistent")
            conflict = value.get("conflict")
            conflict_status = "conflict" if conflict is True or consistency is False else "none" if conflict is False or consistency is True else "unknown"
            row["source_quality"] = assess_source_quality(
                source_row, event_start_utc=fixture.get("start_utc"), cutoff_utc=as_of,
                coverage_status=coverage, observed_count=observed_count,
                identity_status=identity, conflict_status=conflict_status)
        game["module_effects"] = [r["module_effect"] for r in rows]
        experimental_effects=[effect for effect in game["module_effects"]
                              if effect["status"]=="applied_experimental"]
        game["probability_effect_summary"] = {
            "base_modules_applied":[effect["module_id"] for effect in game["module_effects"]
                                    if effect["status"]=="applied_baseline"],
            "experimental_modules_applied":[effect["module_id"] for effect in experimental_effects],
            "experimental_modules_with_delta":[effect["module_id"] for effect in experimental_effects
                                               if effect["delta_percentage_points"] is not None],
            "experimental_modules_without_delta":[effect["module_id"] for effect in experimental_effects
                                                  if effect["delta_percentage_points"] is None],
            "experimental_probability_changed":any(
                effect["delta_percentage_points"] not in (None,0)
                for effect in experimental_effects),
        }
        game["groups"] = [
            {"title": "Partido", "rows": [r for r in rows if r["category"] == "venue"]},
            {"title": "Alineaciones y portería", "rows": [r for r in rows if r["label"] in ("Delanteros / líneas de ataque", "Líneas de ataque", "Pares defensivos", "Power play 1", "Power play 2", "Arquero y confirmación")]},
            {"title": "Disponibilidad y reemplazos", "rows": [r for r in rows if r["label"] in ("Bajas y descartados", "Aportes perdidos y reemplazos", "Goles y ML con reemplazos (escenario)")]},
            {"title": "Ritmo, viaje y forma", "rows": [r for r in rows if r["label"] in ("Descanso / B2B / cambio de sede", "Tramo de gira y retorno a casa", "Rivalidad / división", "Racha reciente por jugador", "Forma reciente del equipo", "Uso y producción histórica de la plantilla")]},
            {"title": "Árbitros", "rows": [r for r in rows if r["label"] == "Árbitros"]},
            {"title": "Equipos especiales y pronóstico", "rows": [r for r in rows if r["label"] in ("Power play / penalty kill", "Porcentaje base publicado", "Historial previo usado por el baseline")]},
        ]
        game["missing_count"] = sum(r["status"] in ("missing", "partial", "blocked") for r in rows)
        game["captured_count"] = sum(r["status"] == "captured" for r in rows)
        game["input_rows"] = len(rows)
        games.append(game)

    return {"kind": "nhl_pregame_input_inventory_v1", "run_id": str(run_id),
            "as_of_utc": as_of, "date": report.get("date"), "games": games,
            "probabilities_modified": False,
            "limitations": [
                "La ficha audita las capturas; no ajusta ni certifica el modelo.",
                "Solo se marca como influyente el módulo que la predicción registra explícitamente como aplicado.",
                "Los enlaces sugeridos son fuentes para consultar, no evidencia de que la página haya respondido.",
                "Al buscar un faltante se inicia una corrida nueva; la captura histórica queda preservada.",
            ]}


def main():
    parser = argparse.ArgumentParser()
    for arg in ("report", "schedule", "pregame", "lineups", "schedule-context", "team-form",
                "special-teams", "exposure", "minute-ml", "publication", "forecast-dir", "rotowire", "projected-lineups", "output", "run-id"):
        parser.add_argument("--" + arg, required=arg in ("report", "schedule", "pregame", "lineups", "schedule-context", "team-form", "special-teams", "exposure", "minute-ml", "publication", "forecast-dir", "rotowire", "output", "run-id"))
    args = parser.parse_args()
    inputs = {name.replace("-", "_"): read(getattr(args, name.replace("-", "_"))) for name in
              ("report", "schedule", "pregame", "lineups", "schedule_context", "team_form", "special_teams", "exposure", "minute_ml", "publication")}
    result = build(**inputs, run_id=args.run_id, as_of=datetime.now(timezone.utc).isoformat(), training_records=read_forecasts(args.forecast_dir), rotowire=read(args.rotowire),
                   projected_lineups=read(args.projected_lineups) if args.projected_lineups else None)
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"games": len(result["games"]), "missing_or_partial": sum(g["missing_count"] for g in result["games"]), "captured": sum(g["captured_count"] for g in result["games"]), "probabilities_modified": False}))


if __name__ == "__main__":
    main()
