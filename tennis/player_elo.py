"""Odds-free player Elo candidate trained on archived ESPN final matches."""
import hashlib
import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from tennis.scoreboard import event_key, merge_observation

FINAL_STATUSES = {"STATUS_FINAL", "FINAL", "STATUS_FULL_TIME"}
TOURS = {"ATP", "WTA"}
INITIAL_RATING = 1500.0
K_FACTOR = 24.0
MIN_PLAYER_MATCHES = 5


def _moment(value):
    stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        raise ValueError("Tennis evidence timestamps require a timezone")
    return stamp.astimezone(timezone.utc)


def _tour(row):
    return str(row.get("league") or row.get("competition") or "").strip().upper()


def _valid_completed(row, tour, as_of):
    if not isinstance(row, dict) or row.get("sport") != "tennis":
        return False
    if _tour(row) != tour or row.get("completed") is not True:
        return False
    if str(row.get("status", "")).upper() not in FINAL_STATUSES:
        return False
    try:
        start = _moment(row["start_utc"])
        settled = _moment(row["settled_at_utc"])
        available = _moment(row["available_at_utc"])
        observed = _moment(row["observed_at_utc"])
    except (KeyError, TypeError, ValueError):
        return False
    if (row.get("normal_completion") is not True or not row.get("id")
            or not start < settled <= available <= observed < as_of):
        return False
    home = str(row.get("home_player_id") or "")
    away = str(row.get("away_player_id") or "")
    winner = str(row.get("winner_player_id") or "")
    return bool(home and away and winner and home != away and winner in {home, away})


def _ratings(history, tour, as_of):
    unique = {}
    conflicts = {event_key(r) for r in history if isinstance(r,dict)
                 and r.get("sport")=="tennis" and _tour(r)==tour and r.get("status")=="STATUS_CONFLICT"}
    for row in history:
        if not _valid_completed(row, tour, as_of):
            continue
        key = event_key(row)
        if key in conflicts:
            continue
        try:
            unique[key] = merge_observation(unique.get(key), row)
        except ValueError:
            unique.pop(key, None)
            conflicts.add(key)
    rows = list(unique.values())
    rows.sort(key=lambda row: (_moment(row["start_utc"]), str(row.get("id", ""))))
    ratings = {}
    played = Counter()
    for row in rows:
        first = str(row["home_player_id"])
        second = str(row["away_player_id"])
        winner = str(row["winner_player_id"])
        first_rating = ratings.get(first, INITIAL_RATING)
        second_rating = ratings.get(second, INITIAL_RATING)
        expected_first = 1 / (1 + 10 ** ((second_rating - first_rating) / 400))
        actual_first = 1.0 if winner == first else 0.0
        change = K_FACTOR * (actual_first - expected_first)
        ratings[first] = first_rating + change
        ratings[second] = second_rating - change
        played[first] += 1
        played[second] += 1
    return rows, ratings, played


def build_source(games, as_of_utc, history, model_code_revision=None):
    """Create a prospective ATP/WTA Elo source, or explicitly withhold a thin-data forecast."""
    if not isinstance(history, list):
        raise ValueError("Tennis results history must be a list")
    as_of = _moment(as_of_utc)
    usable = {
        tour: _ratings(history, tour, as_of)
        for tour in sorted(TOURS)
    }
    training_rows = [row for tour in sorted(TOURS) for row in usable[tour][0]]
    encoded = json.dumps(training_rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    training_sha = hashlib.sha256(encoded.encode()).hexdigest()
    latest_training = max((_moment(row["available_at_utc"]) for row in training_rows), default=None)
    code_sha = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    provenance = {
        "model_code_sha256": code_sha,
        "model_code_revision": model_code_revision or os.environ.get("GITHUB_SHA"),
        "training_data_sha256": training_sha,
        "training_cutoff_utc": latest_training.isoformat().replace("+00:00", "Z") if latest_training else None,
        "predictor_input_sha256": hashlib.sha256(json.dumps(
            {"history_sha256": training_sha, "fixtures": games},
            sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest(),
        "predictor_input_as_of_utc": as_of.isoformat().replace("+00:00", "Z"),
        "training_match_count": len(training_rows),
        "model_family": "tennis-overall-player-elo",
        "k_factor": K_FACTOR,
        "minimum_prior_matches_per_player": MIN_PLAYER_MATCHES,
    }
    assumptions = [
        "ATP and WTA are rated in separate pools using only archived, completed ESPN matches.",
        "Overall player Elo starts at 1500 with K=24; tennis has no home-court advantage.",
        "This is an unvalidated baseline candidate; no bookmaker odds enter the model.",
    ]
    unresolved = [
        "Surface-specific performance is not modeled.",
        "Rankings, rest, workload, health, format and tournament round are not modeled.",
        "Independent chronological calibration and a mature holdout are still required.",
    ]
    events = []
    for game in games:
        tour = _tour(game)
        first_id = str(game.get("home_player_id") or "")
        second_id = str(game.get("away_player_id") or "")
        event = {
            "event_id": str(game["id"]),
            "start_utc": game["start_utc"],
            "home": game["home"],
            "away": game["away"],
            "home_player_id": first_id or None,
            "away_player_id": second_id or None,
            "model_version": "tennis-player-elo-overall-v2",
            "assumptions": assumptions,
            "unresolved_inputs": unresolved,
        }
        if _moment(game["start_utc"]) <= as_of:
            event["missing_baseline_reason"] = "fixture_not_pregame"
        elif tour not in TOURS:
            event["missing_baseline_reason"] = "unsupported_tour"
        elif not first_id or not second_id or first_id == second_id:
            event["missing_baseline_reason"] = "player_identity_unavailable"
        else:
            rows, ratings, played = usable[tour]
            first_count, second_count = played[first_id], played[second_id]
            event["prior_match_counts"] = {"player_a": first_count, "player_b": second_count}
            if min(first_count, second_count) < MIN_PLAYER_MATCHES:
                event["missing_baseline_reason"] = "insufficient_prior_matches_per_player"
            else:
                first_rating = ratings.get(first_id, INITIAL_RATING)
                second_rating = ratings.get(second_id, INITIAL_RATING)
                event["elo_p_home"] = round(
                    1 / (1 + 10 ** ((second_rating - first_rating) / 400)), 6)
                event["player_elo"] = {"player_a": round(first_rating, 2),
                                       "player_b": round(second_rating, 2)}
        events.append(event)
    return {
        "sport": "tennis",
        "as_of_utc": as_of.isoformat().replace("+00:00", "Z"),
        "odds_used_in_sport_model": False,
        "model_version": "tennis-player-elo-overall-v2",
        "model_provenance": provenance,
        "events": events,
        "source": "ESPN public scoreboard and prior completed results",
        "automatic_promotion": False,
        "note": "Candidate baseline only. A forecast is withheld until both players have five pregame matches in the captured history.",
    }
