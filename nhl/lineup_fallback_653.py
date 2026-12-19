"""Experimental personnel fallback; never claims actual even-strength units."""
import re
from zoneinfo import ZoneInfo
from nhl.pulso_pregame_v7 import parse_utc

EXCLUDED = {"OUT", "IR", "IR-LT", "IR-NR", "DOUBTFUL"}
IDENTITIES = {"exact", "unique_initial_and_surname"}
DEPTH_URL = "https://www.rotowire.com/hockey/nhl-depth-charts/"


def valid_source(source, start, url=None):
    try:
        return (bool(source.get("url")) and (url is None or source["url"] == url)
                and bool(re.fullmatch(r"[a-f0-9]{64}", source.get("sha256") or ""))
                and parse_utc(source.get("captured_at_utc") or source["retrieved_at"]) < start)
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def current_source(source, start, report_date, url=None):
    return valid_source(source, start, url) and (
        parse_utc(source.get("captured_at_utc") or source.get("retrieved_at"))
        .astimezone(ZoneInfo("America/New_York")).date().isoformat() == report_date)


def index(document, kind):
    if not document or document.get("kind") != kind:
        return {}
    rows = document.get("games", [])
    result = {str(g["game_id"]): g for g in rows}
    if len(result) != len(rows):
        raise ValueError("Duplicate fallback fixture")
    return result


def apply(result, rosters_capture, rotowire, depth, previous, alternate=None):
    """Select available personnel from dated sources, with transparent provenance.

    The numbered slots are only buckets for the existing player-rate engine.
    No chemistry, confirmation or inferred absence from another lineup.
    """
    depths = index(depth, "nhl_rotowire_depth_chart_capture_v1")
    if depth and (depth.get("official") is not False or depth.get("probabilities_modified") is not False):
        depths = {}
    refs = index(previous, "nhl_prior_lineup_reference_v1")
    if previous and previous.get("applied_to_probability") is not False:
        refs = {}
    rw = index(rotowire, "nhl_rotowire_reconciled_pregame_v475")
    rosters = {r["team"]: r for r in rosters_capture.get("rosters", [])}
    from nhl.alternate_lineup_sources_654 import CBS, DFO, TEAMS
    alt = (alternate or {})
    alt_obs = alt.get("observations", {}) if (alt.get("kind")=="nhl_alternate_lineup_sources_654"
              and alt.get("official") is False and alt.get("probabilities_modified") is False
              and alt.get("schedule_date")==result["schedule_date"]) else {}
    for game in result["games"]:
        gid = str(game["game_id"])
        start = parse_utc(game["start_utc"])
        d = depths.get(gid, {})
        if (d.get("home"), d.get("away"), d.get("start_utc")) != (game["home"], game["away"], game["start_utc"]):
            d = {}
        ds = d.get("source", {})
        depth_ok = current_source(ds, start, result["schedule_date"], DEPTH_URL) and ds.get("official") is False
        r = rw.get(gid, {})
        rs = r.get("source", {})
        rw_source = dict(rs, sha256=rs.get("page_sha256"))
        rw_ok = ((r.get("home"), r.get("away"), r.get("start_utc")) ==
                 (game["home"], game["away"], game["start_utc"]) and current_source(rw_source, start, result["schedule_date"]))
        for code, side in game["teams"].items():
            roster = rosters.get(code, {})
            try:
                if parse_utc(roster["as_of"]) >= start:
                    continue
            except (KeyError, TypeError, ValueError):
                continue
            eligible = {p["player_id"]: p for p in roster.get("players", [])
                        if type(p.get("player_id")) is int and p["player_id"] > 0}
            projected = side["projected"]
            excluded = {p["player_id"] for key in ("injuries", "scratches")
                        for p in projected.get(key, []) if p.get("identity_resolved")}
            depth_rows = d.get("teams", {}).get(code, {}).get("positions", {}) if depth_ok else {}
            cbs = alt_obs.get("CBS", {})
            cs = cbs.get("source", {})
            cbs_rows = cbs.get("data", {}).get(code, []) if current_source(cs,start,result["schedule_date"],CBS) else []
            dfo = alt_obs.get(code, {})
            df = dfo.get("source", {})
            df_rows = dfo.get("data", {}).get("players", []) if code in TEAMS and current_source(df,start,result["schedule_date"],DFO+TEAMS[code]+"/line-combinations") else []
            statuses = []
            if rw_ok:
                rw_team = r.get("teams", {}).get(code, {})
                statuses.extend(rw_team.get("players", []))
                statuses.extend((rw_team.get("injuries") or {}).get("players", []))
            for rows in depth_rows.values():
                statuses.extend(rows)
            # Complement even a complete primary lineup with explicit provider absences.
            for p in statuses:
                pid = p.get("player_id")
                if (pid not in eligible or p.get("identity_status") not in IDENTITIES
                        or p.get("reported_status") not in EXCLUDED):
                    continue
                excluded.add(pid)
                field = "injuries" if p["reported_status"].startswith("IR") else "scratches"
                if not any(q.get("player_id") == pid for q in projected.get(field, [])):
                    projected.setdefault(field, []).append(dict(player_id=pid, name=eligible[pid]["full_name"],
                        identity_resolved=True, position_group=eligible[pid].get("position_group"),
                        reported_status=p["reported_status"], source="RotoWire provider status"))
            # CBS can exclude explicit future-dated OUT/IR from the estimate,
            # but cannot overwrite a fixture-attested NHL.com projection.
            side["cbs_availability_observations"] = cbs_rows
            primary_ids = {p.get("player_id") for key in ("forwards","defense") for row in projected.get(key,[]) for p in row if p.get("identity_resolved")}
            for p in cbs_rows:
                pid=p.get("player_id")
                if (pid not in eligible or pid in primary_ids or p.get("reported_status") not in ("OUT","IR")
                        or (p.get("out_until_date") or "")<=result["schedule_date"]):
                    continue
                excluded.add(pid)
                if not any(q.get("player_id")==pid for field in ("injuries","scratches") for q in projected.get(field,[])):
                    projected.setdefault("injuries",[]).append(dict(player_id=pid,name=eligible[pid]["full_name"],
                        position_group=eligible[pid].get("position_group"),identity_resolved=True,
                        reported_status=p["reported_status"],source="CBS Sports"))
            goalie_candidates = {p["player_id"]:p for p in side.get("supplemental_goalie_candidates",[]) if p["player_id"] not in excluded}
            for rows,source_label in ((depth_rows.get("G",[]),"RotoWire depth chart"),(df_rows,"Daily Faceoff")):
                for p in rows:
                    pid=p.get("player_id")
                    if pid in eligible and pid not in excluded and eligible[pid].get("position_group")=="goalie" and p.get("identity_status") in IDENTITIES:
                        goalie_candidates.setdefault(pid,dict(player_id=pid,name=eligible[pid]["full_name"],personnel_source=source_label))
            side["supplemental_goalie_candidates"]=list(goalie_candidates.values())
            extra_sources = [src for src,rows in ((cs,cbs_rows),(df,df_rows),(ds,depth_rows),(rw_source,statuses if rw_ok else [])) if rows]
            side["fallback_sources"]=extra_sources
            if side.get("projected_skaters_identity_complete"):
                if extra_sources:
                    game["feature_as_of_utc"] = max([parse_utc(game["feature_as_of_utc"])] + [
                      parse_utc(src.get("captured_at_utc") or src["retrieved_at"]) for src in extra_sources]).isoformat()
                continue
            # Preserve the published personnel first. Select only independently
            # identified roster members; never use PP units as even-strength lines.
            prior = refs.get(gid, {}).get("teams", {}).get(code, {})
            ps = prior.get("source", {})
            prior_ok = (prior.get("team") == code and prior.get("reference_type") == "previous_completed_game_participation"
                        and str(prior.get("game_id")) != gid and str(prior.get("game_id", "")).isdigit()
                        and valid_source(ps, start, "https://api-web.nhle.com/v1/gamecenter/" + str(prior.get("game_id")) + "/boxscore"))
            candidates = {"forward": [], "defense": []}
            seen = set()
            def add(pid, role, source):
                if (pid in seen or pid in excluded or pid not in eligible or role not in candidates
                        or eligible[pid].get("position_group") != role):
                    return
                seen.add(pid)
                candidates[role].append(dict(player_id=pid, name=eligible[pid]["full_name"],
                    identity_resolved=True, identity_status="exact", position_group=role,
                    personnel_source=source))
            for field, role in (("forwards", "forward"), ("defense", "defense")):
                for line in projected.get(field, []):
                    for p in line:
                        if p.get("identity_resolved"):
                            add(p.get("player_id"), role, "NHL.com")
            for p in df_rows:
                if p.get("identity_status") in IDENTITIES:
                    add(p.get("player_id"),p.get("position_group"),"Daily Faceoff")
            # Round-robin positional depth ranks; no false claims about trios.
            for positions, role in ((("LW", "C", "RW"), "forward"), (("LD", "RD"), "defense")):
                rows = [(p.get("depth_rank"), pos, p) for pos in positions for p in depth_rows.get(pos, [])
                        if type(p.get("depth_rank")) is int and p["depth_rank"] > 0]
                for _, _, p in sorted(rows, key=lambda x: (x[0], x[1])):
                    if p.get("identity_status") in IDENTITIES:
                        add(p.get("player_id"), role, "RotoWire depth chart")
            if rw_ok:
                for p in r.get("teams", {}).get(code, {}).get("players", []):
                    if p.get("identity_status") in IDENTITIES:
                        add(p.get("player_id"),p.get("position_group"),"RotoWire fixture card")
            if prior_ok and (df_rows or depth_rows or (rw_ok and r.get("teams", {}).get(code, {}).get("status") == "observed")):
                for p in sorted(prior.get("players", []), key=lambda p: -p.get("observed_toi_seconds", 0)):
                    if p.get("observed_toi_seconds", 0) > 0:
                        add(p.get("player_id"), p.get("role"), "NHL previous completed game")
            used = {p["personnel_source"] for rows in candidates.values() for p in rows}
            if not used - {"NHL.com"}:
                continue
            sources = list(extra_sources)
            if side.get("lineup_source"):
                sources.append(side["lineup_source"])
            if depth_ok:
                sources.append(ds)
            if rw_ok:
                sources.append(rw_source)
            if prior_ok and "NHL previous completed game" in used:
                sources.append(ps)
            for field, role, width, count in (("forwards", "forward", 3, 4), ("defense", "defense", 2, 3)):
                projected[field] = [candidates[role][n*width:(n+1)*width] for n in range(count)]
                for n, bucket in enumerate(projected[field], 1):
                    for player in bucket:
                        player.update(line_number=n, line_is_computational_bucket=True)
            side["fallback_reserves"] = [p for role,limit in (("forward",12),("defense",6)) for p in candidates[role][limit:]]
            total = sum(len(bucket) for field in ("forwards","defense") for bucket in projected[field])
            side.update(status="partial", projected_skaters_identity_complete=False,
                        lineup_source={"provider": "multi-source personnel estimate", "certainty": "experimental_estimate",
                                       "official": False, "actual_even_strength_units": False, "sources": sources},
                        projected_skaters_identity_coverage={"expected": 18, "captured": total, "resolved": total,
                                                              "unresolved_names": []},
                        fallback_personnel=True, fallback_sources=sources)
            # Do not run previous-vs-projected absence detection on an estimated selection.
            side["availability_conflict"] = False
            stamps = [parse_utc(game["feature_as_of_utc"])]
            stamps.extend(parse_utc(src.get("captured_at_utc") or src["retrieved_at"]) for src in sources)
            game["feature_as_of_utc"] = max(stamps).isoformat()
    if result["games"]:
        result["as_of_utc"] = max(parse_utc(g["feature_as_of_utc"]) for g in result["games"]).isoformat()
    return result
