"""Fixture/team-scoped availability reconciliation; never infer confirmation."""
def availability_ledger(groups, rw_side, candidates, modeled_lines, goalie_candidates, absent, source=None, season_stats=None, team=None):
    rows = {}
    def add(person, provider, status, resolved):
        pid = person.get("player_id")
        name = person.get("resolved_name") or person.get("name")
        key = ("id", pid) if resolved and type(pid) is int and pid > 0 else ("unresolved", provider, name)
        row = rows.setdefault(key, {"player_id": pid if key[0]=="id" else None, "name": name, "observations":[]})
        obs = {"provider":provider,"status":status}
        if obs not in row["observations"]:
            row["observations"].append(obs)
    for field in ("forwards","defense"):
        for line in groups.get(field) or []:
            for p in line:
                add(p,"lineup_projection","projected",p.get("identity_resolved"))
    for field in ("injuries","scratches"):
        for p in groups.get(field) or []:
            add(p,"lineup_projection",field,p.get("identity_resolved"))
    injuries = rw_side.get("injuries") or {}
    if rw_side.get("capture_status")=="captured" and injuries.get("status")=="observed":
        for p in injuries.get("players") or []:
            if isinstance(p,dict):
                add(p,"RotoWire",str(p.get("reported_status") or "unknown").upper(),p.get("identity_status") in ("exact","unique_initial_and_surname"))
    for p in candidates:
        add(p,"goalie_candidate_history",p.get("candidate_status") or "candidate",True)
    modeled = {p["player_id"] for line in modeled_lines for p in line["players"]}
    goalies = {p["player_id"]:p for p in goalie_candidates}
    priced_absence = {p["player_id"] for p in absent}
    for row in rows.values():
        pid = row["player_id"]
        statuses = {x["status"] for x in row["observations"]}
        unavailable = bool(statuses & {"injuries","scratches","OUT","IR","IR-LT","IR-NR"})
        goalie = goalies.get(pid) or {}
        stats = (season_stats or {}).get(str(pid)) or {}
        club = stats.get("teamAbbrevs")
        history_status = ("unresolved_identity" if pid is None else
                          "multi_team_requires_strength_toi_split" if club and "," in club else
                          "wrong_club_season_history" if club and team and club!=team else
                          "same_club_season_history" if club else
                          "no_skater_season_history")
        row.update(skater_history_status=history_status, season_stat_clubs=club, modeled_skater=pid in modeled, modeled_goalie=pid in goalies,
                   absence_impact_data_available=pid in priced_absence,
                   provider_confirmed_starter=bool(goalie.get("provider_confirmed_starter")),
                   independently_confirmed_starter=bool(goalie.get("independently_confirmed_starter")),
                   decision=("identity_unresolved" if pid is None else
                             "availability_conflict" if unavailable and ("projected" in statuses or pid in modeled or pid in goalies) else
                             "reported_unavailable" if unavailable else
                             "modeled" if pid in modeled or pid in goalies else "observed_not_modeled"))
    return {"status":"availability_evidence_ledger","source":source,
            "coverage":{"projected_lines":bool(groups.get("forwards") and groups.get("defense")),
                        "injuries_observed":groups.get("injuries") is not None,
                        "scratches_observed":groups.get("scratches") is not None,
                        "rotowire_injuries_observed":rw_side.get("capture_status")=="captured" and injuries.get("status")=="observed"},
            "players":list(rows.values()),"probabilities_modified_by_ledger":False}
