"""Source-attested NHL EDGE goalie metrics for the experimental joint model.

The module only joins same-fixture, same-player, pregame observations. It does
not alter official/base predictions. High-danger SV% and GAA are preserved for
audit until opponent shot-quality exposure has a compatible model.
"""
import math
import re

from nhl.pulso_pregame_v7 import parse_utc
from nhl.pulso_goalie_history_251 import season_for
from nhl.pulso_goalie_edge_280 import season_5v5_metrics, SEASON_5V5_PATH

KIND = "nhl_edge_goalie_observations_280"
SOURCE_ROOT = "https://api-web.nhle.com/v1/edge/"


def index_capture(report, capture):
    """Return per-game/team/goalie EDGE evidence, with blockers kept explicit."""
    if not isinstance(capture, dict):
        return {}
    if (capture.get("kind") != KIND or capture.get("official_predictions") != 0
            or capture.get("probability_impact") != "none"
            or capture.get("odds_used") is not False or capture.get("calibrated") is not False):
        raise ValueError("Untrusted NHL EDGE goalie capture")
    report_asof = parse_utc(report["generated_at_utc"])
    capture_asof = parse_utc(capture["as_of_utc"])
    captured_at = parse_utc(capture["captured_at_utc"])
    if capture_asof != report_asof or captured_at < capture_asof:
        raise ValueError("NHL EDGE capture does not match the pregame evidence snapshot")

    fixtures = {str(row["game_id"]): row for row in report.get("games", [])}
    games = capture.get("games")
    profiles = capture.get("profiles")
    if not isinstance(games, list) or not isinstance(profiles, list):
        raise ValueError("NHL EDGE capture is missing fixtures or goalie profiles")
    fixture_rows = {str(row.get("game_id")): row for row in games}
    if len(fixture_rows) != len(games) or set(fixture_rows) != set(fixtures):
        raise ValueError("NHL EDGE fixture coverage mismatch")
    profile_by_id = {}
    for profile in profiles:
        player_id = profile.get("player_id")
        if type(player_id) is not int or player_id <= 0 or player_id in profile_by_id:
            raise ValueError("Invalid or duplicate NHL EDGE goalie identity")
        profile_by_id[player_id] = profile

    result = {}
    for game_id, fixture in fixtures.items():
        edge_game = fixture_rows[game_id]
        if (edge_game.get("home"), edge_game.get("away")) != (fixture.get("home"), fixture.get("away")):
            raise ValueError("NHL EDGE game identity mismatch")
        start = parse_utc(fixture["start_utc"])
        season = season_for(start.date().isoformat())
        for team in (fixture["home"], fixture["away"]):
            candidates = edge_game.get("teams", {}).get(team)
            if not isinstance(candidates, list):
                raise ValueError("NHL EDGE team candidate list missing")
            for candidate in candidates:
                player_id = candidate.get("player_id")
                if type(player_id) is not int or player_id <= 0:
                    continue
                key = (game_id, team, player_id)
                profile = profile_by_id.get(player_id)
                output = {
                    "status": "unavailable",
                    "provider": "NHL EDGE",
                    "player_id": player_id,
                    "season": candidate.get("season") or (profile or {}).get("season"),
                    "save_pct_5v5": None,
                    "shots_5v5": None,
                    "save_pct_5v5_source_field": None,
                    "save_pct_high_danger": None,
                    "goals_against_average": None,
                    "source_url": None,
                    "source_sha256": None,
                    "retrieved_at_utc": None,
                    "reason": "profile_or_5v5_metric_unavailable",
                    "applied_to_experimental_probability": False,
                }
                if profile and candidate.get("profile_status") == "observed":
                    endpoints = profile.get("endpoints", {}).get("current_season", {})
                    endpoint = endpoints.get("five_on_five") or {}
                    source = endpoint.get("metadata") or {}
                    metrics = profile.get("metrics") or {}
                    # Re-derive from the attested source fields, not the cached
                    # canonical metric (older captures used last10[0]).
                    season_metrics = season_5v5_metrics(endpoint.get("numeric_fields") or {})
                    metric = season_metrics["save_pct_5v5"]
                    shots = season_metrics["shots_5v5"]
                    retrieved_value = source.get("retrieved_at_utc")
                    url = source.get("url")
                    digest = source.get("sha256")
                    timely = False
                    try:
                        retrieved = parse_utc(retrieved_value)
                        timely = report_asof <= retrieved < start and retrieved <= captured_at
                    except (TypeError, ValueError):
                        retrieved = None
                    valid = (
                        type(metric) in (int, float) and math.isfinite(metric) and .70 <= metric < 1.0
                        and shots is not None
                        and str(profile.get("season")) == season
                        and str(candidate.get("season", season)) == season
                        and str(capture.get("season", season)) == season
                        and url == f"{SOURCE_ROOT}goalie-5v5-detail/{player_id}/{season}/2"
                        and re.fullmatch(r"[a-f0-9]{64}", str(digest or "")) is not None
                        and source.get("http_status") == 200 and timely
                    )
                    if valid:
                        output.update({
                            "status": "observed",
                            "save_pct_5v5": float(metric),
                            "shots_5v5": shots,
                            "save_pct_5v5_source_field": SEASON_5V5_PATH,
                            "save_pct_high_danger": metrics.get("save_pct_high_danger"),
                            "goals_against_average": metrics.get("goals_against_average"),
                            "source_url": url,
                            "source_sha256": digest,
                            "retrieved_at_utc": retrieved.isoformat(),
                            "reason": None,
                            "applied_to_experimental_probability": False,
                        })
                    elif not timely:
                        output["reason"] = "5v5_source_not_pregame_or_timestamp_missing"
                    else:
                        output["reason"] = "5v5_metric_or_source_validation_failed"
                result[key] = output
    return result


def goalie_factor(goalie, opponent_goal_per_shot):
    """Return all-situation and EV factors; EDGE 5v5 replaces the EV goalie rate."""
    if type(opponent_goal_per_shot) not in (int, float) or not math.isfinite(opponent_goal_per_shot) or opponent_goal_per_shot <= 0:
        raise ValueError("Invalid opponent goal-per-shot baseline")
    save_pct = goalie.get("save_pct")
    if type(save_pct) not in (int, float) or not math.isfinite(save_pct) or not 0 <= save_pct < 1:
        raise ValueError("Invalid goalie save percentage")
    overall = (1.0 - save_pct) / opponent_goal_per_shot
    edge = goalie.get("edge_goalie_metrics") or {}
    edge_sv = edge.get("save_pct_5v5") if edge.get("status") == "observed" else None
    applied = type(edge_sv) in (int, float) and math.isfinite(edge_sv) and .70 <= edge_sv < 1.0
    ev = (1.0 - edge_sv) / opponent_goal_per_shot if applied else overall
    audit = {
        "status": "applied_experimental" if applied else "not_applied",
        "reason": None if applied else (edge.get("reason") or "valid_nhl_edge_5v5_metric_unavailable"),
        "provider": "NHL EDGE" if applied else None,
        "save_pct_5v5": edge_sv if applied else None,
        "shots_5v5": edge.get("shots_5v5") if applied else None,
        "save_pct_5v5_source_field": edge.get("save_pct_5v5_source_field") if applied else None,
        "save_pct_all_situations": save_pct,
        "source_url": edge.get("source_url") if applied else None,
        "source_sha256": edge.get("source_sha256") if applied else None,
        "retrieved_at_utc": edge.get("retrieved_at_utc") if applied else None,
        "ev_goalie_factor": ev,
        "all_situation_goalie_factor": overall,
        "applied_to_experimental_probability": applied,
        "official": False,
        "calibrated": False,
    }
    return overall, ev, audit

