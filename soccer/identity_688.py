"""Historical club identity and England cross-division transfer research.

Separate from sealed 687 model/ledger. No odds, no production forecasts.
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import unicodedata

from soccer.history_684 import SOURCES,SEASONS
from soccer.poisson import fit,predict,metrics
from soccer.walkforward_686 import season_label,validate_block

# Explicit, competition-scoped aliases observed in the pinned historical data.
# No fuzzy edit-distance matches; Belenenses SAD is deliberately not merged
# with a different Belenenses entity.
GROUPS={
 "fra.1":[("AS Monaco","AS Monaco FC"),("Olympique de Marseille","Olympique Marseille"),
          ("Paris Saint-Germain","Paris Saint-Germain FC"),("RC Lens","Racing Club de Lens"),
          ("RC Strasbourg Alsace","RC Strasbourg"),("Stade Rennais FC 1901","Stade Rennais")],
 "por.1":[("Boavista FC","Boavista"),("GD Estoril Praia","GD Estoril"),("Gil Vicente FC","Gil Vicente"),
          ("SL Benfica","Sport Lisboa e Benfica"),("Sporting Clube de Braga","Sporting Braga"),
          ("Sporting Clube de Portugal","Sporting CP")],
 "ned.1":[("AZ Alkmaar","AZ"),("FC Twente","FC Twente '65"),("Feyenoord Rotterdam","Feyenoord"),
          ("NEC Nijmegen","NEC"),("PSV Eindhoven","PSV"),("SBV Vitesse","Vitesse"),
          ("Willem II Tilburg","Willem II"),("SC Heerenveen","sc Heerenveen")],
}
RUNTIME_ALIASES={"por.1":{"casa pia":"Casa Pia AC","benfica":"SL Benfica","sporting cp":"Sporting Clube de Portugal",
                          "sporting braga":"Sporting Clube de Braga"}}
ENGLAND=("eng.1","eng.2")
SHRINK=.5
MIN_TRANSITIONS=4


def mapping():
    return {(slug,n):group[0] for slug,groups in GROUPS.items() for group in groups for n in group}


def club(slug,name):
    return mapping().get((slug,name),name)


def normalize_history(manifest,rows):
    raw=defaultdict(list)
    for r in rows:raw[r["competition_id"],r["season"]].append(r)
    approved={(s["competition_id"],s["season"]) for s in manifest["sources"] if s["status"]=="complete_candidate"}
    if set(raw)!=approved:
        raise ValueError("history manifest mismatch")
    out=[];audit={}
    for slug in SOURCES:
        before=set();after=set()
        for y in SEASONS:
            s=season_label(y);old=raw.get((slug,s),[])
            if not old:continue
            validate_block(old,slug,y)
            names={r[k] for r in old for k in ("home","away")}
            bound=defaultdict(set)
            for name in names:bound[club(slug,name)].add(name)
            if any(len(v)>1 for v in bound.values()):
                raise ValueError("aliases coexist in same season: "+slug+" "+s)
            new=[{**r,"home":club(slug,r["home"]),"away":club(slug,r["away"])} for r in old]
            validate_block(new,slug,y)
            out.extend(new);before.update(names);after.update(bound)
        audit[slug]={"raw_names":len(before),"unique_clubs":len(after),"merged_aliases":len(before)-len(after),
                     "alias_groups":[list(g) for g in GROUPS.get(slug,[]) if len(set(g)&before)>1]}
    if len(out)!=len(rows):raise ValueError("unexpected historical league or season")
    return out,audit


def canonical(name):
    s=unicodedata.normalize("NFKD",name).casefold()
    s="".join(c for c in s if not unicodedata.combining(c))
    s=re.sub(r"[^a-z0-9]+"," ",s).strip()
    return re.sub(r"^(?:fc|afc|cf|sc) | (?:fc|afc|cf|sc|sad)$","",s).strip()


def resolve_fixture_team(slug,name,known):
    """Resolve only exact normalized aliases, with England cross-division identity."""
    leagues=ENGLAND if slug in ENGLAND else (slug,)
    by_key=defaultdict(set)
    for league in leagues:
        for n in known.get(league,[]):
            by_key[canonical(n)].add(club(league,n))
    for (league,n),target in mapping().items():
        if league==slug and target in set(known.get(slug,[])):
            by_key[canonical(n)].add(target)
    k=canonical(name)
    explicit=RUNTIME_ALIASES.get(slug,{}).get(k)
    if explicit in known.get(slug,[]):by_key[k].add(explicit)
    candidates=by_key[k]
    return next(iter(candidates)) if len(candidates)==1 else None


def effects(model,team):
    k=len(model["teams"]);i=model["teams"][team];v=model["coefficients"]
    return v[2+i],v[2+k+i]


def replace_effects(model,changes):
    """Keep existing teams' fitted effects fixed and add or replace entrant effects."""
    old=model["teams"]
    teams=dict(old)
    for team in sorted(changes):
        if team not in teams:teams[team]=len(teams)
    k=len(teams);v=model["coefficients"]
    a=[0.]*k;d=[0.]*k
    for team,i in teams.items():
        a[i],d[i]=changes[team] if team in changes else effects(model,team)
    return {**model,"teams":teams,"coefficients":v[:2]+a+d}


def transfer_parameters(season_models,source,target,y):
    """Only transitions whose destination season was completed strictly before y."""
    samples=[]
    for yr in SEASONS:
        if yr+1>=y:continue
        a=season_models.get((source,yr));b=season_models.get((target,yr+1))
        last=season_models.get((target,yr))
        if a is None or b is None or last is None:continue
        for team in sorted(set(a["teams"])&set(b["teams"])-set(last["teams"])):
            src=effects(a,team);dst=effects(b,team)
            samples.append((team,yr,[dst[i]-SHRINK*src[i] for i in range(2)]))
    if len(samples)<MIN_TRANSITIONS:return None
    return {"n":len(samples),"attack_offset":sum(s[2][0] for s in samples)/len(samples),
            "defence_offset":sum(s[2][1] for s in samples)/len(samples),
            "latest_destination_year":max(s[1]+1 for s in samples)}


def compare(ps,qs,rows):
    if not rows:return {"n":0}
    a,b=metrics(ps,rows),metrics(qs,rows)
    return {"n":len(rows),"baseline":a,"candidate":b,
            "delta_brier":b["brier_sum"]-a["brier_sum"],"delta_log_loss":b["log_loss"]-a["log_loss"]}


def research(rows,fit_model=fit,predict_model=predict):
    grouped=defaultdict(list)
    for r in rows:grouped[r["competition_id"],r["season"]].append(r)
    blocks=[];paired_transfer=[];transfer_base=[];transfer_rows=[]
    season_models={}
    for y in SEASONS:
        # Season models are fitted only after the corresponding fold below.
        if y>=2023:
            for slug in ENGLAND:
                train=[r for year in SEASONS if year<y for r in grouped[slug,season_label(year)]]
                test=grouped[slug,season_label(y)]
                if not train or not test:continue
                if max(r["date"] for r in train)>=min(r["date"] for r in test):raise ValueError("chronological leakage")
                baseline=fit_model(train)
                changes={};params=None
                if slug in ENGLAND:
                    other=next(s for s in ENGLAND if s!=slug)
                    last=season_models.get((slug,y-1));source=season_models.get((other,y-1))
                    params=transfer_parameters(season_models,other,slug,y)
                    if last and source and params:
                        for team in sorted(set(source["teams"])-set(last["teams"])):
                            a,d=effects(source,team)
                            changes[team]=(params["attack_offset"]+SHRINK*a,params["defence_offset"]+SHRINK*d)
                candidate=replace_effects(baseline,changes)
                # Evaluate only matches where a transfer was actually applied,
                # never use future season membership to set model parameters.
                affected=[r for r in test if r["home"] in changes or r["away"] in changes]
                p=[predict_model(baseline,r["home"],r["away"],r["date"])["probabilities"] for r in affected]
                q=[predict_model(candidate,r["home"],r["away"],r["date"])["probabilities"] for r in affected]
                blocks.append({"competition_id":slug,"season":season_label(y),"parameters":params,
                               "applied_clubs":sorted({t for r in affected for t in ("home","away") if r[t] in changes}),
                               "paired":compare(p,q,affected)})
                if y==2025:
                    transfer_base.extend(p);paired_transfer.extend(q);transfer_rows.extend(affected)
        for slug in ENGLAND:
            block=grouped[slug,season_label(y)]
            if block:season_models[slug,y]=fit_model(block)
    return {"folds":blocks,"holdout_2025_26_transfer":compare(transfer_base,paired_transfer,transfer_rows),
            "policy":"prior completed season cross-division effects, fixed shrink 0.5, offsets from earlier observed transitions only; no runtime activation"}


def identity_ablation(original,normalized):
    old=defaultdict(list);new=defaultdict(list)
    for r in original:old[r["competition_id"],r["season"]].append(r)
    for r in normalized:new[r["competition_id"],r["season"]].append(r)
    results=[];pall=[];qall=[];rall=[]
    for slug in SOURCES:
        # Evaluate aliases in the fixed independent 2025/26 season; same matches.
        train_old=[r for y in SEASONS if y<2025 for r in old[slug,season_label(y)]]
        train_new=[r for y in SEASONS if y<2025 for r in new[slug,season_label(y)]]
        a=old[slug,season_label(2025)];b=new[slug,season_label(2025)]
        if not a or not train_old:continue
        m=fit(train_old);n=fit(train_new)
        p=[predict(m,r["home"],r["away"],r["date"])["probabilities"] for r in a]
        q=[predict(n,r["home"],r["away"],r["date"])["probabilities"] for r in b]
        results.append({"competition_id":slug,**compare(p,q,a)})
        pall.extend(p);qall.extend(q);rall.extend(a)
    return {"by_league":results,"holdout":compare(pall,qall,rall)}


def fixture_identity_audit(rows,fixtures):
    before=defaultdict(set);latest=defaultdict(set)
    for r in rows:
        before[r["competition_id"]].update((r["home"],r["away"]))
        if r["season"]==season_label(2025):
            latest[r["competition_id"]].update((r["home"],r["away"]))
    results=[]
    for g in fixtures:
        slug=g.get("competition_id")
        if g.get("sport")!="soccer" or slug not in SOURCES or g.get("completed"):continue
        sides=[]
        for side in ("home","away"):
            team=resolve_fixture_team(slug,g[side],before)
            if team is None:status="identity_unresolved"
            elif team in latest[slug]:status="last_season_in_target"
            elif slug in ENGLAND and any(team in latest[s] for s in ENGLAND if s!=slug):status="cross_division_candidate"
            else:status="historical_only_or_other_division_unavailable"
            sides.append({"provider_name":g[side],"club":team,"status":status})
        results.append({"event_id":str(g["id"]),"competition_id":slug,"teams":sides})
    return results


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--history",default="results/soccer-history-685")
    p.add_argument("--daily",default="frontend/data/daily.json")
    p.add_argument("--output",default="results/soccer-identity-688.json")
    a=p.parse_args();root=Path(a.history)
    manifest=json.loads((root/"manifest.json").read_text())
    raw=[json.loads(line) for line in (root/"candidate_games.jsonl").read_text().splitlines() if line.strip()]
    normalized,audit=normalize_history(manifest,raw)
    report={"kind":"soccer_identity_688_v1","identity":audit,"games":len(normalized),
            "identity_ablation":identity_ablation(raw,normalized),"transfer":research(normalized),
            "fixture_identity_audit":fixture_identity_audit(normalized,json.loads(Path(a.daily).read_text())["games"]) if Path(a.daily).exists() else [],
            "odds_used":False,"automatic_promotion":False,"verdict":"experiment_only; existing 687 ledger unchanged"}
    dest=Path(a.output);dest.parent.mkdir(parents=True,exist_ok=True);dest.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({"identity":audit,"holdout_identity":report["identity_ablation"]["holdout"],
                      "holdout_transfer":report["transfer"]["holdout_2025_26_transfer"]},ensure_ascii=False))


if __name__=="__main__":main()
