"""Join frozen joint_match_inputs_321 batches to optional official final boxscores."""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from nhl.goalie_starter_replay import extract
from nhl.goalie_starter_shadow import candidate_distribution
from nhl.goalie_starter_validation import stamp, summarize


def forecast(team, captured):
    audit = team.get("availability_audit") or {}
    if (audit.get("capture_status") != "captured" or audit.get("report_status") != "observed"
            or not audit.get("source_captured_at_utc")
            or stamp(audit["source_captured_at_utc"]) > captured):
        return "availability_unverified", None
    out = {p["player_id"] for p in audit["players"]
           if p.get("decision") == "goalie_status_routed_to_goalie_context"}
    distribution = team["goalie_start_distribution"]
    candidates = team["goalie_candidates"]
    confirmed = distribution.get("player_id") if distribution.get("provider_confirmed") is True else None
    if confirmed is not None and (confirmed in out or confirmed not in {g["player_id"] for g in candidates}):
        return "confirmation_conflict", None
    base = candidate_distribution(candidates, distribution.get("team_games_played"))
    if base["status"] != "complete_historical_share":
        return "confirmed_incomplete" if confirmed is not None else "incomplete", None
    weights = base["weights"]
    active = {i: w for i, w in weights.items() if int(i) not in out}
    total = sum(active.values())
    if confirmed is not None:
        alt = {i: float(int(i) == confirmed) for i in weights}
        group = "confirmed"
    elif total:
        alt = {i: active.get(i, 0) / total for i in weights}
        group = "unconfirmed"
    else:
        return "no_active_mass", None
    return group, {"baseline": weights, "challenger": alt}


def audit(batches, directory):
    frozen = {}
    counts = Counter()
    for batch in batches:
        generated = stamp(batch["generated_at_utc"])
        for game in batch["games"]:
            start = stamp(game["start_utc"])
            captured = stamp(game["captured_at_utc"])
            if (game.get("poststart_reconstruction") is not False or not captured <= generated < start
                    or batch.get("odds_used") is not False):
                counts["rejected_snapshots"] += 1
                continue
            key = str(int(game["game_id"]))
            if key not in frozen or generated > frozen[key][0]:
                frozen[key] = generated, game
    paired = defaultdict(list)
    for game_id, (_, game) in frozen.items():
        path = directory / (game_id + ".json")
        box = json.loads(path.read_text()) if path.exists() else None
        if box and (str(box["id"]) != game_id or stamp(box["startTimeUTC"]) != stamp(game["start_utc"])
                    or any(box[s+"Team"]["abbrev"] != game[s] for s in ("home", "away"))):
            raise ValueError("mismatched boxscore")
        for code in (game["home"], game["away"]):
            team = game["teams"][code]
            group, pair = forecast(team, stamp(game["captured_at_utc"]))
            counts[group] += 1
            if not box or box["gameState"] not in ("FINAL", "OFF"):
                counts["pending"] += 1
                continue
            _, starter, _ = extract(box, code)
            if group in ("confirmed", "confirmed_incomplete"):
                counts["provider_scored"] += 1
                counts["provider_correct"] += int(starter == str(team["goalie_start_distribution"]["player_id"]))
            if pair:
                paired[group].append(dict(pair, actual=starter))
    return {"official": False, "games": len(frozen), "counts": dict(counts),
            "paired": {g: summarize(rows) for g, rows in paired.items()}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("batches", type=Path, nargs="+")
    args = parser.parse_args()
    print(json.dumps(audit((json.loads(p.read_text()) for p in args.batches), args.directory), indent=2))
