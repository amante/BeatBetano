"""Capture and attach RotoWire NHL pregame observations to forecast fixtures.

RotoWire identities are reconciled against current official NHL rosters. These
remain provider observations, not official confirmations or probability inputs.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from nhl.official_roster_snapshot import fetch as fetch_roster
from nhl.rotowire_evidence_475 import reconcile
from nhl.rotowire_pregame_capture_454 import build, fetch


def _readiness_report(score):
    games = []
    for game in score.get("games", []):
        if game.get("gameType") != 2:
            continue
        home = game.get("homeTeam", {}).get("abbrev")
        away = game.get("awayTeam", {}).get("abbrev")
        game_id = str(game.get("id", ""))
        start = game.get("startTimeUTC")
        if not (game_id and home and away and start):
            continue
        games.append({
            "game_id": game_id, "home": home, "away": away,
            "start_utc": start,
        })
    return {"data_kind": "source_readiness_only", "official_predictions": 0, "games": games}


def capture_for_score(score):
    """Fail closed per source/team; preserve a game-level unavailable reason."""
    report = _readiness_report(score)
    try:
        raw, metadata = fetch()
        capture = build(raw, report, metadata["retrieved_at_utc"])
    except Exception as error:
        captured_at = datetime.now(timezone.utc).isoformat()
        capture = {
            "kind": "nhl_rotowire_pregame_capture_454",
            "captured_at_utc": captured_at,
            "source": {"source_url": "https://www.rotowire.com/hockey/nhl-lineups.php"},
            "games": [], "unmatched_cards": [],
            "source_error": type(error).__name__ + ": " + str(error)[:240],
            "probabilities_modified": False, "official": False,
        }

    teams = sorted({
        team for game in capture.get("games", [])
        for team in (game.get("home"), game.get("away")) if team
    })
    rosters = []
    roster_errors = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(fetch_roster, team): team for team in teams}
        for future in as_completed(futures):
            team = futures[future]
            try:
                rosters.append(future.result())
            except Exception as error:
                roster_errors[team] = type(error).__name__ + ": " + str(error)[:160]

    result = reconcile(report, capture, {"rosters": rosters})
    result["roster_capture_errors"] = roster_errors
    result["probabilities_modified"] = False
    return result


def by_event(report):
    return {str(game["game_id"]): game for game in report.get("games", [])}


def summary(game):
    if not isinstance(game, dict) or game.get("status") != "observed":
        reason = (game or {}).get("reason") or (game or {}).get("source_error") or "fuente o roster no disponible"
        return "RotoWire pregame no disponible: " + str(reason)[:180] + "."
    team_summaries = []
    for side in ("away", "home"):
        row = game.get("teams", {}).get(game.get(side), {})
        goalie = row.get("goalie") or {}
        goalie_name = goalie.get("resolved_name") or goalie.get("name")
        goalie_label = ("arquero observado " + goalie_name) if goalie_name else "arquero sin identificar"
        def resolved(section):
            players = (section or {}).get("players", [])
            return sum(player.get("player_id") is not None for player in players), len(players)
        pp1, pp2 = resolved(row.get("power_play_1")), resolved(row.get("power_play_2"))
        injuries = row.get("injuries", {}).get("players", [])
        team_summaries.append(
            f"{game.get(side)}: {goalie_label}; PP1 {pp1[0]}/{pp1[1]} IDs; "
            f"PP2 {pp2[0]}/{pp2[1]} IDs; {len(injuries)} bajas observadas"
        )
    return "RotoWire pregame observado (sin efecto probabilístico): " + " · ".join(team_summaries) + "."
