"""Separate event-time historical diagnostic; never a prospective backtest."""
from collections import defaultdict
from datetime import timedelta
from tennis.player_elo import _ratings, _moment
from tennis.challenger import _train_rows, forecast, paired_metrics

CANDIDATES=("surface_only","ctl_only","combined")
EMBARGO=timedelta(days=2)

def week_start(t):
    return (t-timedelta(days=t.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)

def evaluate_retrospective(history, snapshot_at):
    """Weekly frozen model, 2024 warmup; compare 2025 and 2026 separately.

    Historical observed/settled timestamps are not rewritten. Source results
    and tournament metadata are known as of the audit, NOT as of past cutoffs.
    A prior event's start must precede the weekly cutoff by >=48h (proxy, not
    proof of completion). The current week's outcomes are never training data.
    Fixed hyperparameters only; no tuning or automatic promotion.
    """
    results={}
    for tour in ("ATP","WTA"):
        rows=_ratings(history,tour,snapshot_at)[0]
        stamped=[(_moment(r["start_utc"]),r) for r in rows]
        by_week=defaultdict(list)
        for t,r in stamped:
            if t.year in (2025,2026):
                by_week[week_start(t)].append((t,r))
        paired=defaultdict(list)
        common=defaultdict(list)
        eligible=defaultdict(int)
        for cutoff, games in sorted(by_week.items()):
            training=[r for t,r in stamped if t < cutoff-EMBARGO]
            state=_train_rows(training,cutoff,snapshot_at)
            for t,r in games:
                # Matches exactly at cutoff are excluded by the forecast gate.
                pred=forecast(r,state,cutoff,metadata_as_of=snapshot_at)["probabilities"]
                if pred["base"] is None:
                    continue
                y=int(str(r["home_player_id"])==str(r["winner_player_id"]))
                eligible[t.year]+=1
                for k in CANDIDATES:
                    if pred[k] is not None:
                        paired[(t.year,k)].append((pred["base"],pred[k],y))
                if all(pred[k] is not None for k in CANDIDATES):
                    for k in CANDIDATES:
                        common[(t.year,k)].append((pred["base"],pred[k],y))
        results[tour]={str(year):{"eligible_base":eligible[year],
            "paired":{k:paired_metrics(paired[(year,k)]) for k in CANDIDATES},
            "four_way_common":{k:paired_metrics(common[(year,k)]) for k in CANDIDATES}}
            for year in (2025,2026)}
    return {"evaluation_type":"retrospective_event_time_diagnostic",
        "point_in_time_verified":False,"prospective":False,"automatic_promotion":False,
        "snapshot_at_utc":snapshot_at.isoformat(),"odds_used":False,
        "warmup_year":2024,"evaluation_years":[2025,2026],
        "cutoff":"weekly Monday 00:00 UTC; prior starts strictly before cutoff minus 48h",
        "settlement_assumption":"48h start-time embargo proxy; actual historical observation unknown",
        "metadata_assumption":"edition facts acquired retrospectively; no historical availability claim",
        "results":results}
