"""Chronological NHL schedule-timezone ablation; never changes published probabilities.

Venue offsets are a proxy for scheduled venue-to-venue timezone changes, not
verified travel itineraries or player circadian exposure. The official NHL
schedule is used only for fixture identity, start time, venue and timezone.
"""
import argparse
import json
import math
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.request import Request, urlopen

try:
    from nhl.historical_target_walkforward import (
        TEST_START, TUNE_END, TUNE_START, read_labels, timeline,
    )
except ModuleNotFoundError:
    from historical_target_walkforward import (
        TEST_START, TUNE_END, TUNE_START, read_labels, timeline,
    )


def _offset_minutes(value):
    if value == "Z":
        return 0
    match = re.fullmatch(r"([+-])(\d{2}):(\d{2})", str(value or ""))
    if not match:
        return None
    hours, minutes = int(match.group(2)), int(match.group(3))
    if hours > 14 or minutes > 59:
        return None
    return (1 if match.group(1) == "+" else -1) * (hours * 60 + minutes)


def _season(day):
    year, month = int(day[:4]), int(day[5:7])
    start = year if month >= 7 else year - 1
    return f"{start}{start + 1}"


def fetch_schedule(team, season, opener=urlopen):
    url = f"https://api-web.nhle.com/v1/club-schedule-season/{team}/{season}"
    request = Request(url, headers={"User-Agent": "PULSO-NHL-timezone-research/1.0"})
    with opener(request, timeout=25) as response:
        raw = response.read(8_000_001)
    if len(raw) > 8_000_000:
        raise ValueError(f"Oversized schedule response: {team}/{season}")
    payload = json.loads(raw)
    games = payload.get("games")
    if not isinstance(games, list):
        raise ValueError(f"Missing schedule games: {team}/{season}")
    return games


def collect_schedules(labels, get=fetch_schedule):
    season_teams = sorted({(_season(row["date"]), team)
                           for row in labels for team in (row["home"], row["away"])})
    schedules = {}
    errors = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(get, team, season): (season, team)
                   for season, team in season_teams}
        for future in as_completed(futures):
            season, team = futures[future]
            try:
                games = future.result()
                schedules[(season, team)] = games
            except (OSError, TimeoutError, ValueError, TypeError) as exc:
                errors.append({"season": season, "team": team,
                               "reason": type(exc).__name__})
    if errors:
        raise ValueError("Official NHL schedule coverage incomplete: " + json.dumps(errors[:12]))

    by_id = {}
    for (season, team), games in schedules.items():
        for game in games:
            gid = str(game.get("id", ""))
            if not gid:
                continue
            sides = {game.get("homeTeam", {}).get("abbrev"),
                     game.get("awayTeam", {}).get("abbrev")}
            if team not in sides:
                continue
            normalized = {
                "game_id": gid,
                "season": season,
                "start_utc": game.get("startTimeUTC"),
                "game_date": game.get("gameDate"),
                "home": game.get("homeTeam", {}).get("abbrev"),
                "away": game.get("awayTeam", {}).get("abbrev"),
                "state": game.get("gameState"),
                "venue_timezone": game.get("venueTimezone"),
                "venue_utc_offset": game.get("venueUTCOffset"),
            }
            existing = by_id.get(gid)
            if existing and existing != normalized:
                raise ValueError(f"Conflicting official schedule identity for {gid}")
            by_id[gid] = normalized
    return by_id


def timezone_context(labels, fixtures):
    by_team_season = {}
    for fixture in fixtures.values():
        for team in (fixture["home"], fixture["away"]):
            by_team_season.setdefault((fixture["season"], team), []).append(fixture)
    for values in by_team_season.values():
        values.sort(key=lambda item: (item.get("start_utc") or "", item["game_id"]))

    output = {}
    coverage = {"fixtures_matched": 0, "teams_with_prior_final_and_offsets": 0,
                "teams_missing_prior_fixture": 0,
                "teams_missing_timezone": 0, "same_date_prior_excluded": 0}
    for row in labels:
        gid = str(row["game_id"])
        current = fixtures.get(gid)
        if not current:
            raise ValueError(f"Official schedule missing labeled fixture {gid}")
        if (current["home"], current["away"]) != (row["home"], row["away"]):
            raise ValueError(f"Official schedule team mismatch for {gid}")
        coverage["fixtures_matched"] += 1
        sides = {}
        for team in (row["home"], row["away"]):
            same_team = by_team_season[(current["season"], team)]
            current_start = current.get("start_utc") or ""
            current_date = current.get("game_date") or row["date"]
            prior_candidates = [item for item in same_team
                                if item["game_id"] != gid
                                and (item.get("start_utc") or "") < current_start
                                and (item.get("game_date") or "") < current_date
                                and item.get("state") in ("OFF", "FINAL")]
            # Same-date fixtures are excluded because the historical snapshot
            # cannot establish their final-horn ordering at the pregame cutoff.
            if any(item["game_id"] != gid
                   and (item.get("game_date") or "") == current_date
                   and (item.get("start_utc") or "") < current_start
                   for item in same_team):
                coverage["same_date_prior_excluded"] += 1
            if not prior_candidates:
                coverage["teams_missing_prior_fixture"] += 1
                sides[team] = {"shift_hours": None, "status": "no_prior_completed_fixture"}
                continue
            prior = max(prior_candidates, key=lambda item: (item.get("start_utc") or "", item["game_id"]))
            old = _offset_minutes(prior.get("venue_utc_offset"))
            new = _offset_minutes(current.get("venue_utc_offset"))
            old_zone, new_zone = prior.get("venue_timezone"), current.get("venue_timezone")
            if old is None or new is None or not old_zone or not new_zone:
                coverage["teams_missing_timezone"] += 1
                sides[team] = {"shift_hours": None, "status": "venue_timezone_or_offset_missing"}
            else:
                coverage["teams_with_prior_final_and_offsets"] += 1
                # A daylight-saving offset change at the same venue is not travel.
                shift = 0 if old_zone == new_zone else (new - old) / 60
                sides[team] = {
                    "shift_hours": shift,
                    "direction": "eastward" if shift > 0 else "westward" if shift < 0 else "no_offset_change",
                    "prior_game_id": prior["game_id"],
                    "prior_start_utc": prior["start_utc"],
                    "prior_timezone": prior["venue_timezone"],
                    "current_timezone": current["venue_timezone"],
                    "status": "scheduled_venue_offsets_observed",
                }
        home, away = sides[row["home"]], sides[row["away"]]
        home_shift, away_shift = home.get("shift_hours"), away.get("shift_hours")
        if home_shift is not None and away_shift is not None:
            output[gid] = {
                "eastward_home_minus_away": max(home_shift, 0) - max(away_shift, 0),
                "westward_home_minus_away": min(home_shift, 0) - min(away_shift, 0),
                "raw_home_minus_away_offset_shift": home_shift - away_shift,
                "home": home, "away": away,
            }
        else:
            output[gid] = {"eastward_home_minus_away": 0.0,
                           "westward_home_minus_away": 0.0,
                           "raw_home_minus_away_offset_shift": 0.0,
                           "home": home, "away": away,
                           "comparable": False}
    return output, coverage


def _adjust(p, feature, coefficient):
    value = max(1e-8, min(1 - 1e-8, p))
    logit = math.log(value / (1 - value)) + coefficient * feature
    return 1 / (1 + math.exp(-max(-30, min(30, logit))))


def _score(rows, contexts, feature, coefficient):
    brier = log_loss = 0.0
    count = 0
    for row in rows:
        ctx = contexts[row["game_id"]]
        if ctx.get("comparable") is False:
            continue
        p = _adjust(row["probs"]["ml"][0], ctx[feature], coefficient)
        y = int(row["y"]["ml"] == "home")
        brier += (p - y) ** 2
        log_loss -= y * math.log(max(1e-12, p)) + (1 - y) * math.log(max(1e-12, 1 - p))
        count += 1
    if not count:
        raise ValueError(f"No comparable games for feature {feature}")
    return {"n": count, "brier": round(brier / count, 6),
            "log_loss": round(log_loss / count, 6)}


def evaluate(labels, fixtures):
    contexts, coverage = timezone_context(labels, fixtures)
    predictions = timeline(labels, 80, 0.5)
    tune = [row for row in predictions if TUNE_START <= row["date"] <= TUNE_END]
    holdout = [row for row in predictions if row["date"] >= TEST_START]
    grid = (-0.06, -0.03, 0.0, 0.03, 0.06)
    results = {}
    for feature in ("eastward_home_minus_away", "westward_home_minus_away",
                    "raw_home_minus_away_offset_shift"):
        selected = min(grid, key=lambda value: (_score(tune, contexts, feature, value)["log_loss"], value))
        results[feature] = {
            "selected_coefficient_on_tune_only": selected,
            "tune_baseline": _score(tune, contexts, feature, 0.0),
            "tune_candidate": _score(tune, contexts, feature, selected),
            "holdout_baseline": _score(holdout, contexts, feature, 0.0),
            "holdout_candidate": _score(holdout, contexts, feature, selected),
        }
    return {
        "kind": "nhl_schedule_timezone_shift_ablation_v1",
        "source_games": len(labels), "tune_window": [TUNE_START, TUNE_END],
        "holdout_from": TEST_START, "holdout_games": len(holdout),
        "coverage": coverage, "features": results,
        "data_policy": "Official schedule fixture metadata only; previous completed fixture from an earlier schedule date; same-date prior fixtures excluded.",
        "sealed_holdout_reused": True,
        "independent_validation": False,
        "probabilities_modified": False,
        "automatic_promotion": False,
        "limitations": [
            "Venue-to-venue offset difference is not a verified team itinerary or flight route.",
            "The schedule does not establish sleep, arrival time, player circadian phase, travel mode, or time spent at home between games.",
            "Eastward/westward coefficients are selected on the tuning window and are exploratory; no causal or physiological effect is claimed.",
            "The chronological holdout has already been used in prior NHL experiments and is not an independent confirmation.",
        ],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--labels", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    labels = read_labels(args.labels)
    fixtures = collect_schedules(labels)
    report = evaluate(labels, fixtures)
    target = Path(args.output)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
