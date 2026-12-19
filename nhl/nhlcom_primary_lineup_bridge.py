"""Use NHL.com projected lines as primary and RotoWire and previous participation as explicit experimental fallbacks.

The editorial projection remains a projection, not a confirmed lineup. Names are
resolved against point-in-time official rosters; unresolved identities remain
visible and cannot be promoted to confirmed starters. Goalie confirmation is
never inferred here and continues to come from the separate RotoWire pathway.
"""
import argparse
import hashlib
import json
import re
import unicodedata
from datetime import date, datetime, timezone, timedelta
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

from nhl.pulso_pregame_v7 import parse_utc

KIND = "nhl_pregame_player_evidence_v1"
ROTOWIRE_KIND = "nhl_rotowire_reconciled_pregame_v475"
NHL_URL = "https://www.nhl.com/news/nhl-lineup-projections-2026-27-season"
EXCLUDED = {"OUT", "IR", "IR-LT", "IR-NR"}
TEAM_CODES = {
    "ducks":"ANA", "bruins":"BOS", "sabres":"BUF", "hurricanes":"CAR",
    "blue jackets":"CBJ", "flames":"CGY", "blackhawks":"CHI", "avalanche":"COL",
    "stars":"DAL", "red wings":"DET", "oilers":"EDM", "panthers":"FLA",
    "kings":"LAK", "wild":"MIN", "canadiens":"MTL", "devils":"NJD",
    "predators":"NSH", "islanders":"NYI", "rangers":"NYR", "senators":"OTT",
    "flyers":"PHI", "penguins":"PIT", "kraken":"SEA", "sharks":"SJS",
    "blues":"STL", "lightning":"TBL", "maple leafs":"TOR", "mammoth":"UTA",
    "canucks":"VAN", "golden knights":"VGK", "jets":"WPG", "capitals":"WSH",
}

class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = 0
    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self.skip += 1
        if tag in ("p", "h1", "h2", "h3", "h4", "li", "div", "br"):
            self.parts.append("\n")
    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self.skip:
            self.skip -= 1
        if tag in ("p", "h1", "h2", "h3", "h4", "li", "div"):
            self.parts.append("\n")
    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)

def norm(value):
    value = unicodedata.normalize("NFKD", str(value or "").casefold())
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9 ]", "", value).strip()

def article_date(raw_html):
    parser = VisibleText()
    parser.feed(raw_html.decode("utf-8", "replace"))
    text = re.sub(r"\s+", " ", "".join(parser.parts))
    byline = text.find("By NHL.com")
    if byline < 0:
        return None
    match = re.search(r"\b([A-Z][a-z]+\s+\d{1,2},\s+\d{4})\b", text[byline:])
    if not match:
        return None
    try:
        return datetime.strptime(match.group(1), "%B %d, %Y").date().isoformat()
    except ValueError:
        return None

WEEKDAYS = ("MONDAY","TUESDAY","WEDNESDAY","THURSDAY","FRIDAY","SATURDAY","SUNDAY")
MATCH = re.compile(r"^(.+?)\s+\([0-9-]+\)\s+at\s+(.+?)\s+\([0-9-]+\)$", re.I)
KICKOFF = re.compile(r"^(\d{1,2})(?::(\d{2}))?\s*([ap])\.m\.\s*ET(?:[;,]|$)", re.I)

def fixture_blocks(raw, published, fixture):
    """Read the day, away/home and ET start in the raw editorial game section.

    An article posted Friday can explicitly preview Saturday; the article's
    date alone never licenses reusing a lineup from another fixture.
    """
    parser = VisibleText()
    parser.feed(raw.decode("utf-8", "replace"))
    days = date.fromisoformat(published)
    match_day = days
    start = parse_utc(fixture["start_utc"]).astimezone(ZoneInfo("America/New_York"))
    current = None
    blocks = []
    matches = []
    saw_match = False
    active = None
    def close_game():
        if current and current["day"] == start.date() and current["teams"] == (fixture["away"], fixture["home"]) and current["clock"] == (start.hour,start.minute):
            if len(blocks) == 2 and {b["team"] for b in blocks} == set(current["teams"]):
                matches.append({b["team"]:b for b in blocks})
    for raw_line in "".join(parser.parts).splitlines():
        line = " ".join(raw_line.split())
        if not line:
            continue
        if line in WEEKDAYS:
            close_game()
            offset = (WEEKDAYS.index(line) - days.weekday()) % 7
            match_day = days + timedelta(days=offset) if offset <= 1 else None
            current, blocks, active = None, [], None
            continue
        heading = MATCH.fullmatch(line)
        if heading:
            close_game()
            saw_match = True
            current = dict(day=match_day, teams=tuple(TEAM_CODES.get(norm(x)) for x in heading.groups()),clock=None)
            blocks, active = [], None
            continue
        if current is None:
            continue
        clock = KICKOFF.match(line)
        if clock and not blocks:
            hour, minute, ampm = clock.groups()
            if 1<=int(hour)<=12 and int(minute or 0)<60:
                current["clock"]=(int(hour)%12+(12 if ampm.lower()=="p" else 0),int(minute or 0))
            continue
        if line.lower().endswith(" projected lineup"):
            name = line[:-len(" projected lineup")]
            team=TEAM_CODES.get(norm(name))
            active = dict(team=team,reported_team_name=name,lines=[],injured=[],scratched=[])
            blocks.append(active)
            continue
        if line=="Status report":
            active=None
        if active is None:
            continue
        if line.startswith(("Injured:","Scratched:")):
            key="injured" if line.startswith("Injured:") else "scratched"
            # Split only outside parentheses; descriptions are not player names.
            names=re.split(r",\s*(?![^()]*\))",line.split(":",1)[1])
            active[key]=[re.sub(r"\s*\([^)]*\)","",n).strip() for n in names if n.strip().lower() not in ("","none")]
        elif not active["injured"] and not active["scratched"] and len(active["lines"])<12:
            active["lines"].append(line)
    close_game()
    return (matches[0] if len(matches)==1 else None), saw_match

def resolve_name(name, roster_players, role):
    key = norm(name)
    exact = [p for p in roster_players if norm(p.get("full_name")) == key and p.get("position_group") == role]
    if len(exact) == 1:
        return exact[0], "exact"
    parts = key.split()
    if len(parts) >= 2:
        surname = parts[-1]
        first = parts[0]
        candidates = []
        for p in roster_players:
            full = norm(p.get("full_name")).split()
            if not full or p.get("position_group") != role or full[-1] != surname:
                continue
            if len(first) == 1 and full[0].startswith(first):
                candidates.append(p)
            elif len(first) > 1 and full[0].startswith(first):
                candidates.append(p)
        if len(candidates) == 1:
            return candidates[0], "unique_initial_and_surname"
    return None, "unresolved"

def parse_units(block):
    forwards, defense = [], []
    for raw_line in block.get("lines", []):
        names = [part.strip() for part in re.split(r"\s+--\s+|\s+[–—]\s+", raw_line) if part.strip()]
        if len(names) == 3 and len(forwards) < 4:
            forwards.append(names)
        elif len(names) == 2 and len(defense) < 3:
            defense.append(names)
    forwards += [[] for _ in range(4 - len(forwards))]
    defense += [[] for _ in range(3 - len(defense))]
    return forwards, defense

def _rotowire_games(rotowire):
    if (rotowire.get("kind") != ROTOWIRE_KIND or rotowire.get("official") is not False
            or rotowire.get("probabilities_modified") is not False):
        raise ValueError("Expected reconciled RotoWire observations")
    games = {str(g.get("game_id")): g for g in rotowire.get("games", [])}
    if len(games) != len(rotowire.get("games", [])):
        raise ValueError("Duplicate RotoWire fixture")
    return games

def build(report, editorial_capture, rosters_capture, editorial_raw, rotowire):
    if report.get("data_kind") != "source_readiness_only" or report.get("official_predictions") != 0:
        raise ValueError("Expected source-only NHL fixture report")
    if editorial_capture.get("fetch_error"):
        raise ValueError("NHL.com editorial capture failed: " + str(editorial_capture["fetch_error"]))
    observation = editorial_capture.get("observation")
    if not isinstance(observation, dict) or observation.get("source_url") != NHL_URL:
        raise ValueError("Expected the approved NHL.com projected-lineup source")
    url = observation["source_url"]
    digest = observation.get("raw_sha256")
    captured = observation.get("retrieved_at")
    if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("NHL.com article digest missing")
    captured_at = parse_utc(captured)
    if hashlib.sha256(editorial_raw).hexdigest() != digest:
        raise ValueError("NHL.com raw article does not match captured digest")
    published = article_date(editorial_raw)
    if not published:
        raise ValueError("NHL.com article publication date could not be verified")
    report_day = date.fromisoformat(report["date"])
    date_matches = date.fromisoformat(published) == report_day
    source = {"provider": "NHL.com", "url": url, "sha256": digest,
              "captured_at_utc": captured, "publication_date": published}
    # Keep the capture for audit, but never cite another day's lines as game evidence.
    # Projection provenance is assigned per fixture after explicit section matching.
    if not editorial_capture.get("fixture_attested") is False:
        raise ValueError("Unexpected editorial capture attestation state")
    roster_rows = rosters_capture.get("rosters")
    if not isinstance(roster_rows, list):
        raise ValueError("Official roster candidate list missing")
    rosters = {row.get("team"): row for row in roster_rows}
    if len(rosters) != len(roster_rows):
        raise ValueError("Duplicate official team roster")
    blocks = observation.get("blocks")
    if not isinstance(blocks, list):
        raise ValueError("NHL.com projected lineup blocks missing")
    block_by_team = {}
    for block in (blocks if date_matches else []):
        code = TEAM_CODES.get(norm(block.get("reported_team_name")))
        if not code or code in block_by_team:
            continue
        block_by_team[code] = block
    rw_games = _rotowire_games(rotowire)
    rw_source = rotowire.get("source") or {}
    source_out = []
    for game in report.get("games", []):
        gid = str(game["game_id"])
        start = parse_utc(game["start_utc"])
        if start <= captured_at or start <= parse_utc(report["generated_at_utc"]):
            continue
        if start.astimezone(ZoneInfo("America/New_York")).date() != report_day:
            continue
        matched, saw_match = fixture_blocks(editorial_raw, published, game)
        # Same-day legacy captures without fixture headings remain compatible;
        # next-day projections always require an explicit section + matchup + clock.
        primary_blocks = matched if matched is not None else (block_by_team if date_matches and not saw_match else {})
        projection = dict(source, certainty="projected", official=False,
                          fixture_date=report["date"], fixture_attested=matched is not None) if (matched is not None or (date_matches and not saw_match)) else None
        sides = {}
        for code in (game["home"], game["away"]):
            roster = rosters.get(code)
            block = primary_blocks.get(code)
            side = {
                "status": "unavailable",
                "projected_skaters_identity_complete": False,
                "projected_skaters_identity_coverage": {"unresolved_names": []},
                "projected": {"forwards": [[], [], [], []], "defense": [[], [], []],
                              "injuries": [], "scratches": []},
                "lineup_source": projection,
                "rotowire_supplement": {"provider": "RotoWire", "status": "unavailable",
                                        "goalie_and_status_data_used_by_separate_path": True},
                "availability_conflict": False,
            }
            if projection is None:
                side["reason"] = "NHL.com game date / matchup / start time not attested"
                side["projected"] = {key: [] for key in side["projected"]}
                sides[code] = side
                continue
            if not roster or not block:
                side["reason"] = "NHL.com projection or point-in-time roster missing"
                sides[code] = side
                continue
            roster_as_of = parse_utc(roster["as_of"])
            if roster_as_of > captured_at:
                raise ValueError("Official roster snapshot is newer than NHL.com article capture")
            raw_forwards, raw_defense = parse_units(block)
            goalie_names = []
            for line in block.get("lines", []):
                if "--" in line or "—" in line or "–" in line:
                    continue
                g, identity = resolve_name(line, roster["players"], "goalie")
                if g and type(g.get("player_id")) is int:
                    goalie_names.append(dict(player_id=g["player_id"], name=g["full_name"], personnel_source="NHL.com projected report"))
            side["supplemental_goalie_candidates"] = goalie_names
            unresolved = []
            seen = set()
            def resolved_groups(raw_groups, role):
                output = []
                for unit_index, names in enumerate(raw_groups, 1):
                    row = []
                    for name in names:
                        person, identity = resolve_name(name, roster["players"], role)
                        if not person or type(person.get("player_id")) is not int or person["player_id"] in seen:
                            unresolved.append(name)
                            row.append({"player_id": None, "name": name, "identity_resolved": False,
                                        "identity_status": "unresolved", "position_group": role,
                                        "line_number": unit_index})
                            continue
                        seen.add(person["player_id"])
                        row.append({"player_id": person["player_id"], "name": name,
                                    "identity_resolved": True, "identity_status": identity,
                                    "position_group": role, "line_number": unit_index})
                    output.append(row)
                return output
            forwards = resolved_groups(raw_forwards, "forward")
            defense = resolved_groups(raw_defense, "defense")
            projected_ids = {p["player_id"] for group in forwards + defense for p in group
                             if p.get("identity_resolved") and p.get("player_id") is not None}
            all_slots = sum(len(x) for x in raw_forwards) + sum(len(x) for x in raw_defense)
            complete = (all(len(x) == 3 for x in raw_forwards) and len(raw_forwards) == 4
                        and all(len(x) == 2 for x in raw_defense) and len(raw_defense) == 3
                        and all(len(x) == size for x, size in zip(forwards, [3]*4))
                        and all(len(x) == size for x, size in zip(defense, [2]*3))
                        and len(projected_ids) == 18 and not unresolved)
            # NHL.com scratch/injury names are observations; RotoWire adds
            # identity-resolved provider status and goalie assertions separately.
            for field, names in (("injuries", block.get("injured", [])),
                                 ("scratches", block.get("scratched", []))):
                for name in names:
                    matches = [p for p in roster["players"] if norm(p.get("full_name")) == norm(name)]
                    if len(matches) == 1:
                        p = matches[0]
                        side["projected"][field].append({"player_id": p["player_id"], "name": name,
                            "identity_resolved": True, "position_group": p.get("position_group"),
                            "position_code": p.get("position_code"), "source": "NHL.com projected report"})
                    elif name:
                        unresolved.append(name)
            rw_game = rw_games.get(gid)
            rw_team = (rw_game or {}).get("teams", {}).get(code, {})
            rw_rows = []
            for player in rw_team.get("players", []):
                if type(player.get("player_id")) is int and player.get("identity_status") in ("exact", "unique_initial_and_surname"):
                    rw_rows.append({"player_id": player["player_id"],
                        "name": player.get("resolved_name") or player.get("name"),
                        "reported_status": player.get("reported_status"),
                        "identity_status": player.get("identity_status"),
                        "position_group": player.get("position_group"), "source": "RotoWire"})
                    if player.get("reported_status") in EXCLUDED:
                        field = "injuries" if player.get("reported_status") in {"IR", "IR-LT", "IR-NR"} else "scratches"
                        if not any(p.get("player_id") == player["player_id"] for p in side["projected"][field]):
                            side["projected"][field].append({"player_id": player["player_id"],
                                "name": player.get("resolved_name") or player.get("name"),
                                "identity_resolved": True, "position_group": player.get("position_group"),
                                "position_code": player.get("position_observation"),
                                "reported_status": player.get("reported_status"), "source": "RotoWire"})
            side["status"] = "observed" if complete else ("partial" if projected_ids else "unavailable")
            side["projected_skaters_identity_complete"] = complete
            side["projected_skaters_identity_coverage"] = {
                "expected": 18, "captured": all_slots, "resolved": len(projected_ids),
                "unresolved_names": sorted(set(unresolved))}
            side["projected"]["forwards"] = forwards
            side["projected"]["defense"] = defense
            side["reported_statuses"] = rw_rows
            side["rotowire_supplement"] = {"provider": "RotoWire",
                "status": "observed" if rw_team.get("status") == "observed" else "unavailable",
                "captured_at_utc": (rw_game or {}).get("source", {}).get("captured_at_utc"),
                "goalie_and_status_data_used_by_separate_path": True,
                "reported_statuses": rw_rows}
            sides[code] = side
        source_out.append({"game_id": gid, "home": game["home"], "away": game["away"],
            "start_utc": game["start_utc"], "feature_as_of_utc": captured_at.isoformat(),
            "teams": sides, "editorial_source": projection})
    return {"kind": KIND, "games": source_out, "as_of_utc": captured_at.isoformat(),
        "source": source, "schedule_date": report["date"], "publication_date_matches": date_matches,
        "supplemental_source": {"provider": "RotoWire", "source": rw_source,
        "role": "availability, goalie assertions and supplementary player statuses"},
        "certainty": "projected" if any(g["editorial_source"] for g in source_out) else "unavailable",
        "probabilities_modified": False, "official": False,
        "limitations": ["NHL.com is primary for projected forward lines and defense pairs.",
         "RotoWire supplements provider player statuses; its lines do not replace NHL.com projections.",
         "Goalies named in the NHL.com article are not treated as confirmed starters.",
         "Projections do not mean confirmed participation; unresolved identities remain excluded.",
         "This bridge feeds Experimental only; Base is unchanged."]}

def summarize_coverage(result):
    """Summarize the same reconciled NHL.com artifact consumed by Experimental."""
    teams = [team for game in result.get("games", []) for team in game.get("teams", {}).values()]
    complete = sum(team.get("status") == "observed" for team in teams)
    partial = sum(team.get("status") == "partial" for team in teams)
    unavailable = sum(team.get("status") == "unavailable" for team in teams)
    coverage = [team.get("projected_skaters_identity_coverage", {}) for team in teams]
    return {
        "games": len(result.get("games", [])),
        "teams_with_lineup": complete + partial,
        "complete_teams": complete,
        "partial_teams": partial,
        "unavailable_teams": unavailable,
        "resolved_skaters": sum(int(row.get("resolved", 0) or 0) for row in coverage),
        "source_primary": "NHL.com",
        "supplement": "RotoWire",
        "probabilities_modified": False,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--depth-chart")
    parser.add_argument("--prior-lineup")
    parser.add_argument("--alternate-sources")
    for arg in ("report", "editorial", "editorial-raw", "rosters", "rotowire", "output"):
        parser.add_argument("--" + arg, required=True)
    args = parser.parse_args()
    def read(path):
        return json.loads(Path(path).read_text())
    result = build(read(args.report), read(args.editorial), read(args.rosters),
                   Path(args.editorial_raw).read_bytes(), read(args.rotowire))
    from nhl.lineup_fallback_653 import apply
    result = apply(result, read(args.rosters), read(args.rotowire),
                   read(args.depth_chart) if args.depth_chart else None,
                   read(args.prior_lineup) if args.prior_lineup else None,
                   read(args.alternate_sources) if args.alternate_sources else None)
    result["limitations"].append("Fallback selections are experimental personnel estimates; numbered slots are not observed even-strength combinations.")
    if any(side.get("fallback_personnel") for game in result["games"] for side in game["teams"].values()):
        result["certainty"] = "mixed_projected_and_experimental_personnel"
    if not result["publication_date_matches"]:
        print(f"NHL.com publication {result['source']['publication_date']}; "+
              f"fixture-attested projections: {sum(bool(g.get('editorial_source')) for g in result['games'])}/{len(result['games'])}.")
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(summarize_coverage(result), indent=2))

if __name__ == "__main__":
    main()
