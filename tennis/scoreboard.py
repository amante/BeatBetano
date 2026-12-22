"""Shared singles parser for ESPN daily capture and historical backfill."""
from datetime import datetime, timezone
import re

TOURS = {"ATP", "WTA"}
FINAL = {"STATUS_FINAL", "STATUS_FULL_TIME", "FINAL"}


def moment(value):
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timezone required")
    return dt.astimezone(timezone.utc)


def event_key(row):
    if row.get("sport") == "tennis":
        return ("tennis", str(row.get("league") or row.get("competition")).upper(),
                str(row.get("source_event_id") or row.get("id")))
    return (row.get("sport"), str(row.get("id")))


def draw_tour(draw):
    """Determine circuit from the ESPN draw, never from the endpoint alone."""
    slug = str(draw.get("slug") or "").strip().lower()
    label = str(draw.get("displayName") or draw.get("text") or "").strip().lower()
    if "double" in slug or "double" in label:
        return "doubles"
    if slug == "mens-singles" or label == "men's singles":
        return "ATP"
    if slug == "womens-singles" or label == "women's singles":
        return "WTA"
    return None


def athlete_id(player):
    """ESPN tennis identifies the athlete at competitor.id; older layouts nest it."""
    athlete = player.get("athlete") or {}
    if not athlete or player.get("type") not in (None, "athlete"):
        raise ValueError("competitor is not an individual athlete")
    direct = str(player.get("id") or "")
    nested = str(athlete.get("id") or "")
    uid = str(player.get("uid") or "")
    if direct and nested and direct != nested:
        raise ValueError("conflicting athlete IDs")
    identity = direct or nested
    if not identity or identity in ("0", "-1"):
        raise ValueError("missing athlete ID")
    if uid:
        match = re.search(r"(?:^|~)a:([^~]+)$", uid)
        if not match or match.group(1) != identity:
            raise ValueError("athlete UID does not match ID")
    return identity


def parse_scoreboard(payload, tour, observed_at):
    """Return rows and diagnostics. Unknown structures are visible as partial feeds."""
    moment(observed_at)
    if tour not in TOURS or not isinstance(payload.get("events"), list):
        raise ValueError("invalid tennis scoreboard")
    rows, errors = [], []
    for event in payload["events"]:
        groups = event.get("groupings")
        if groups is None and isinstance(event.get("competitions"), list):
            groups = [{"competitions": event["competitions"]}]
        if not isinstance(groups, list) or not groups:
            errors.append("missing tournament draws: " + str(event.get("id")))
            continue
        for group in groups:
            descriptor = group.get("grouping") or {}
            label = str(descriptor.get("displayName") or "").lower()
            circuit = draw_tour(descriptor)
            if circuit in ("ATP", "WTA", "doubles") and circuit != tour:
                continue
            if descriptor and circuit is None:
                errors.append("unknown draw: " + label)
                continue
            competitions = group.get("competitions")
            if not isinstance(competitions, list):
                errors.append("missing draw competitions: " + str(event.get("id")))
                continue
            for match in competitions:
                try:
                    match_draw = draw_tour(match.get("type") or {})
                    if match_draw in ("ATP", "WTA", "doubles") and match_draw != tour:
                        continue
                    if circuit is None and match_draw is None:
                        raise ValueError("unknown match singles circuit")
                    if match_draw and circuit and match_draw != circuit:
                        raise ValueError("conflicting match and group circuits")
                    players = match.get("competitors") or []
                    if any(p.get("roster") or p.get("team") for p in players):
                        continue
                    if len(players) != 2:
                        raise ValueError("participants pending or invalid")
                    ids = [athlete_id(p) for p in players]
                    if not all(ids) or ids[0] == ids[1]:
                        raise ValueError("missing distinct athlete IDs")
                    names = [(p.get("athlete") or {}).get("displayName") for p in players]
                    if not all(names):
                        raise ValueError("missing athlete names")
                    mid = str(match.get("id") or "")
                    start = match.get("date")
                    if not mid:
                        raise ValueError("missing match ID")
                    moment(start)
                    state = (match.get("status") or {}).get("type") or {}
                    if not state.get("name"):
                        raise ValueError("missing match status")
                    status = str(state["name"]).upper()
                    text = " ".join(str(state.get(k) or "") for k in ("name", "description", "detail", "shortDetail"))
                    text += " " + " ".join(str(n.get("text") or "") for n in match.get("notes") or [])
                    abnormal = bool(re.search(r"retir|walk.?over|\bw/o\b|\bret\b|abandon|default|disqualif|cancel|suspend|postpon", text, re.I))
                    winners = [ids[i] for i, p in enumerate(players) if p.get("winner") is True]
                    completed = state.get("completed") is True
                    normal = completed and status in FINAL and not abnormal and len(winners) == 1
                    if completed and status in FINAL and not normal and not abnormal:
                        errors.append(mid + ": invalid final winner")
                    def sets(p):
                        return [s.get("value") for s in p.get("linescores") or []]
                    row = dict(id=f"{tour}:{mid}", sport="tennis", country=None,
                               league=tour, competition=tour, home=names[0], away=names[1],
                               home_player_id=ids[0], away_player_id=ids[1],
                               winner_player_id=winners[0] if len(winners)==1 else None,
                               start_utc=start, status=status if not abnormal else "STATUS_NON_STANDARD",
                               completed=completed, normal_completion=normal,
                               provider_status=status, provider_status_detail=text.strip(),
                               home_score=players[0].get("score"), away_score=players[1].get("score"),
                               home_sets=sets(players[0]), away_sets=sets(players[1]),
                               source="ESPN public scoreboard", source_event_id=mid,
                               tournament_id=str(event.get("id") or ""),
                               tournament_name=event.get("name"), draw=label or "singles",
                               round=(match.get("round") or {}).get("displayName"),
                               observed_at_utc=observed_at)
                    if normal:
                        # First verified final observation is a conservative bound on settlement.
                        # Never reconstruct a historical finish from the scheduled start.
                        if moment(start) >= moment(observed_at):
                            raise ValueError("final observed before start")
                        row.update(available_at_utc=observed_at, settled_at_utc=observed_at,
                                   settlement_precision="first_final_observation_upper_bound")
                    rows.append(row)
                except (ValueError, TypeError, KeyError, AttributeError) as exc:
                    errors.append(str(match.get("id")) + ": " + str(exc))
    return rows, errors


def merge_observation(old, new):
    """Retain first known identical final; conflicting finals must be reviewed."""
    if old is None:
        return new
    if old.get("status") == "STATUS_CONFLICT":
        raise ValueError("tennis identity or result requires reconciliation")
    for field in ("home_player_id", "away_player_id"):
        if old.get(field) and new.get(field) and old[field] != new[field]:
            # ESPN can reverse the order of competitors; align to archived orientation.
            if (old.get("home_player_id"), old.get("away_player_id")) == (new.get("away_player_id"), new.get("home_player_id")):
                new = dict(new)
                for suffix in ("", "_player_id", "_score", "_sets"):
                    a,b = "home"+suffix,"away"+suffix
                    new[a],new[b] = new.get(b),new.get(a)
                break
            raise ValueError("conflicting tennis participant identity")
    if old.get("completed") and not new.get("completed"):
        return old
    if old.get("normal_completion") and new.get("completed"):
        if not new.get("normal_completion") or old.get("winner_player_id") != new.get("winner_player_id"):
            raise ValueError("conflicting tennis final")
        if old.get("available_at_utc") and new.get("available_at_utc"):
            if moment(old["available_at_utc"]) <= moment(new["available_at_utc"]):
                return old
    return new
