"""Experimental CTL technical matchup and TAS. No production integration."""
from collections import Counter, defaultdict
from datetime import timedelta
import math
from tennis.challenger import probability, paired_metrics
from tennis.player_elo import _ratings, _moment, _tour, INITIAL_RATING, K_FACTOR, MIN_PLAYER_MATCHES
from tennis.surface_catalog import resolve, normalize
from tennis.technical_evidence import visible_evidence, ratios
from tennis.redesign import tournament_level, SPECIAL, MAJORS

VERSION="tennis-technical-ctl-tas-v1"
WINDOW=180
HALF_LIFE=60
MIN_MATCHES=5
MIN_POINTS=200
POINT_PRIOR=200
TAS_MIN=2
TAS_PRIOR=4
TAS_SCALE=160
CTL_SCALE=400
EMBARGO=timedelta(days=2)


def game_share(row):
    a,b=row.get("home_sets"),row.get("away_sets")
    if not isinstance(a,list) or not isinstance(b,list) or len(a)!=len(b) or len(a) not in (2,3,4,5):
        return None
    if any(type(x) not in (int,float) or not math.isfinite(x) or x!=int(x) for x in a+b):
        return None
    if any((max(x,y),min(x,y)) not in {(6,0),(6,1),(6,2),(6,3),(6,4),(7,5),(7,6)} for x,y in zip(a,b)):
        return None
    wa=sum(x>y for x,y in zip(a,b))
    wb=len(a)-wa
    need=3 if max(wa,wb)==3 else 2
    if need==3 and (_tour(row)!="ATP" or normalize(row.get("tournament_name")) not in MAJORS):
        return None
    if max(wa,wb)!=need or min(wa,wb)>=need:
        return None
    # The clinching set must be last; confirm score and archived winner agree.
    if (wa>wb)!=(a[-1]>b[-1]) or (wa>wb)!=(str(row.get("winner_player_id"))==str(row.get("home_player_id"))):
        return None
    if str(row.get("winner_player_id")) not in {str(row.get("home_player_id")),str(row.get("away_player_id"))}:
        return None
    return sum(a)/sum(a+b)


def edition(row):
    import re
    tid=str(row.get("tournament_id") or "")
    return tid if re.fullmatch(r"\d+-20\d{2}",tid) else None


def players(row):
    return str(row["home_player_id"]),str(row["away_player_id"])


class TASState:
    """Residual game share versus a fixed, shrunk Elo game-share proxy.

    The proxy is a hypothesis, not a fitted game distribution. Both players must
    have played at least two standard completed matches in this exact edition.
    """
    def __init__(self):
        self.ratings={}
        self.played=Counter()
        self.tas=defaultdict(list)

    def add(self,row,metadata_as_of):
        a,b=players(row)
        ra,rb=self.ratings.get(a,INITIAL_RATING),self.ratings.get(b,INITIAL_RATING)
        d=ra-rb
        p=probability(d)
        y=float(str(row["winner_player_id"])==a)
        share=game_share(row)
        meta=resolve(row,metadata_as_of)
        if share is not None and edition(row) and normalize(row.get("tournament_name")) not in SPECIAL and tournament_level(row,meta)!="special_format":
            # Shrink match-winner logit toward 50% for expected game share.
            residual=share-probability(.35*d)
            self.tas[(a,edition(row))].append(residual)
            self.tas[(b,edition(row))].append(-residual)
        self.ratings[a],self.ratings[b]=ra+K_FACTOR*(y-p),rb-K_FACTOR*(y-p)
        self.played[a]+=1
        self.played[b]+=1

    def predict(self,row):
        a,b=players(row)
        if min(self.played[a],self.played[b])<MIN_PLAYER_MATCHES:
            return None,None,(0,0)
        d=self.ratings[a]-self.ratings[b]
        va,vb=self.tas[(a,edition(row))],self.tas[(b,edition(row))]
        ns=(len(va),len(vb))
        if not edition(row) or min(ns)<TAS_MIN:
            return d,None,ns
        delta=TAS_SCALE*(sum(va)/(len(va)+TAS_PRIOR)-sum(vb)/(len(vb)+TAS_PRIOR))
        return d,max(-40,min(40,delta)),ns


def technical_state(rows,ledger,cutoff):
    """Per-tour, per-surface weighted rates, denominators and sample sizes."""
    items=defaultdict(list)
    for r in rows:
        t=_moment(r["start_utc"])
        age=(cutoff-t).total_seconds()/86400
        if not 0<age<=WINDOW:
            continue
        meta=resolve(r,cutoff)
        if not meta or normalize(r.get("tournament_name")) in SPECIAL or tournament_level(r,meta)=="special_format":
            continue
        e=visible_evidence(ledger,r,cutoff)
        if not e:
            continue
        a,b=players(r)
        w=2**(-age/HALF_LIFE)
        for p,q in ((a,b),(b,a)):
            for metric,pair in ratios(e[p],e[q]).items():
                if pair is not None:
                    items[(_tour(r),meta["surface"],p,metric)].append((pair[0],pair[1],w))
    def rate(samples):
        n=sum(d*w for _,d,w in samples)
        return {"matches":len(samples),"effective_points":n,
                "rate":sum(x*w for x,_,w in samples)/n if n else None}
    rates={k:rate(v) for k,v in items.items()}
    pools=defaultdict(list)
    for (tour,surface,p,metric),values in items.items():
        pools[(tour,surface,metric)].extend(values)
    return rates,{k:rate(v) for k,v in pools.items()}


def ctl_matchup(row,state,cutoff):
    """Signed service-vs-return matchup; aggregate diagnostics not additive votes.

    First/second, aces, DF and BP are reported for ablation only, because
    adding their rates to total serve/return double counts the same points.
    """
    rates,pools=state
    meta=resolve(row,cutoff)
    if not meta or tournament_level(row,meta)=="special_format":
        return None,{}
    a,b=players(row)
    tour,surface=_tour(row),meta["surface"]
    out={}
    for p in (a,b):
        out[p]={m:v for (t,s,i,m),v in rates.items() if (t,s,i)==(tour,surface,p)}
    def adjusted(p,m):
        v=out[p].get(m)
        pool=pools.get((tour,surface,m))
        if not v or not pool or v["matches"]<MIN_MATCHES or v["effective_points"]<MIN_POINTS:
            return None
        n=v["effective_points"]
        return (v["rate"]-pool["rate"])*n/(n+POINT_PRIOR)
    sa,ra,sb,rb=(adjusted(p,m) for p,m in ((a,"serve_won"),(a,"return_won"),(b,"serve_won"),(b,"return_won")))
    if None in (sa,ra,sb,rb):
        return None,out
    # Equal-weight serve/return; opponent defense appears once as relative
    # return ability, not as a second independent model of the same point.
    delta=CTL_SCALE*((sa-rb)-(sb-ra))/2
    return max(-60,min(60,delta)),out


def forecast(game,history,ledger,cutoff):
    if _moment(game["start_utc"])<=cutoff:
        return {"status":"not_pregame","probabilities":{}}
    tour=_tour(game)
    rows=_ratings(history,tour,cutoff)[0]
    state=TASState()
    for r in rows:
        state.add(r,cutoff)
    d,tas,n=state.predict(game)
    ctl,detail=ctl_matchup(game,technical_state(rows,ledger,cutoff),cutoff)
    if normalize(game.get("tournament_name")) in SPECIAL or tournament_level(game,resolve(game,cutoff))=="special_format":
        tas=ctl=None
    p={"base":probability(d) if d is not None else None,
       "tas_only":probability(d+tas) if None not in (d,tas) else None,
       "technical_only":probability(d+ctl) if None not in (d,ctl) else None,
       "joint":probability(d+tas+ctl) if None not in (d,tas,ctl) else None}
    return {"version":VERSION,"status":"research_only","official":False,"calibrated":False,
            "odds_used":False,"tas_matches":n,"tas_delta_elo":tas,"technical_delta_elo":ctl,
            "technical_metrics":detail,"probabilities":p}


def retrospective(history,snapshot):
    """Daily 48h embargo proxy, retrospective diagnostics only; no technical lookback."""
    report={}
    for tour in ("ATP","WTA"):
        rows=_ratings(history,tour,snapshot)[0]
        byday=defaultdict(list)
        for row in rows:
            t=_moment(row["start_utc"])
            if t.year in (2025,2026):
                byday[t.replace(hour=0,minute=0,second=0,microsecond=0)].append(row)
        state=TASState()
        cursor=0
        pairs=defaultdict(list)
        eligible=Counter()
        for day,games in sorted(byday.items()):
            while cursor<len(rows) and _moment(rows[cursor]["start_utc"])<day-EMBARGO:
                state.add(rows[cursor],snapshot)
                cursor+=1
            for row in games:
                if _moment(row["start_utc"])<=day or normalize(row.get("tournament_name")) in SPECIAL or tournament_level(row,resolve(row,snapshot))=="special_format":
                    continue
                d,delta,_=state.predict(row)
                if d is None:
                    continue
                eligible[day.year]+=1
                if delta is not None:
                    pairs[day.year].append((probability(d),probability(d+delta),
                        int(str(row["winner_player_id"])==str(row["home_player_id"]))))
        report[tour]={str(y):{"base_eligible":eligible[y],"tas_paired":paired_metrics(pairs[y])}
                      for y in (2025,2026)}
    return {"version":VERSION,"evaluation_type":"retrospective_daily_48h_proxy",
            "point_in_time_verified":False,"odds_used":False,"automatic_promotion":False,
            "technical_evaluation":"not_available_without_archived_point_in_time_evidence",
            "results":report}
