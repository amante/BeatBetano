"""Bridge RotoWire's reconciled NHL projections into the challenger lineup path.

RotoWire remains an editorial projection source. This adapter preserves that
certainty and only emits a complete, identity-resolved 18-skater projection.
It never changes the Base forecast.
"""
import argparse
import json
from pathlib import Path

from nhl.pulso_pregame_v7 import parse_utc

KIND = "nhl_rotowire_reconciled_pregame_v475"
EVIDENCE_KIND = "nhl_pregame_player_evidence_v1"
EXCLUDED = {"OUT", "IR", "IR-LT", "IR-NR"}


def _line_groups(players, role, unit_field, slot_field, expected_unit_size, expected_unit_count):
    """Keep complete source-attested units; mark missing/incomplete units as gaps."""
    selected = [p for p in players if p.get("position_group") == role]
    groups = {}
    for player in selected:
        unit = player.get(unit_field)
        slot = player.get(slot_field)
        if (type(unit) is not int or not 1 <= unit <= expected_unit_count
                or type(slot) is not int or not 1 <= slot <= expected_unit_size):
            raise ValueError("RotoWire unit assignment missing or out of range")
        slots = groups.setdefault(unit, {})
        if slot in slots:
            raise ValueError("Duplicate RotoWire unit slot")
        slots[slot] = player

    ordered = []
    gaps = []
    expected_slots = list(range(1, expected_unit_size + 1))
    for number in range(1, expected_unit_count + 1):
        slots = groups.get(number, {})
        if sorted(slots) == expected_slots:
            ordered.append([
                {
                    "player_id": player["player_id"],
                    "name": player["resolved_name"],
                    "status_observation": player.get("reported_status"),
                    "identity_status": player.get("identity_status"),
                }
                for _, player in sorted(slots.items())
            ])
        else:
            ordered.append([])
            gaps.append({
                "unit": number,
                "captured_players": len(slots),
                "expected_players": expected_unit_size,
                "status": "incomplete_unit_omitted",
            })
    return ordered, gaps

def build(report, rotowire, feature_as_of_utc=None):
    if report.get("data_kind") != "source_readiness_only" or report.get("official_predictions") != 0:
        raise ValueError("Expected source-only NHL fixture report")
    if rotowire.get("kind") != KIND or rotowire.get("official") is not False:
        raise ValueError("Expected reconciled RotoWire observations")
    if rotowire.get("probabilities_modified") is not False:
        raise ValueError("RotoWire evidence must not contain a probability update")
    fixtures = {str(g["game_id"]): g for g in report.get("games", [])}
    cards = {str(g["game_id"]): g for g in rotowire.get("games", [])}
    if len(cards) != len(rotowire.get("games", [])):
        raise ValueError("Duplicate RotoWire fixture")
    # The reconciler attaches provenance to each fixture card, not the root
    # object. Accept that actual contract while validating it consistently.
    card_sources = [g.get("source") for g in rotowire.get("games", []) if isinstance(g.get("source"), dict)]
    source = rotowire.get("source") or (card_sources[0] if card_sources else {})
    url = source.get("url") or source.get("source_url")
    digest = source.get("page_sha256") or source.get("sha256")
    captured = source.get("captured_at_utc") or rotowire.get("captured_at_utc")
    if not isinstance(url, str) or not url.startswith("https://www.rotowire.com/"):
        raise ValueError("Unexpected RotoWire provenance")
    if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("RotoWire page digest missing")
    for card_source in card_sources:
        card_url = card_source.get("url") or card_source.get("source_url")
        card_digest = card_source.get("page_sha256") or card_source.get("sha256")
        if card_url != url or card_digest != digest:
            raise ValueError("Inconsistent RotoWire fixture provenance")
    captured_at = parse_utc(captured)
    if feature_as_of_utc is not None and parse_utc(feature_as_of_utc) < captured_at:
        raise ValueError("Feature cutoff precedes RotoWire capture")
    result = []
    for gid, fixture in fixtures.items():
        start = parse_utc(fixture["start_utc"])
        card = cards.get(gid)
        sides = {}
        for team in (fixture["home"], fixture["away"]):
            observed = (card or {}).get("teams", {}).get(team, {})
            side_status = observed.get("status")
            players = observed.get("players", [])
            side = {
                "status": "unavailable",
                "projected_skaters_identity_complete": False,
                "projected": {"forwards": [], "defense": [], "injuries": [], "scratches": []},
                "lineup_source": {
                    "provider": "RotoWire",
                    "url": url,
                    "sha256": digest,
                    "captured_at_utc": captured,
                    "certainty": "provider_listed_projection",
                    "official": False,
                },
            }
            if not card or side_status != "observed":
                side["reason"] = "rotowire_fixture_or_team_observation_missing"
                sides[team] = side
                continue
            if (card.get("home"), card.get("away")) != (fixture["home"], fixture["away"]):
                raise ValueError("RotoWire fixture identity mismatch")
            if captured_at >= start or (feature_as_of_utc and parse_utc(feature_as_of_utc) >= start):
                side["reason"] = "rotowire_capture_not_pregame"
                sides[team] = side
                continue
            # Keep DTD/LIKELY/EXPECTED as provider status observations. They are
            # not upgraded to confirmed; only explicit OUT/IR rows are removed.
            active = [
                p for p in players
                if p.get("position_group") in ("forward", "defense")
                and p.get("reported_status") not in EXCLUDED
                and type(p.get("player_id")) is int
                and isinstance(p.get("resolved_name"), str)
                and p.get("identity_status") in ("exact", "unique_initial_and_surname")
            ]
            ids = [p["player_id"] for p in active]
            complete = (
                len(ids) == 18 and len(set(ids)) == 18
                and len([p for p in active if p.get("position_group") == "forward"]) == 12
                and len([p for p in active if p.get("position_group") == "defense"]) == 6
            )
            try:
                forwards, missing_forward_units = _line_groups(
                    active, "forward", "projected_line_number", "line_slot_order", 3, 4)
                defense, missing_defense_units = _line_groups(
                    active, "defense", "projected_pair_number", "pair_slot_order", 2, 3)
                complete = complete and not missing_forward_units and not missing_defense_units
            except ValueError:
                forwards, defense, complete = [[], [], [], []], [[], [], []], False
                missing_forward_units = [{"unit": None, "status": "invalid_unit_assignment"}]
                missing_defense_units = [{"unit": None, "status": "invalid_unit_assignment"}]
            injuries = observed.get("injuries") or {}
            injury_rows = injuries.get("players", []) if isinstance(injuries, dict) else []
            side["status"] = "observed" if complete else "partial"
            side["projected_skaters_identity_complete"] = complete
            side["projected"] = {
                "forwards": forwards,
                "defense": defense,
                "incomplete_units": [
                    {**row, "unit_type": "forward"} for row in missing_forward_units
                ] + [
                    {**row, "unit_type": "defense_pair"} for row in missing_defense_units
                ],
                "injuries": [
                    {"player_id": p.get("player_id"), "name": p.get("resolved_name") or p.get("name"),
                     "status_observation": p.get("reported_status")}
                    for p in injury_rows
                ],
                "scratches": [
                    {"player_id": p.get("player_id"), "name": p.get("resolved_name"),
                     "status_observation": p.get("reported_status")}
                    for p in players if p.get("reported_status") in EXCLUDED
                ],
            }
            side["reported_statuses"] = [
                {"player_id": p["player_id"], "name": p["resolved_name"],
                 "status": p.get("reported_status") or "listed_without_status"}
                for p in active
            ]
            side["lineup_source"]["reported_statuses"] = side["reported_statuses"]
            if not complete:
                side["reason"] = "rotowire_projection_not_complete_identity_resolved_18_skater_set"
            sides[team] = side
        result.append({
            "game_id": gid, "home": fixture["home"], "away": fixture["away"],
            "start_utc": fixture["start_utc"],
            "feature_as_of_utc": captured,
            "teams": sides,
            "editorial_source": {"provider": "RotoWire", "url": url, "sha256": digest,
                                 "captured_at_utc": captured, "official": False},
        })
    return {
        "kind": EVIDENCE_KIND, "games": result, "source": source,
        "certainty": "provider_listed_projection",
        "probabilities_modified": False, "official": False,
        "limitations": [
            "RotoWire projected status is preserved as provider evidence, not independent confirmation.",
            "Explicit OUT/IR observations are excluded; DTD/LIKELY/EXPECTED remain visible and are not labeled confirmed.",
            "Only complete identity-resolved forward lines and defense pairs are included; incomplete units are recorded and omitted without implying a complete or confirmed lineup.",
            "This source bridge feeds the Experimental lineup scenario only; Base is not modified.",
        ],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", required=True)
    parser.add_argument("--rotowire", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    report = json.loads(Path(args.report).read_text())
    rotowire = json.loads(Path(args.rotowire).read_text())
    result = build(report, rotowire)
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({
        "games": len(result["games"]),
        "complete_team_projections": sum(
            side.get("projected_skaters_identity_complete", False)
            for game in result["games"] for side in game["teams"].values()
        ),
        "probabilities_modified": False,
    }))


if __name__ == "__main__":
    main()
