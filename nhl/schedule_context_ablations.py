"""NHL schedule-only context ablations on sealed historical ML holdout.

Only fixture identities/date and previously completed game dates are read.
Context coefficients are selected solely on pre-holdout tuning data.
No odds, postgame player statistics, retrospective injuries or goalie starts.
"""
import argparse,json,math,sys
from collections import defaultdict
from datetime import date
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from historical_target_walkforward import read_labels,timeline,season,TUNE_START,TUNE_END,TEST_START
from all_module_historical_audit import DIV,RIVALS

def context(rows):
    days=defaultdict(list)
    for r in rows:days[r["date"]].append(r)
    last={};last_venue={};road_streak={};team_season={};out={}
    for day in sorted(days):
        today=date.fromisoformat(day)
        for g in days[day]:
            h,a=g["home"],g["away"]
            current_season=season(g)
            hr=(today-last[h]).days-1 if h in last else None
            ar=(today-last[a]).days-1 if a in last else None
            # Cap rest to prevent extraordinary offseason gaps dominating.
            differential=max(-4,min(4,hr-ar)) if hr is not None and ar is not None else 0
            # A same-date game never enters these features until every game that
            # day has been scored. Road-trip features use only earlier fixtures
            # from the same season; old-season travel cannot leak forward.
            home_prev_road=road_streak.get(h,0) if team_season.get(h)==current_season and last_venue.get(h)=="away" else 0
            away_prev_road=road_streak.get(a,0) if team_season.get(a)==current_season and last_venue.get(a)=="away" else 0
            home_return=bool(home_prev_road>=2)
            away_leg=away_prev_road+1 if away_prev_road else 1
            home_b2b=hr==0
            away_b2b=ar==0
            out[g["game_id"]]={"home_ice_residual":1,"rest":differential,
                "division":int(DIV.get(h) is not None and DIV[h]==DIV.get(a)),
                "rivalry":int(frozenset((h,a)) in RIVALS),
                "b2b_burden":int(away_b2b)-int(home_b2b),
                "away_trip_legs_after_first":min(3,max(0,away_leg-1)),
                "home_return_after_road_trip":int(home_return),
                "home_b2b":home_b2b,"away_b2b":away_b2b,
                "away_road_trip_game_number":away_leg,
                "home_previous_road_games":home_prev_road,
                "rest_known":hr is not None and ar is not None}
        for g in days[day]:
            h,a=g["home"],g["away"]
            current_season=season(g)
            last[h]=today;last[a]=today
            last_venue[h]="home";road_streak[h]=0;team_season[h]=current_season
            prior_away_streak=road_streak.get(a,0) if team_season.get(a)==current_season and last_venue.get(a)=="away" else 0
            road_streak[a]=prior_away_streak+1
            last_venue[a]="away";team_season[a]=current_season
    return out

def adjust(p,ctx,coefficients):
    x=math.log(max(1e-8,p)/max(1e-8,1-p))
    x+=coefficients[0]*ctx["rest"]
    x+=coefficients[1]*ctx["division"]
    x+=coefficients[2]*ctx["rivalry"]
    if len(coefficients)>3:x+=coefficients[3]*ctx.get("b2b_burden",0)
    if len(coefficients)>4:x+=coefficients[4]*ctx.get("away_trip_legs_after_first",0)
    if len(coefficients)>5:x+=coefficients[5]*ctx.get("home_return_after_road_trip",0)
    if len(coefficients)>6:x+=coefficients[6]*ctx.get("home_ice_residual",0)
    return 1/(1+math.exp(-max(-30,min(30,x))))

def scoring(predictions,contexts,coefficients):
    n=len(predictions)
    if not n:raise ValueError("Empty partition")
    b=ll=0.
    for r in predictions:
        p=adjust(r["probs"]["ml"][0],contexts[r["game_id"]],coefficients)
        y=int(r["y"]["ml"]=="home")
        b+=(p-y)**2
        ll-=y*math.log(max(1e-12,p))+(1-y)*math.log(max(1e-12,1-p))
    return {"n":n,"brier":round(b/n,6),"log_loss":round(ll/n,6)}

def compute(rows):
    base=timeline(rows,80,.5)
    contexts=context(rows)
    tune=[r for r in base if TUNE_START<=r["date"]<=TUNE_END]
    test=[r for r in base if r["date"]>=TEST_START]
    if len(tune)<200 or len(test)<100:raise ValueError("Insufficient chronological windows")
    grid=(-.06,-.03,0.,.03,.06)
    feature_names=("rest","division","rivalry","b2b_burden",
                   "away_trip_legs_after_first","home_return_after_road_trip",
                   "home_ice_residual")
    zero=(0.,)*len(feature_names)
    selected=[];single_results={}
    for index,name in enumerate(feature_names):
        choices=[]
        for value in grid:
            coefficients=[0.]*len(feature_names);coefficients[index]=value
            score=scoring(tune,contexts,tuple(coefficients))
            choices.append((score["log_loss"],value,tuple(coefficients)))
        _,value,coefficients=min(choices,key=lambda item:(item[0],item[1]))
        selected.append(value)
        single_results[name]={"coefficient":value,
            "tune":scoring(tune,contexts,coefficients),
            "holdout":scoring(test,contexts,coefficients)}
    combined=tuple(selected)
    base_result={"tune":scoring(tune,contexts,zero),
                 "holdout":scoring(test,contexts,zero),"coefficients":list(zero)}
    combined_result={"tune":scoring(tune,contexts,combined),
                     "holdout":scoring(test,contexts,combined),"coefficients":list(combined)}
    return {"data":"NHL official audited 2811 postgame labels",
      "train_feature_policy":"fixture metadata and team prior fixture dates only; same-date games are scored before schedule state updates",
      "test_from":TEST_START,"test_n":len(test),
      "tune_range":[TUNE_START,TUNE_END],
      "baseline_params":{"shrink":80,"team_weight":.5,"source":"NHL first benchmark tuned on preholdout data"},
      "baseline":base_result,
      "single_feature_ablations":single_results,
      "combined_context":{"tune":combined_result["tune"],"holdout":combined_result["holdout"],
                          "coefficients_by_feature":dict(zip(feature_names,combined))},
      "coefficient_selection":"Each feature coefficient selected independently on the tune window by ML log loss; fixed grid -0.06 to +0.06.",
      "features":{"rest":"home minus away rest days, clipped to +/-4",
        "b2b_burden":"away back-to-back minus home back-to-back; positive means more away burden",
        "away_trip_legs_after_first":"away team's consecutive road games beyond its first, clipped to 3",
        "home_return_after_road_trip":"home team returned after at least two completed road games",
        "home_ice_residual":"constant home-ice log-odds term tested after the role-specific baseline"},
      "odds_used":False,"official_model_rated":False,
      "promotion_authorized":False,
      "warning":"Exploratory chronological schedule-context ablation only; city distance, time-zone direction, flight duration, referee effects and player workload are not observed. It is not the official 14-module NHL challenger."}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--labels",required=True);p.add_argument("--output",required=True)
    a=p.parse_args()
    result=compute(read_labels(a.labels))
    dest=Path(a.output);dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))
if __name__=="__main__":main()
