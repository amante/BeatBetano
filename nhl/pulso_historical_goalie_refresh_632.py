"""Refresh historical NHL goalie boxscores from the current official endpoint.

The immutable archive is only read for identity/labels. Fresh NHL boxscores are
stored separately with per-game URL and SHA-256 provenance, then used for a
chronology-safe historical feature rebuild. No official forecast is changed.
"""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from nhl.pulso_historical_boxscores_265 import capture
from nhl.pulso_historical_features_267 import produce


def refresh(labels_path, output_dir, archive_dir):
    labels_path = Path(labels_path)
    output_dir = Path(output_dir)
    archive_dir = Path(archive_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    archive_dir.mkdir(parents=True, exist_ok=True)
    with labels_path.open(newline="") as handle:
        labels = list(csv.DictReader(handle))
    if len(labels) != 2811:
        raise ValueError(f"Expected 2,811 immutable game labels, got {len(labels)}")
    capture_result = capture(labels, archive_dir)
    records = []
    sources = []
    for label in labels:
        path = archive_dir / (str(label["game_id"]) + ".json")
        if not path.is_file():
            continue
        record = json.loads(path.read_text())
        records.append(record)
        source = record.get("source") or {}
        sources.append({"game_id": str(label["game_id"]),
                        "date": label["date"],
                        "url": source.get("url"),
                        "sha256": source.get("sha256"),
                        "retrieved_at_utc": source.get("retrieved_at_utc"),
                        "verified_starters": bool(record.get("verified_starters"))})
    features = produce(labels, records)
    status_counts = Counter(row["status"] for row in capture_result["records"])
    starter_reports = {
        "kind": "nhl_historical_boxscore_refresh_632",
        "immutable_label_count": len(labels),
        "fresh_official_boxscores": len(records),
        "capture_attempted": capture_result["attempted"],
        "fresh_boxscores_with_both_explicit_starters": capture_result["with_explicit_starters"],
        "capture_status_counts": dict(sorted(status_counts.items())),
        "feature_eligible_games": features["eligible_count"],
        "feature_blocked_games": features["blocked_count"],
        "source": "NHL official gamecenter boxscore endpoint",
        "fresh_capture_is_postgame_evidence": True,
        "odds_used": False,
        "probabilities_changed": False,
        "sources": sources,
    }
    (output_dir / "historical_goalie_refresh_632.json").write_text(
        json.dumps(starter_reports, indent=2))
    (output_dir / "historical_goalie_features_267.json").write_text(
        json.dumps(features, indent=2))
    print(json.dumps({key: starter_reports[key] for key in (
        "immutable_label_count", "fresh_official_boxscores",
        "fresh_boxscores_with_both_explicit_starters",
        "capture_status_counts", "feature_eligible_games",
        "feature_blocked_games", "odds_used", "probabilities_changed")}))
    return starter_reports


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--labels", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--archive-dir", required=True)
    args = parser.parse_args()
    refresh(args.labels, args.output_dir, args.archive_dir)


if __name__ == "__main__":
    main()
