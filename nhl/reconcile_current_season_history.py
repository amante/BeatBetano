"""Append current-season NHL postgame records to a verified historical base.

The immutable 2,811-game release remains untouched. This job stores only
completed regular-season games missing from that base and its prior deltas.
The resulting game-level archive is distinct from NHL Stats cumulative totals.
"""
import argparse
import hashlib
import json
import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path, PurePosixPath

import requests

from historical_game_collector import extract, fetch
from walkforward_calibration import fetch_season


def read_verified_base(archive_path, hashes_path, extract_dir, expected=2811):
    """Extract and verify a release archive against per-game SHA256 hashes."""
    hashes = json.loads(Path(hashes_path).read_text())
    if not isinstance(hashes, dict):
        raise ValueError("Invalid per-game hash manifest")
    hashes = {name: digest for name, digest in hashes.items()
              if re.fullmatch(r"[0-9]{10}\.json", name)}
    if len(hashes) != expected:
        raise ValueError(f"Expected {expected} per-game hashes; found {len(hashes)}")
    extract_dir = Path(extract_dir)
    extract_dir.mkdir(parents=True, exist_ok=True)
    games = {}
    import tarfile
    with tarfile.open(archive_path, "r:gz") as archive:
        for member in archive.getmembers():
            path = PurePosixPath(member.name)
            if path.is_absolute() or ".." in path.parts:
                raise ValueError("Unsafe archive path")
            if not member.isfile() or path.name == "manifest.json":
                continue
            if path.suffix != ".json" or path.name not in hashes:
                continue
            handle = archive.extractfile(member)
            if handle is None:
                raise ValueError("Unreadable archive member: " + path.name)
            raw = handle.read()
            if hashlib.sha256(raw).hexdigest() != hashes[path.name]:
                raise ValueError("Base archive hash mismatch: " + path.name)
            game = json.loads(raw)
            gid = str(game.get("game_id", ""))
            if gid != path.stem or gid in games:
                raise ValueError("Duplicate or mismatched base game ID")
            if not game.get("date") or not game.get("home") or not game.get("away"):
                raise ValueError("Incomplete base game identity")
            games[gid] = game
            destination = extract_dir / path.name
            destination.write_bytes(raw)
    if len(games) != expected:
        raise ValueError(f"Base archive has {len(games)} verified games; expected {expected}")
    return games


def read_prior_deltas(delta_dir, base_games):
    delta_dir = Path(delta_dir)
    delta_dir.mkdir(parents=True, exist_ok=True)
    games = {}
    for path in sorted(delta_dir.glob("*.json")):
        if path.name == "manifest.json":
            continue
        game = json.loads(path.read_text())
        gid = str(game.get("game_id", ""))
        if gid != path.stem or gid in games:
            raise ValueError("Duplicate or mismatched delta game ID")
        if gid in base_games:
            raise ValueError("Delta duplicates immutable baseline game: " + gid)
        if not isinstance(game.get("pbp_event_count"), int) or not (game.get("boxscore") or {}).get("player_by_game_stats"):
            raise ValueError("Incomplete prior delta: " + gid)
        games[gid] = game
    return games


def reconcile(archive_path, hashes_path, delta_dir, extract_dir, through, delay=1.5):
    cutoff = date.fromisoformat(through)
    base = read_verified_base(archive_path, hashes_path, extract_dir)
    prior = read_prior_deltas(delta_dir, base)
    base_end = max(date.fromisoformat(game["date"]) for game in base.values())
    if cutoff < base_end:
        raise ValueError("Cutoff precedes the immutable archive's latest game")
    if prior and max(date.fromisoformat(game["date"]) for game in prior.values()) > cutoff:
        raise ValueError("Cutoff precedes games already stored in the durable delta")
    start = base_end + timedelta(days=1)
    session = requests.Session()
    schedule, schedule_errors = fetch_season(
        lambda url: session.get(url, timeout=25), start, cutoff,
        pause=lambda: time.sleep(0.25),
    )
    if schedule_errors:
        raise RuntimeError("Official schedule incomplete: " + json.dumps(schedule_errors[:5]))
    known = set(base) | set(prior)
    missing = [row for row in schedule if str(row["id"]) not in known]
    new_games = []
    failures = []
    for row in missing:
        gid = str(row["id"])
        try:
            box = fetch(session, f"https://api-web.nhle.com/v1/gamecenter/{gid}/boxscore")
            time.sleep(delay)
            pbp = fetch(session, f"https://api-web.nhle.com/v1/gamecenter/{gid}/play-by-play")
            game = extract(row, box, pbp)
            if (not isinstance((game.get("boxscore") or {}).get("player_by_game_stats"), dict)
                    or not isinstance(game.get("pbp_event_count"), int)):
                raise ValueError("Missing player-by-game stats")
            if game.get("date") != row["date"]:
                raise ValueError("Game date mismatch")
            path = Path(delta_dir) / f"{gid}.json"
            raw = json.dumps(game, sort_keys=True, separators=(",", ":")).encode()
            path.write_bytes(raw)
            new_games.append({"game_id": gid, "date": row["date"], "sha256": hashlib.sha256(raw).hexdigest()})
            time.sleep(delay)
        except (requests.RequestException, ValueError, KeyError) as exc:
            failures.append({"game_id": gid, "date": row["date"], "error": str(exc)[:180]})
    if failures:
        raise RuntimeError("Some official games could not be captured: " + json.dumps(failures[:10]))
    delta_games = read_prior_deltas(delta_dir, base)
    expected_ids = {str(row["id"]) for row in schedule}
    covered_ids = expected_ids & set(delta_games)
    uncovered = sorted(expected_ids - covered_ids)
    if uncovered:
        raise RuntimeError("Missing completed games after capture: " + ",".join(uncovered[:20]))
    manifest = {
        "sport": "nhl",
        "season": f"{cutoff.year if cutoff.month >= 7 else cutoff.year - 1}{(cutoff.year if cutoff.month >= 7 else cutoff.year - 1) + 1}",
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": "NHL official schedule, gamecenter boxscore and play-by-play",
        "immutable_base": {"release": "nhl-historical-2811-2026", "games": len(base), "latest_game_date": base_end.isoformat(), "archive_sha256": hashlib.sha256(Path(archive_path).read_bytes()).hexdigest()},
        "delta": {"from_date": start.isoformat(), "through_date": cutoff.isoformat(), "scheduled_final_games": len(schedule), "already_captured": len(prior), "newly_captured": len(new_games), "cumulative_games": len(delta_games), "uncovered": 0},
        "merged_archive_game_count": len(base) + len(delta_games),
        "delta_game_hashes": sorted([
            {"game_id": gid, "date": game["date"],
             "sha256": hashlib.sha256((Path(delta_dir) / f"{gid}.json").read_bytes()).hexdigest()}
            for gid, game in delta_games.items()
        ], key=lambda row: (row["date"], row["game_id"])),
        "odds_used": False,
        "pregame_features": False,
        "note": "Postgame detail records extend the immutable base. Do not use same-game postgame values as pregame predictors.",
    }
    destination = Path(delta_dir) / "manifest.json"
    destination.write_text(json.dumps(manifest, indent=2))
    return manifest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", required=True)
    parser.add_argument("--archive-hashes", required=True)
    parser.add_argument("--delta-dir", required=True)
    parser.add_argument("--base-output-dir", required=True)
    parser.add_argument("--through", required=True)
    parser.add_argument("--delay", type=float, default=1.5)
    args = parser.parse_args()
    if args.delay < 0.5:
        raise ValueError("Delay must be at least 0.5 seconds")
    result = reconcile(args.archive, args.archive_hashes, args.delta_dir,
                       args.base_output_dir, args.through, args.delay)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
