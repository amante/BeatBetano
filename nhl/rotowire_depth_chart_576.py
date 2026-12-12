"""Capture RotoWire NHL positional depth charts as source-linked evidence.

Depth-chart order is a roster hierarchy, not a projected game lineup. Explicit
provider status tags are preserved as observations and never converted into
confirmed game-day availability or probability adjustments.
"""
import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import Request, urlopen

from nhl.rotowire_evidence_475 import _resolve

URL = "https://www.rotowire.com/hockey/nhl-depth-charts/"
MAX_BYTES = 10_000_000
STATUS_RE = re.compile(r"\b(IR-LT|IR-NR|DTD|IR|OUT|PROBABLE|QUESTIONABLE|DOUBTFUL)\b", re.I)
ROLE_GROUP = {
    "left wing": ("LW", "forward"),
    "center": ("C", "forward"),
    "right wing": ("RW", "forward"),
    "left defenseman": ("LD", "defense"),
    "right defenseman": ("RD", "defense"),
    "goalie": ("G", "goalie"),
}
TEAM_NAMES = {
    "anaheim ducks": "ANA", "boston bruins": "BOS", "buffalo sabres": "BUF",
    "carolina hurricanes": "CAR", "columbus blue jackets": "CBJ",
    "calgary flames": "CGY", "chicago blackhawks": "CHI",
    "colorado avalanche": "COL", "dallas stars": "DAL", "detroit red wings": "DET",
    "edmonton oilers": "EDM", "florida panthers": "FLA", "los angeles kings": "LAK",
    "minnesota wild": "MIN", "montreal canadiens": "MTL", "new jersey devils": "NJD",
    "nashville predators": "NSH", "new york islanders": "NYI", "new york rangers": "NYR",
    "ottawa senators": "OTT", "philadelphia flyers": "PHI", "pittsburgh penguins": "PIT",
    "seattle kraken": "SEA", "san jose sharks": "SJS", "st louis blues": "STL",
    "tampa bay lightning": "TBL", "toronto maple leafs": "TOR", "utah mammoth": "UTA",
    "vancouver canucks": "VAN", "vegas golden knights": "VGK",
    "winnipeg jets": "WPG", "washington capitals": "WSH",
}
TEAM_CODES = set(TEAM_NAMES.values())


class Node:
    def __init__(self, tag, attrs=(), parent=None):
        self.tag = tag
        self.attrs = dict(attrs)
        self.classes = set(self.attrs.get("class", "").lower().split())
        self.parent = parent
        self.children = []
        self.parts = []
        self._text_cache = None

    def text(self):
        if self._text_cache is None:
            self._text_cache = " ".join(" ".join(self.parts + [child.text() for child in self.children]).split())
        return self._text_cache

    def descendants(self):
        for child in self.children:
            yield child
            yield from child.descendants()


class Parser(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
            "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("document")
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs, self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].children.append(Node(tag, attrs, self.stack[-1]))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data):
        if self.stack:
            self.stack[-1].parts.append(data)


def _clean(value):
    return " ".join(str(value or "").replace("\xa0", " ").split())


def _key(value):
    return re.sub(r"[^a-z0-9]+", " ", _clean(value).lower()).strip()


def fetch(opener=urlopen):
    request = Request(URL, headers={
        "User-Agent": "BeatBetano-PULSO/1.0",
        "Accept": "text/html",
    })
    with opener(request, timeout=25) as response:
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("RotoWire depth-chart page exceeds capture size limit")
    return raw, {"provider": "RotoWire", "url": URL,
                 "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
                 "sha256": hashlib.sha256(raw).hexdigest(), "official": False}


def _row_status(anchor):
    name = _clean(anchor.text())
    node = anchor.parent
    while node is not None:
        text = node.text()
        if name and name in text and len(text) <= 360:
            statuses = list(STATUS_RE.finditer(text))
            if statuses:
                return statuses[-1].group(1).upper()
        node = node.parent
    return None


def parse(raw):
    parser = Parser()
    parser.feed(raw.decode("utf-8", errors="replace"))
    teams = {}
    active_team = None
    active_role = None
    headings = {"h1", "h2", "h3", "h4", "h5", "h6"}
    for node in parser.root.descendants():
        text = _clean(node.text())
        direct = _clean(" ".join(node.parts))
        classes = node.classes
        is_header = node.tag in headings or any(
            token in class_name for class_name in classes
            for token in ("team-name", "team-header", "position-title", "depth-chart__heading")
        )
        if is_header:
            team_code = TEAM_NAMES.get(_key(text))
            if team_code:
                active_team = team_code
                active_role = None
                teams.setdefault(team_code, {"players": {}, "text_parts": []})
        role = ROLE_GROUP.get(_key(text))
        if role and active_team:
            active_role = role
        if active_team:
            teams.setdefault(active_team, {"players": {}, "text_parts": []})["text_parts"].append(direct)
        href = str(node.attrs.get("href", "")).lower()
        player_link = node.tag == "a" and ("player.php" in href or "/player/" in href or "/players/" in href)
        if active_team and active_role and player_link:
            name = _clean(node.text())
            if not name or len(name) > 90:
                continue
            row = teams[active_team]["players"].setdefault(active_role[0], [])
            if any(item["source_name"] == name for item in row):
                continue
            row.append({
                "source_name": name,
                "reported_status": _row_status(node),
                "source_position": active_role[0],
                "depth_rank": len(row) + 1,
            })
    output = {}
    for code, section in teams.items():
        section_text = _key(" ".join(section["text_parts"]))
        resolved = {}
        for position, players in section["players"].items():
            resolved[position] = players
        if any(resolved.values()):
            status = "captured"
        elif "reserved for rotowire subscribers" in section_text:
            status = "subscriber_restricted"
        else:
            status = "not_found"
        output[code] = {"status": status, "positions": resolved}
    return output


def _utc(value):
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timestamp must include timezone")
    return parsed.astimezone(timezone.utc)


def build(report, roster_data, raw=None, source=None, captured_at=None):
    if report.get("data_kind") != "source_readiness_only" or report.get("official_predictions") != 0:
        raise ValueError("Expected source-readiness NHL fixtures")
    rosters = roster_data.get("rosters")
    if not isinstance(rosters, list):
        raise ValueError("Official roster list missing")
    roster_by_team = {row.get("team"): row for row in rosters if isinstance(row, dict)}
    if len(roster_by_team) != len(rosters):
        raise ValueError("Invalid or duplicate official NHL roster")
    captured_at = captured_at or (source or {}).get("retrieved_at_utc")
    parsed = parse(raw) if raw is not None else {}
    games = []
    for fixture in report.get("games", []):
        start = _utc(fixture["start_utc"])
        on_time = bool(raw is not None and captured_at and _utc(captured_at) < start)
        teams = {}
        for code in (fixture["home"], fixture["away"]):
            roster = roster_by_team.get(code)
            section = parsed.get(code)
            if raw is None:
                teams[code] = {"status": "source_unavailable", "positions": {}}
                continue
            if not on_time:
                teams[code] = {"status": "source_not_available_before_puck_drop", "positions": {}}
                continue
            if not section:
                teams[code] = {"status": "not_found", "positions": {}}
                continue
            if section["status"] == "subscriber_restricted":
                teams[code] = {"status": "subscriber_restricted", "positions": {}}
                continue
            positions = {}
            for position, players in section["positions"].items():
                role = "goalie" if position == "G" else "defense" if position in ("LD", "RD") else "forward"
                positions[position] = []
                for player in players:
                    identity = _resolve(player["source_name"], roster, role) if roster else {
                        "name": player["source_name"], "player_id": None, "identity_status": "official_roster_missing"
                    }
                    positions[position].append({
                        **identity,
                        "depth_rank": player["depth_rank"],
                        "reported_status": player["reported_status"],
                        "status_is_provider_observation": True,
                    })
            teams[code] = {
                "status": "captured" if any(positions.values()) else "empty",
                "positions": positions,
                "unresolved_players": sum(
                    player.get("player_id") is None for group in positions.values() for player in group
                ),
            }
        games.append({
            "game_id": str(fixture["game_id"]), "home": fixture["home"], "away": fixture["away"],
            "start_utc": fixture["start_utc"],
            "status": "observed" if on_time else "source_unavailable" if raw is None else "late_source",
            "teams": teams,
            "source": {"provider": "RotoWire", "url": URL, "captured_at_utc": captured_at,
                       "sha256": (source or {}).get("sha256"), "official": False},
            "probabilities_modified": False,
        })
    return {
        "kind": "nhl_rotowire_depth_chart_capture_v1",
        "captured_at_utc": captured_at,
        "source_error": None if raw is not None else "RotoWire depth-chart page unavailable",
        "games": games, "official": False, "probabilities_modified": False,
        "note": "Positional depth order and status tags are provider observations, not game-day lineup or independent availability confirmation.",
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", required=True)
    parser.add_argument("--rosters", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    read = lambda path: json.loads(Path(path).read_text())
    report, rosters = read(args.report), read(args.rosters)
    raw = source = None
    try:
        raw, source = fetch()
    except Exception as error:
        source = {"provider": "RotoWire", "url": URL,
                  "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
                  "sha256": None, "official": False}
        result = build(report, rosters, raw=None, source=source)
        result["source_error"] = type(error).__name__ + ": " + str(error)[:200]
    else:
        result = build(report, rosters, raw=raw, source=source)
    target = Path(args.out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"games": len(result["games"]),
                      "captured_games": sum(g["status"] == "observed" for g in result["games"]),
                      "probabilities_modified": False,
                      "source_error": bool(result.get("source_error"))}))


if __name__ == "__main__":
    main()
