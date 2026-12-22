"""Refresh only experimental rivalry outcomes from official completed prior dates."""
from datetime import date, timedelta
from nhl.division_rivalry import TEAM_DIVISION

BASE_URL = "https://api-web.nhle.com/v1/schedule/"

def _label(game, day):
    if type(game.get("gameType")) is not int:
        raise ValueError("missing_game_type")
    if game["gameType"] != 2:
        return None
    if game.get("gameState") not in ("FINAL","OFF"):
        raise ValueError("regular_season_game_not_final")
    gid = game["id"]
    home, away = game["homeTeam"], game["awayTeam"]
    h, a = home["score"], away["score"]
    period = (game.get("gameOutcome") or {}).get("lastPeriodType")
    if (type(gid) is not int or len(str(gid))!=10 or str(gid)[4:6]!="02" or any(type(x) is not int or x < 0 for x in (h,a))
        or home["abbrev"] not in TEAM_DIVISION or away["abbrev"] not in TEAM_DIVISION
        or home["abbrev"]==away["abbrev"] or period not in ("REG","OT","SO") or h==a):
        raise ValueError("invalid_final_game")
    winner="home" if h>a else "away"
    if period != "REG":
        if abs(h-a)!=1:
            raise ValueError("invalid_extra_time_score")
        h=a=min(h,a)
    return {"game_id":str(gid),"date":day,"home":home["abbrev"],"away":away["abbrev"],
            "rt_home_goals":h,"rt_away_goals":a,"ml_winner":winner,
            "rt_result":"draw" if period!="REG" else winner,"shootout":period=="SO","data_class":"POSTGAME_LABELS_NOT_PREGAME_FEATURES"}

def refresh(labels, metadata, cutoff, fetch):
    cutoff_day = date.fromisoformat(cutoff)
    result = list(labels)
    source = dict(metadata or {})
    prior = [date.fromisoformat(r["date"]) for r in labels if r.get("date") and r["date"] < cutoff]
    if not prior:
        return result, dict(source,refresh_status="no_prior_baseline",refresh_sources=[],missing_dates=[])
    latest=max(prior)
    cursor=latest+timedelta(days=1)
    # Bound network work. A larger gap is not silently treated as complete.
    if (cutoff_day-cursor).days>120:
        return result, dict(source,refresh_status="gap_exceeds_120_days",refresh_sources=[],missing_dates=[])
    remaining={ (cursor+timedelta(days=i)).isoformat() for i in range(max(0,(cutoff_day-cursor).days)) }
    seen={str(r.get("game_id")) for r in labels}
    sources=[]; failures=[]; added=0
    while remaining:
        request_day=min(remaining)
        try:
            payload, meta=fetch(BASE_URL+request_day)
            sources.append(meta)
            week=payload["gameWeek"]
            if not isinstance(week,list): raise ValueError("invalid_game_week")
            days={d["date"]:d["games"] for d in week}
            if len(days)!=len(week) or request_day not in days: raise ValueError("missing_or_duplicate_schedule_day")
        except (OSError,ValueError,KeyError,TypeError) as exc:
            failures.append({"date":request_day,"reason":str(exc)[:180]})
            remaining.remove(request_day)
            if len(failures)>=3:
                failures.extend({"date":d,"reason":"refresh_stopped_after_three_source_failures"} for d in sorted(remaining))
                break
            continue
        for day in sorted(remaining.intersection(days)):
            remaining.remove(day)
            try:
                if not isinstance(days[day],list): raise ValueError("invalid_daily_games")
                new=[r for g in days[day] if (r:=_label(g,day)) is not None]
                ids=[r["game_id"] for r in new]
                if len(set(ids))!=len(ids) or seen.intersection(ids):
                    raise ValueError("duplicate_game_identity")
                seen.update(ids);result.extend(new);added+=len(new)
            except (OSError,ValueError,KeyError,TypeError) as exc:
                failures.append({"date":day,"reason":str(exc)[:180]})
    return result, dict(source,refresh_status="partial" if failures else "complete",
                        refreshed_through_exclusive=cutoff,baseline_latest_label_date=latest.isoformat(),
                        latest_label_date=max([r["date"] for r in result if r.get("date") and r["date"]<cutoff]),
                        added_games=added,refresh_sources=sources,missing_dates=failures)
