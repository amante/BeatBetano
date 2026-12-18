"""Retrospective rotation proxy only. Run with python -m nhl.goalie_starter_replay DIR.

Use one final NHL gamecenter boxscore per file named GAME_ID.json.
Supply consecutive games from season start. No historical injury, roster,
confirmation or publication timestamps are inferred from the current game.
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

from nhl.goalie_starter_validation import player_key, rotation_distribution, stamp, summarize


def extract(box, team):
    if box["gameState"] not in ("FINAL", "OFF") or box["gameType"] != 2:
        raise ValueError("expected final regular-season game")
    side, = [s for s in ("homeTeam", "awayTeam") if box[s]["abbrev"] == team]
    goalies = box["playerByGameStats"][side]["goalies"]
    starter, = [player_key(g["playerId"]) for g in goalies if g.get("starter") is True]
    played = {player_key(g["playerId"]) for g in goalies if g["toi"] != "00:00"}
    return stamp(box["startTimeUTC"]), starter, played | {starter}


def rotation_pairs(games, recent_weight, rest_weight):
    last = {}
    history = []
    previous = None
    for start, actual, played in sorted(games):
        if previous and (start - previous).total_seconds() < 12 * 3600:
            raise ValueError("overlapping or implausibly close team games")
        if len(history) >= 5:
            # Rest is measured between puck drops, not from final horn.
            pool = [dict(player_id=i, season_starts=history.count(i),
                         recent_starts=history[-5:].count(i),
                         rest_hours=(start - last[i]).total_seconds() / 3600)
                    for i in sorted(last)]
            yield start, {"baseline": rotation_distribution(pool, last, 0, 0),
                          "challenger": rotation_distribution(pool, last, recent_weight, rest_weight),
                          "actual": actual}
        history.append(actual)
        last.update(dict.fromkeys(played, start))
        previous = start


def replay(boxes, team, recent_weight=0.5, rest_weight=0.25):
    seasons = defaultdict(list)
    seen = set()
    for box in boxes:
        game = str(box["id"])
        if game in seen:
            raise ValueError("duplicate game")
        seen.add(game)
        seasons[str(box["season"])].append(extract(box, team))

    reports = {}
    for season, games in sorted(seasons.items()):
        pairs = [p for _, p in rotation_pairs(games, recent_weight, rest_weight)]
        reports[season] = {"games": len(games), **summarize(pairs)}
    return {"team": team, "retrospective_proxy": True, "official": False, "seasons": reports}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--team", default="BOS")
    args = parser.parse_args()
    files = sorted(args.directory.glob("*.json"))
    if not files:
        parser.error("no boxscores")
    print(json.dumps(replay((json.loads(f.read_text()) for f in files), args.team), indent=2))
