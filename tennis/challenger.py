"""Research-only tennis surface Elo and opponent-adjusted Current Tennis Level."""
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path

from tennis.player_elo import _ratings, _moment, _tour, INITIAL_RATING, K_FACTOR, MIN_PLAYER_MATCHES
from tennis.surface_catalog import resolve

VERSION = "tennis-surface-ctl-shadow-v2"
SURFACE_PRIOR = 12
MIN_SURFACE_MATCHES = 5
CTL_WINDOW = 180
CTL_HALF_LIFE = 60
CTL_PRIOR = 8
CTL_SCALE = 160
MIN_CTL_MATCHES = 5


def probability(delta):
    return 1 / (1 + 10 ** (-delta / 400))


def code_digest():
    root = Path(__file__).parent
    return hashlib.sha256(b"".join((root / f).read_bytes() for f in
        ("player_elo.py", "surface_catalog.py", "surface_editions.py", "challenger.py"))).hexdigest()


def train(history, tour, as_of):
    # Reuse exactly the BASE chronology, eligibility and conflict filtering.
    rows, overall, counts = _ratings(history, tour, as_of)
    return _train_rows(rows, as_of, as_of, overall, counts)


def _train_rows(rows, as_of, metadata_as_of, overall=None, counts=None):
    # Explicit metadata clock is used only in retrospective research. The
    # prospective wrapper above always supplies the real prediction time.
    replay, surface_rating = {}, {}
    played = Counter()
    surface_counts, recent_counts = Counter(), Counter()
    residuals, weights = defaultdict(float), defaultdict(float)
    coverage = Counter()
    unknown = Counter()
    settings, tiers = Counter(), Counter()
    for row in rows:
        a,b = str(row["home_player_id"]), str(row["away_player_id"])
        actual = float(str(row["winner_player_id"]) == a)
        r_a,r_b = replay.get(a,INITIAL_RATING), replay.get(b,INITIAL_RATING)
        residual = actual - probability(r_a-r_b)
        # Current level is the recency-weighted surprise relative to opponent
        # quality in the chronological Elo replay, not raw win percentage.
        age = (as_of - _moment(row["start_utc"])).total_seconds()/86400
        if 0 <= age <= CTL_WINDOW:
            w = 2 ** (-age/CTL_HALF_LIFE)
            for p, sign in ((a,1),(b,-1)):
                residuals[p] += w*sign*residual
                weights[p] += w
                recent_counts[p] += 1
        change = K_FACTOR*residual
        replay[a],replay[b] = r_a+change,r_b-change
        played[a]+=1
        played[b]+=1
        meta = resolve(row,metadata_as_of)
        if not meta:
            unknown[(str(row.get("tournament_id") or ""),str(row.get("tournament_name") or ""))] += 1
            continue
        s = meta["surface"]
        coverage[s] += 1
        settings[meta["court_setting"] or "unknown"] += 1
        tiers[meta["source_tier"]] += 1
        k1,k2=(a,s),(b,s)
        q1,q2=surface_rating.get(k1,INITIAL_RATING),surface_rating.get(k2,INITIAL_RATING)
        change=K_FACTOR*(actual-probability(q1-q2))
        surface_rating[k1],surface_rating[k2]=q1+change,q2-change
        surface_counts[k1]+=1
        surface_counts[k2]+=1
    return {"rows":rows,"overall":replay if overall is None else overall,"counts":played if counts is None else counts,"surface_rating":surface_rating,
            "surface_counts":surface_counts,"recent_counts":recent_counts,
            "residuals":residuals,"weights":weights,"coverage":coverage,"unknown":unknown,"court_settings":settings,"source_tiers":tiers}


def forecast(game, state, as_of, *, metadata_as_of=None):
    out={"model_version":VERSION,"calibrated":False,"official":False,"odds_used":False,
         "automatic_promotion":False,"probabilities":{"base":None,"surface_only":None,"ctl_only":None,"combined":None}}
    if _moment(game["start_utc"])<=as_of:
        return {**out,"status":"fixture_not_pregame"}
    a,b=str(game.get("home_player_id") or ""),str(game.get("away_player_id") or "")
    if not a or not b or a==b:
        return {**out,"status":"player_identity_unavailable"}
    if min(state["counts"][a],state["counts"][b])<MIN_PLAYER_MATCHES:
        return {**out,"status":"insufficient_prior_matches"}
    ra,rb=state["overall"][a],state["overall"][b]
    delta=ra-rb
    probs=out["probabilities"]
    probs["base"]=probability(delta)
    meta=resolve(game,metadata_as_of or as_of)
    out["surface_evidence"]=meta
    out["surface_status"]="unknown_surface" if not meta else "insufficient_surface_history"
    out["ctl_status"]="insufficient_recent_history"
    surface_delta=ctl_delta=None
    if meta:
        s=meta["surface"]
        n1,n2=state["surface_counts"][(a,s)],state["surface_counts"][(b,s)]
        out["surface_match_counts"]={"player_a":n1,"player_b":n2}
        if min(n1,n2)>=MIN_SURFACE_MATCHES:
            def adjustment(p, rating, n):
                return n/(n+SURFACE_PRIOR)*(state["surface_rating"][(p,s)]-rating)
            surface_delta=adjustment(a,ra,n1)-adjustment(b,rb,n2)
            probs["surface_only"]=probability(delta+surface_delta)
            out["surface_status"]="available"
    n1,n2=state["recent_counts"][a],state["recent_counts"][b]
    out["ctl_match_counts"]={"player_a":n1,"player_b":n2}
    if min(n1,n2)>=MIN_CTL_MATCHES:
        def level(p):
            return max(-.25,min(.25,state["residuals"][p]/(state["weights"][p]+CTL_PRIOR)))
        l1,l2=level(a),level(b)
        ctl_delta=CTL_SCALE*(l1-l2)
        probs["ctl_only"]=probability(delta+ctl_delta)
        out.update(ctl_status="available",ctl_residual={"player_a":l1,"player_b":l2})
    if surface_delta is not None and ctl_delta is not None:
        probs["combined"]=probability(delta+surface_delta+ctl_delta)
        out["status"]="combined_available"
    else:
        out["status"]="partial_or_unavailable"
    out["surface_delta_elo"]=surface_delta
    out["ctl_delta_elo"]=ctl_delta
    return out


def attach(source, games, history, as_of_utc):
    """Attach a shadow to the existing source event, not a replacement probability."""
    as_of=_moment(as_of_utc)
    states={tour:train(history,tour,as_of) for tour in ("ATP","WTA")}
    fixtures={str(g["id"]):g for g in games}
    by_tour={}
    for tour,state in states.items():
        by_tour[tour]={"training_matches":len(state["rows"]),"surface_counts":dict(state["coverage"]),
                       "unmapped_matches":sum(state["unknown"].values()),
                       "court_settings":dict(state["court_settings"]),"source_tiers":dict(state["source_tiers"]),
                       "unmapped_editions":[{"tournament_id":tid,"name":name,"matches":n}
                           for (tid,name),n in state["unknown"].most_common()]}
    source["tennis_shadow"]={"model_version":VERSION,"code_sha256":code_digest(),
                             "training_data_sha256":source["model_provenance"]["training_data_sha256"],
                             "as_of_utc":as_of_utc,"coverage":by_tour,
                             "official":False,"automatic_promotion":False,"odds_used":False}
    for event in source["events"]:
        game=fixtures[event["event_id"]]
        state=states.get(_tour(game))
        shadow=forecast(game,state,as_of) if state else {"status":"unsupported_tour"}
        shadow["code_sha256"]=source["tennis_shadow"]["code_sha256"]
        shadow["training_data_sha256"]=source["tennis_shadow"]["training_data_sha256"]
        # Never publish a shadow unsupported by the existing BASE gate.
        if "elo_p_home" in event and shadow.get("probabilities",{}).get("base") is not None:
            if abs(event["elo_p_home"]-shadow["probabilities"]["base"])>1e-6:
                raise ValueError("BASE divergence in tennis shadow")
        elif "elo_p_home" not in event:
            shadow={"status":"base_unavailable","model_version":VERSION}
        event["surface_ctl_shadow"]=shadow
    return source


def paired_metrics(items):
    def score(index):
        ps=[(r[index],r[2]) for r in items]
        bins=defaultdict(list)
        for p,y in ps:bins[min(9,int(p*10))].append((p,y))
        return {"brier":sum((p-y)**2 for p,y in ps)/len(ps),
                "log_loss":-sum(math.log(max(1e-15,p if y else 1-p)) for p,y in ps)/len(ps),
                "accuracy":sum((p>=.5)==bool(y) for p,y in ps)/len(ps),
                "reliability":[{"bin":i,"n":len(v),"mean_probability":sum(p for p,y in v)/len(v),
                                "observed_frequency":sum(y for p,y in v)/len(v)} for i,v in sorted(bins.items())]}
    return {"n":len(items),"base":score(0) if items else None,"candidate":score(1) if items else None}


def evaluate(history, as_of=None):
    """Strict observed-time retrospective replay at UTC day cutoff.

    A backfill imported today cannot create yesterday's point-in-time forecasts.
    Evaluate only days after some evidence was really observed; pair each
    candidate to BASE on the same events and expose the common cohort.
    """
    from datetime import datetime, timezone
    latest=as_of or datetime.now(timezone.utc)
    rows=[]
    for tour in ("ATP","WTA"):
        rows.extend(_ratings(history,tour,latest)[0])
    first_available=min((_moment(r["available_at_utc"]) for r in rows),default=latest)
    by_day=defaultdict(list)
    for row in rows:
        day=_moment(row["start_utc"]).replace(hour=0,minute=0,second=0,microsecond=0)
        if first_available<day:
            by_day[day].append(row)
    pairs=defaultdict(list)
    common=defaultdict(list)
    for day,games in sorted(by_day.items()):
        # Exclude records not yet observed, including later conflict markers.
        visible=[]
        for record in history:
            try:
                if _moment(record["observed_at_utc"])<day:
                    visible.append(record)
            except (KeyError,TypeError,ValueError):
                continue
        states={tour:train(visible,tour,day) for tour in {_tour(r) for r in games}}
        for row in games:
            prediction=forecast(row,states[_tour(row)],day)["probabilities"]
            base=prediction["base"]
            if base is None:
                continue
            y=int(str(row["winner_player_id"])==str(row["home_player_id"]))
            for name in ("surface_only","ctl_only","combined"):
                p=prediction[name]
                if p is not None:
                    pairs[(_tour(row),name)].append((base,p,y))
            if all(prediction[k] is not None for k in ("surface_only","ctl_only","combined")):
                for name in ("surface_only","ctl_only","combined"):
                    common[(_tour(row),name)].append((base,prediction[name],y))
    def group(values):
        return {tour:{name:paired_metrics(values[(tour,name)]) for name in ("surface_only","ctl_only","combined")}
                for tour in ("ATP","WTA")}
    return {"model_version":VERSION,"policy":"strict archived availability before UTC matchday; no reconstructed timestamps",
            "valid_history_rows":len(rows),"first_available_utc":first_available.isoformat(),
            "eligible_event_days":len(by_day),"pairs":group(pairs),"four_way_common":group(common),
            "automatic_promotion":False,"odds_used":False,"verdict":"experiment_only"}


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--history",required=True,type=Path)
    parser.add_argument("--output",required=True,type=Path)
    args=parser.parse_args()
    history=json.loads(args.history.read_text())
    from datetime import datetime, timezone
    now=datetime.now(timezone.utc)
    states={tour:train(history,tour,now) for tour in ("ATP","WTA")}
    result=evaluate(history,now)
    from tennis.retrospective import evaluate_retrospective
    result["retrospective_research"]=evaluate_retrospective(history,now)
    result["coverage"]={tour:{"training_matches":len(s["rows"]),"surface_counts":dict(s["coverage"]),
                              "unmapped_matches":sum(s["unknown"].values()),
                              "court_settings":dict(s["court_settings"]),"source_tiers":dict(s["source_tiers"]),
                              "coverage_fraction":sum(s["coverage"].values())/len(s["rows"]) if s["rows"] else None,
                              "unmapped_editions":[{"tournament_id":tid,"name":name,"matches":n}
                                  for (tid,name),n in s["unknown"].most_common()]} for tour,s in states.items()}
    result["coverage_target"] = {"minimum_per_tour":0.95,
        "met":all((x["coverage_fraction"] or 0)>=.95 for x in result["coverage"].values()),
        "note":"coverage is a data-quality screen, not a model promotion criterion"}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    print(json.dumps({"coverage":{tour:{k:v for k,v in value.items() if k!="unmapped_editions"}
                                 for tour,value in result["coverage"].items()},
                      "coverage_target":result["coverage_target"],
                      "strict_eligible_event_days":result["eligible_event_days"],
                      "retrospective_cohort":{tour:{year:v["eligible_base"] for year,v in seasons.items()}
                          for tour,seasons in result["retrospective_research"]["results"].items()},
                      "verdict":"experiment_only"}))


if __name__=="__main__":
    main()

