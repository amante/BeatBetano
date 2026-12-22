"""Descriptive current-roster workload from dated completed player boxscores."""
from datetime import timedelta
from rotation_candidate_667 import eligible_rows, stamp


def build(snapshot, history, player_history, roster):
    if roster.get("snapshot_sha256") != snapshot["content_sha256"]:
        raise ValueError("Workload roster mismatch")
    issue = stamp(snapshot["created_at_utc"])
    if not issue:
        raise ValueError("Workload issue timestamp required")
    # Reuse the rotation audit's verified player-game selector. Include every
    # historical team, so a recent trade does not erase a verified appearance.
    rows = player_history.get("players", [])
    histories = {}
    for team in {r.get("team") for r in rows if r.get("team")}:
        players, _ = eligible_rows(rows, history, team, issue)
        for pid, sample in players.items():
            histories.setdefault(pid, []).extend(sample)
    result = {}
    for fixture in snapshot["predictions"]:
        gid, tip = str(fixture["game_id"]), stamp(fixture["tipoff_utc"])
        teams = {}
        for team in (fixture["home_team"],fixture["away_team"]):
            evidence=roster.get("games",{}).get(gid,{}).get("teams",{}).get(team,{})
            observed=stamp(evidence.get("observed_at_utc"))
            if not tip or issue>=tip or not observed or observed>issue or not evidence.get("source_url") or evidence.get("roster_complete") is not True:
                teams[team]={"status":"roster_unavailable","players":[]}
                continue
            players=[]
            for member in evidence.get("players",[]):
                pid=str(member.get("player_id") or "")
                if not pid:continue
                # Avoid counting one game twice even if a bad cross-team duplicate occurs.
                unique={}
                conflicts=set()
                for row in histories.get(pid,[]):
                    key=str(row["game_id"])
                    if key in unique and unique[key]!=row:conflicts.add(key)
                    else:unique[key]=row
                obs=[row for key,row in unique.items() if key not in conflicts]
                out={"player_id":pid,"player":member.get("player")}
                for hours in (48,96):
                    recent=[r for r in obs if tip-timedelta(hours=hours)<=stamp(r["tipoff_utc"])<issue]
                    out[f"observed_games_last_{hours}h"]=len(recent)
                    out[f"observed_minutes_last_{hours}h"]=round(sum(r["minutes_played"] for r in recent),2) if recent else None
                players.append(out)
            teams[team]={"status":"observed_sample_only","players":players,"source_url":evidence.get("source_url"),
                         "observed_at_utc":evidence.get("observed_at_utc")}
        result[gid]={"teams":teams,"probabilities_adjusted":False,"coverage_note":
            "Prior observed appearance minutes only, anchored to target tipoff; null is no evidence, not zero fatigue. No estimated load penalty."}
    return result
