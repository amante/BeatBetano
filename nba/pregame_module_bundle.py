"""Reissue a frozen NBA baseline after evidence capture and connect modules.

The resulting snapshot uses the same history and probabilities as the seed for
still-pregame fixtures, but its issue time follows the captured evidence. The
supporting modules are included in the final slate without changing probabilities.
"""
import argparse
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from prospective import generate, utc
from active_roster_resolver import resolve
from player_status_intake import reconcile
from rotation_efficiency_report import build as build_rotation
from rotation_candidate_667 import build as build_rotation_candidate
from joint_minutes_report import build as build_minutes
from availability_scenarios import scenarios as build_scenarios
from official_injury_impact import build as build_injury_impact
from roster_matchups import evaluate as build_roster_matchups
from availability_impact import build as build_availability_features
from travel_context import build as build_travel
from possession_intelligence import build as build_efficiency, markdown as efficiency_markdown
from joint_score_669 import build_game as build_joint_score
from player_workload_668 import build as build_workload


def read(path, default=None):
    if not path or not Path(path).is_file():
        return default if default is not None else {}
    return json.loads(Path(path).read_text())


def write_new(path, value):
    target = Path(path); target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("x") as out: json.dump(value, out, indent=2, sort_keys=True, allow_nan=False)


def rebind(source, seed_sha, issued_sha):
    value = dict(source or {})
    actual = value.get("snapshot_sha256")
    if actual != seed_sha:
        raise ValueError("Raw module evidence does not belong to the seed fixture snapshot")
    value["source_snapshot_sha256"] = actual
    value["snapshot_sha256"] = issued_sha
    value["rebound_for_issued_snapshot"] = True
    return value


def _name_key(value):
    import unicodedata
    return " ".join("".join(ch for ch in unicodedata.normalize("NFKD", str(value or "")).casefold()
                             if not unicodedata.combining(ch)).split())


def player_matchup_context(snapshot, roster_feed, lineups):
    games = {}
    for fixture in snapshot["predictions"]:
        gid = str(fixture["game_id"]); teams = {}
        lineup_game = lineups.get("games", {}).get(gid, {}).get("teams", {})
        roster_game = roster_feed.get("games", {}).get(gid, {}).get("teams", {})
        for team in (fixture["home_team"], fixture["away_team"]):
            lineup = lineup_game.get(team, {})
            roster = roster_game.get(team, {})
            by_name = {}
            for player in roster.get("players", []):
                by_name.setdefault(_name_key(player.get("player")), []).append(player)
            starters = []
            for name in lineup.get("starters", []):
                matches = by_name.get(_name_key(name), [])
                match = matches[0] if len(matches) == 1 else None
                starters.append({"player": name,
                    "player_id": match.get("player_id") if match else None,
                    "position": match.get("position_abbreviation") if match else None,
                    "position_name": match.get("position_name") if match else None,
                    "roster_match_status": "unique_exact_name_match" if match else "unresolved_exact_name_match"})
            pos = [x["position"] for x in starters if x.get("position")]
            teams[team] = {"lineup_status": lineup.get("lineup_status", "unavailable"),
                "lineup_source": lineup.get("source_url"), "lineup_observed_at_utc": lineup.get("observed_at_utc"),
                "reported_starters": starters, "position_coverage": len(pos),
                "position_counts": {p: pos.count(p) for p in sorted(set(pos))},
                "opponent_position_counts": None,
                "defensive_assignments_verified": False}
        for team, row in teams.items():
            opponent = fixture["away_team"] if team == fixture["home_team"] else fixture["home_team"]
            row["opponent_position_counts"] = teams[opponent]["position_counts"]
        games[gid] = {"home_team": fixture["home_team"], "away_team": fixture["away_team"],
                       "teams": teams, "status": "projected_positions_only_no_assignment_source",
                       "probabilities_adjusted": False}
    return {"schema_version": 1, "snapshot_sha256": snapshot["content_sha256"],
            "games": games, "no_player_defender_pairs_inferred": True,
            "probabilities_adjusted": False}



def projected_starter_history(snapshot, roster_feed, lineups, player_history):
    """Join RotoWire starters to strictly prior ESPN box-score history.

    This is descriptive evidence only: projected status is preserved and no
    probabilities or player availability claims are inferred from past stats.
    """
    from urllib.parse import urlparse

    freeze = utc(snapshot["created_at_utc"])
    rows = player_history.get("players", []) if isinstance(player_history, dict) else []
    games = {}
    for fixture in snapshot["predictions"]:
        gid = str(fixture["game_id"])
        tip = utc(fixture["tipoff_utc"])
        lineup_game = lineups.get("games", {}).get(gid, {}).get("teams", {})
        roster_game = roster_feed.get("games", {}).get(gid, {}).get("teams", {})
        teams = {}
        for team in (fixture["home_team"], fixture["away_team"]):
            lineup = lineup_game.get(team, {})
            source_url = lineup.get("source_url")
            provider = (urlparse(str(source_url)).hostname or "").lower() if source_url else ""
            observed = None
            try:
                observed = utc(lineup.get("observed_at_utc"))
            except (TypeError, ValueError):
                pass
            status = lineup.get("lineup_status", "unavailable")
            if not (provider.endswith("rotowire.com") and status in ("projected", "confirmed")
                    and observed is not None and observed <= freeze and observed < tip):
                teams[team] = {"status": "eligible_rotowire_pregame_lineup_unavailable",
                    "lineup_status": status, "source_url": source_url,
                    "observed_at_utc": lineup.get("observed_at_utc"), "players": []}
                continue
            roster_players = roster_game.get(team, {}).get("players", [])
            roster_index = {}
            for player in roster_players:
                roster_index.setdefault(_name_key(player.get("player")), []).append(player)
            player_rows = []
            for name in lineup.get("starters", []):
                matches = roster_index.get(_name_key(name), [])
                roster_player = matches[0] if len(matches) == 1 else None
                pid = str(roster_player.get("player_id")) if roster_player and roster_player.get("player_id") else None
                historical = []
                if pid:
                    for row in rows:
                        if str(row.get("player_id") or "") != pid:
                            continue
                        try:
                            past_tip = utc(row["tipoff_utc"])
                            observed_at = utc(row["observed_at_utc"])
                        except (KeyError, TypeError, ValueError):
                            continue
                        if past_tip < tip and observed_at <= freeze:
                            historical.append((past_tip, row))
                historical.sort(key=lambda item: (item[0], str(item[1].get("game_id", ""))))
                last10 = [row for _, row in historical[-10:]]

                def averages(sample):
                    result = {}
                    for field in ("points", "rebounds", "assists", "minutes_played"):
                        values = [row[field] for row in sample
                            if type(row.get(field)) in (int, float) and math.isfinite(row[field])]
                        result[field] = {"average": round(sum(values) / len(values), 2) if values else None,
                                         "n": len(values)}
                    return result

                opponent_games = [row for row in last10 if row.get("opponent_team") ==
                                  (fixture["away_team"] if team == fixture["home_team"] else fixture["home_team"])]
                home_games = [row for row in last10 if row.get("is_home") is (team == fixture["home_team"])]
                player_rows.append({
                    "player": name, "player_id": pid,
                    "identity_status": "unique_current_roster_match" if pid else "unresolved_or_ambiguous",
                    "prior_games_n": len(last10),
                    "prior_starts_n": sum(row.get("starter_reported_postgame") is True for row in last10),
                    "recent_10": averages(last10),
                    "vs_opponent_n": len(opponent_games), "vs_opponent": averages(opponent_games),
                    "same_venue_role_n": len(home_games), "same_venue_role": averages(home_games),
                    "history_is_postgame_observation": True,
                })
            teams[team] = {"status": "historical_starter_evidence_ready",
                "lineup_status": status, "source_provider": lineup.get("source_provider"),
                "source_url": source_url, "observed_at_utc": lineup.get("observed_at_utc"),
                "starters_reported": len(lineup.get("starters", [])), "players": player_rows}
        games[gid] = {"home_team": fixture["home_team"], "away_team": fixture["away_team"],
                      "teams": teams, "probability_effect_applied": False}
    return {"schema_version": 1, "snapshot_sha256": snapshot["content_sha256"],
            "created_at_utc": snapshot["created_at_utc"], "games": games,
            "probabilities_adjusted": False,
            "limitations": ["RotoWire projected status is not official confirmation.",
                "Player box-score history is descriptive and cannot establish current availability.",
                "No opposing defender assignments or five-player on-court unit effects are inferred."]}


def _same_probabilities(seed, issued):
    old = {str(p["game_id"]): p for p in seed.get("predictions", [])}
    for new in issued.get("predictions", []):
        prior = old.get(str(new["game_id"]))
        if not prior: raise ValueError("Reissued fixture was not in the seed slate")
        for key in ("elo_p_home", "challenger_p_home", "hybrid_p_home"):
            a, b = prior.get(key), new.get(key)
            if type(a) not in (int, float) or type(b) not in (int, float) or not math.isclose(a, b, rel_tol=0, abs_tol=1e-12):
                raise ValueError("Reissued snapshot changed the baseline probability: " + key)


def build(seed, history, scoreboard, game_date, roster, lineups, sporting, official, player_history, injury_reconciliation=None, team_boxscores=None, official_pace=None):
    now = datetime.now(timezone.utc).isoformat()
    freeze = datetime.fromisoformat(now.replace('Z', '+00:00'))
    seed_games = {str(p["game_id"]): p for p in seed.get("predictions", [])}
    fixtures = []
    scoreboard_fixtures = {str(row["game_id"]): row for row in scoreboard.get("future_fixtures", [])}
    for gid, prior in seed_games.items():
        row = scoreboard_fixtures.get(gid)
        if not row: continue
        if (row["home_team"], row["away_team"], row["tipoff_utc"]) != (prior["home_team"], prior["away_team"], prior["tipoff_utc"]):
            raise ValueError("Current scoreboard identity changed from seed snapshot")
        if utc(row["tipoff_utc"]) > freeze:
            fixtures.append(row)
    if not fixtures:
        return None, {"status": "no_seed_fixtures_remain_pregame", "seed_snapshot_sha256": seed.get("content_sha256"),
                      "created_at_utc": now, "probabilities_adjusted": False}
    issued = generate(history, fixtures, now)
    _same_probabilities(seed, issued)
    seed_sha = seed.get("content_sha256"); issued_sha = issued.get("content_sha256")
    rebound_roster = rebind(roster, seed_sha, issued_sha)
    rebound_lineups = rebind(lineups, seed_sha, issued_sha)
    rebound_sporting = rebind(sporting, seed_sha, issued_sha) if sporting.get("snapshot_sha256") else dict(sporting)
    statuses = reconcile(issued, rebound_roster, rebound_sporting, official)
    availability = resolve(issued, rebound_roster, statuses, rebound_lineups)
    rotation = build_rotation(issued, history, player_history)
    minutes = build_minutes(issued, rotation, availability)
    rotation_candidate = build_rotation_candidate(issued, history, player_history, rebound_roster, availability, rebound_lineups)
    scenarios = build_scenarios(issued, rotation, availability)
    injury_impact = build_injury_impact(issued, availability, rotation,
        player_history.get("players", []), emitted_at=issued["created_at_utc"],
        lineups=rebound_lineups)
    matchups = player_matchup_context(issued, rebound_roster, rebound_lineups)
    starter_history = projected_starter_history(issued, rebound_roster, rebound_lineups, player_history)
    # Preserve the existing strict roster/matchup audit beside the richer
    # projected-position context. It remains non-verified unless human/source
    # evidence explicitly confirms positional assignments.
    verified_matchups = build_roster_matchups(issued, rebound_sporting)
    availability_features = build_availability_features(issued, verified_matchups)
    travel = build_travel(issued, history)
    workload = build_workload(issued, history, player_history, rebound_roster)
    # Only explicit provider-confirmed quintets are accepted by the historical efficiency report.
    confirmed = {}
    for gid, game in rebound_lineups.get("games", {}).items():
        confirmed[gid] = {team: {**entry,"team":team,"is_confirmed":entry.get("is_official_confirmation") is True}
                          for team,entry in game.get("teams",{}).items()}
    empty_boxes={"postgame_history_only":True,"games":[]}
    try:
        efficiency = build_efficiency(issued, history,
            team_boxscores if team_boxscores is not None else empty_boxes,
            confirmed, official_pace)
    except (ValueError, KeyError, TypeError) as exc:
        # The optional boxscore source must not halt issuance of the BASE.
        # Reject the invalid feed as a whole; only the independent dated
        # official aggregate can serve as the fallback.
        efficiency = build_efficiency(issued, history, empty_boxes, confirmed, official_pace)
        diagnostic={"status":"invalid_boxscore_feed","error_type":type(exc).__name__,"detail":str(exc)[:400]}
        efficiency["input_error"]=diagnostic
        for game in efficiency["games"].values():
            game["input_error"]=diagnostic
    modules = {}
    injury_reconciliation = injury_reconciliation or {}
    for fixture in issued["predictions"]:
        gid = str(fixture["game_id"])
        lineup_data = lineups.get("games", {}).get(gid, {})
        matchup_data = matchups["games"].get(gid, {})
        rotation_data = rotation.get("games", {}).get(gid, {})
        minutes_data = minutes.get("games", {}).get(gid, {})
        impact_data = injury_impact.get("games", {}).get(gid, {})
        travel_data = travel.get("games", {}).get(gid, {})
        starter_history_data = starter_history.get("games", {}).get(gid, {})
        injury_reconciliation_data = injury_reconciliation.get("games", {}).get(gid, {})
        injury_state = official.get("retrieval_status") or (
            "available" if official.get("official_document_retrieved") is True else "pending")
        if injury_state not in ("available", "pending", "failed"):
            try:
                attempt = utc(official["retrieval_attempted_at_utc"])
                release = attempt.replace(hour=10, minute=30, second=0, microsecond=0, tzinfo=timezone.utc)
                injury_state = "pending" if attempt < release else "failed"
            except (KeyError, ValueError, TypeError):
                injury_state = "pending"
        lineup_ready = any(team.get("starters") for team in lineup_data.get("teams", {}).values())
        matchup_ready = any(team.get("reported_starters") for team in matchup_data.get("teams", {}).values())
        minutes_ready = any(team.get("allocations") is not None for team in minutes_data.get("teams", {}).values())
        impact_ready = any(team.get("official_reported_players") for team in impact_data.get("teams", {}).values())
        travel_ready = any(
            team.get("travel_distance_km") is not None or team.get("rest_days") is not None
            or team.get("is_back_to_back") is True or team.get("body_clock_tipoff_hour") is not None
            for team in travel_data.get("teams", {}).values())
        joint_score = build_joint_score(fixture, efficiency["games"][gid], issued["created_at_utc"])
        modules[gid] = {
            "statistical_baseline": {"connected": True, "affects_prediction": True,
                "status": "included", "entered_prediction": True,
                "detail": "La probabilidad estadística base sí se utilizó."},
            "official_injury_report": {"connected": True, "affects_prediction": False,
                "status": "failed" if injury_state == "failed" else "pending" if injury_state == "pending" else "available_not_used",
                "entered_prediction": False,
                "detail": official.get("retrieval_error_detail") if injury_state == "failed" else
                    "Fuente capturada, pero lesiones no cambian los porcentajes actuales." if injury_state == "available" else
                    "El informe todavía no estaba disponible al capturar."},
            "injury_source_reconciliation": {"connected": True, "affects_prediction": False,
                "status": "available_not_used" if injury_reconciliation_data.get("teams") else "pending",
                "entered_prediction": False, "data": injury_reconciliation_data},
            "starting_lineups": {"connected": True, "affects_prediction": False,
                "status": "available_not_used" if lineup_ready else "pending",
                "entered_prediction": False, "data": lineup_data},
            "projected_starter_history": {"connected": True, "affects_prediction": False,
                "status": "available_not_used" if any(t.get("status") == "historical_starter_evidence_ready" for t in starter_history_data.get("teams", {}).values()) else "pending",
                "entered_prediction": False, "data": starter_history_data},
            "player_matchups": {"connected": True, "affects_prediction": False,
                "status": "available_not_used" if matchup_ready else "pending",
                "entered_prediction": False, "data": matchup_data},
            "rotation_minutes": {"connected": True, "affects_prediction": False,
                "status": "available_not_used" if minutes_ready else "pending",
                "entered_prediction": False, "historical_rotation": rotation_data,
                "joint_allocation": minutes_data,
                "availability_status": availability.get("games", {}).get(gid, {}),
                "availability_scenarios": scenarios.get("games", {}).get(gid, {})},
            "rotation_role_candidate_667": {"connected": True, "affects_prediction": False,
                "status": "available_not_used" if any(t.get("status") == "conditional_rotation_ready" for t in rotation_candidate["games"][gid]["teams"].values()) else "pending",
                "entered_prediction": False, "data": rotation_candidate["games"][gid]},
            "availability_impact": {"connected": True, "affects_prediction": False,
                "status": "available_not_used" if impact_ready else "pending",
                "entered_prediction": False, "conditional_production_scenario": impact_data,
                "feature_readiness": availability_features.get("games", {}).get(gid, {})},
            "team_efficiency_668": {"connected": True, "affects_prediction": False,
                "status": "available_not_used" if efficiency["games"][gid]["projection_basis"] != "unavailable" else "failed" if "input_error" in efficiency else "pending",
                "entered_prediction": False, "data": efficiency["games"][gid]},
            "joint_score_669": {"connected": True, "affects_prediction": False,
                "status": "available_not_used" if joint_score["probabilities"] is not None else "pending",
                "entered_prediction": False, "data": joint_score,
                "detail": "Simulación sintética de marcador, ML y +20; no calibrada ni incorporada al modelo seleccionado."},
            "player_workload_668": {"connected": True, "affects_prediction": False,
                "status": "available_not_used" if any(t.get("players") for t in workload[gid]["teams"].values()) else "pending",
                "entered_prediction": False, "data": workload[gid]},
            "travel_time_zones": {"connected": True, "affects_prediction": False,
                "status": "available_not_used" if travel_ready else "pending",
                "entered_prediction": False, "data": travel_data},
        }
    body = {"schema_version": 1, "snapshot_sha256": issued_sha,
        "seed_snapshot_sha256": seed_sha, "created_at_utc": issued["created_at_utc"],
        "evidence_captured_before_issue": True,
        "probabilities_modified_by_modules": False, "games": modules}
    body["content_sha256"] = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    summary = {"status": "reissued_baseline_with_connected_modules", "seed_snapshot_sha256": seed_sha,
        "issued_snapshot_sha256": issued_sha, "games": len(issued["predictions"]),
        "issue_after_evidence_capture": True, "baseline_probabilities_unchanged": True,
        "official_injury_document_retrieved": official.get("official_document_retrieved") is True,
        "official_matched_claims": statuses.get("official_matched_claims", 0),
        "secondary_injury_claims_matched": injury_reconciliation.get("matched_claim_count", 0),
        "injury_source_conflicts": injury_reconciliation.get("conflict_count", 0),
        "injury_source_unmatched_candidates": injury_reconciliation.get("unmatched_candidate_count", 0),
        "teams_with_minutes_allocations": sum(t.get("allocations") is not None for g in minutes.get("games", {}).values() for t in g.get("teams", {}).values()),
        "teams_with_role_conditioned_candidate": sum(t.get("status") == "conditional_rotation_ready" for g in rotation_candidate["games"].values() for t in g["teams"].values()),
        "player_position_entries": sum(len(t.get("reported_starters", [])) for g in matchups["games"].values() for t in g["teams"].values()),
        "travel_distance_estimates": sum(t.get("travel_distance_km") is not None for g in travel["games"].values() for t in g["teams"].values()),
        "travel_rest_contexts": sum(t.get("rest_days") is not None for g in travel["games"].values() for t in g["teams"].values()),
        "back_to_back_contexts": sum(t.get("is_back_to_back") is True for g in travel["games"].values() for t in g["teams"].values()),
        "recent_schedule_load_contexts": sum(t.get("games_last_4_days") is not None for g in travel["games"].values() for t in g["teams"].values()),
        "fixtures_with_efficiency_projections":sum(g["projection_basis"]!="unavailable" for g in efficiency["games"].values()),
        "fixtures_with_official_pace_fallback":sum(g["projection_basis"]=="nba_official_season_aggregate_fallback" for g in efficiency["games"].values()),
        "fixtures_with_joint_score_simulation": sum(g["joint_score_669"]["data"]["probabilities"] is not None for g in modules.values()),
        "modules_connected": ["joint_score_669", "player_matchups", "rotation_minutes", "rotation_role_candidate_667", "availability_impact", "travel_time_zones", "team_efficiency_668", "player_workload_668"],
        "modules_affecting_probabilities": [],
        "probabilities_unchanged_from_seed": True,
        "coverage_limitations": ["Projected lineup positions do not establish defensive assignments.",
            "Player-matched injury source claims are archived for reconciliation only; they are not yet connected to probabilities.",
            "Only official injury claims are used for the official availability scenario; missing statuses stay unresolved.",
            "Rest is tipoff-to-tipoff; game duration and actual flight itinerary are unavailable.",
            "B2B classification uses local game dates and a maximum 36-hour tipoff gap.",
            "A travel/fatigue candidate changes probabilities only if chronological holdout improves both Brier score and log loss; this remains experimental."]}
    return issued, {"summary": summary, "context": body, "efficiency": efficiency}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("seed-snapshot", "history", "fixtures", "date", "roster", "lineups", "sporting", "official", "players", "snapshot-output", "context-output", "summary-output"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--injury-reconciliation", required=False)
    parser.add_argument("--team-boxscores")
    parser.add_argument("--official-pace")
    parser.add_argument("--possession-output")
    parser.add_argument("--possession-summary")
    args = parser.parse_args()
    seed = read(args.seed_snapshot); history = read(args.history, []); roster = read(args.roster)
    lineups = read(args.lineups); sporting = read(args.sporting); official = read(args.official)
    players = read(args.players, {"players": []})
    scoreboard = read(args.fixtures, {"future_fixtures": []})
    injury_reconciliation = read(args.injury_reconciliation)
    issued, result = build(seed, history, scoreboard, args.date, roster, lineups, sporting, official, players,
                           injury_reconciliation, read(args.team_boxscores, {"postgame_history_only":True,"games":[]}) if args.team_boxscores else None,
                           read(args.official_pace, None) if args.official_pace else None)
    write_new(args.summary_output, result["summary"] if issued else result)
    if issued:
        write_new(args.snapshot_output, issued)
        write_new(args.context_output, result["context"])
        if args.possession_output:
            write_new(args.possession_output, result["efficiency"])
        if args.possession_summary:
            path=Path(args.possession_summary);path.parent.mkdir(parents=True,exist_ok=True)
            with path.open("x") as out:out.write(efficiency_markdown(result["efficiency"]))
        print(json.dumps(result["summary"], indent=2))
    else:
        print(json.dumps(result, indent=2))

if __name__ == "__main__": main()


