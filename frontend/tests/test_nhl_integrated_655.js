"use strict";
const test=require("node:test");
const assert=require("node:assert/strict");
const {integratedComparison,validate}=require("../nhl-joint-model.js");
const fixture={game_id:"2026020567",home:"NJD",away:"BOS",date:"2026-12-19",start_utc:"2026-12-19T17:00:00Z"};
function data(){
 const goalie=(id,confirmed=false)=>({id,name:"Goalie "+id,provider_confirmed:confirmed,confirmation_source:confirmed?"RotoWire":null});
 const s=(h,a,p,w)=>({home_goalie:h,away_goalie:a,markets:{illustrative_ml:{home:p,away:1-p}},scenario_weight:w});
 const h=goalie(1,true),a=goalie(2),b=goalie(3);
 const game={...fixture,captured_at_utc:"2026-12-19T15:00:00Z",status:"conditional_unvalidated_scenarios",
  publishable:false,calibrated:false,forecast_basis:"projected_skaters_and_goalie_scenarios",
  goalie_start_distribution:{NJD:{status:"source_confirmed_provider",probabilities_sum_to_one:true},BOS:{status:"complete_empirical_share",probabilities_sum_to_one:true}},
  scenarios:[s(h,a,.6,.25),s(h,b,.4,.75)],scenario_count:2,
  scenario_weighted_summary:{status:"empirically_weighted_scenarios",official:false,calibrated:false,scenario_weight_sum:1,markets:{illustrative_ml:{home:.45,away:.55}}}};
 return {kind:"nhl_joint_match_daily_runs_v322",date:fixture.date,official:false,calibrated:false,odds_used:false,public_base_replaced:false,run_id:"fixture-run",games:[game]};
}
test("complete starter mass uses the integrated engine's weighted probability",()=>{
 const r=integratedComparison(data(),fixture);assert.equal(r.status,"weighted");assert.deepEqual(r.probabilities,{home:.45,away:.55});assert.equal(r.scenarioCount,2);
});
test("incomplete mass shows range, never a normalized headline",()=>{
 const d=data();d.games[0].goalie_start_distribution.BOS.probabilities_sum_to_one=false;
 const r=integratedComparison(d,fixture);assert.equal(r.status,"conditional");assert.equal(r.probabilities,null);assert.deepEqual(r.range.home,[.4,.6]);
});
test("single unconfirmed pairing stays conditional",()=>{
 const d=data();const g=d.games[0];g.scenarios=g.scenarios.slice(0,1);g.scenario_count=1;g.scenario_weighted_summary=null;g.scenarios[0].scenario_weight=null;
 const r=integratedComparison(d,fixture);assert.equal(r.status,"conditional");assert.deepEqual(r.range.home,[.6,.6]);assert.equal(r.probabilities,null);
});
test("with both provider-confirmed, only the confirmed pairing counts",()=>{
 const d=data();const g=d.games[0];g.scenarios[0].away_goalie.provider_confirmed=true;g.scenarios[0].away_goalie.confirmation_source="RotoWire";
 g.scenarios[0].scenario_weight=1;g.scenarios[1].scenario_weight=0;g.goalie_start_distribution.BOS.status="source_confirmed_provider";
 g.scenario_weighted_summary.markets.illustrative_ml={home:.6,away:.4};
 const r=integratedComparison(d,fixture);assert.equal(r.status,"weighted");assert.equal(r.confirmedSides,2);assert.equal(r.scenarioCount,1);
});
test("reject late capture, wrong fixture, wrong date, odds-fed and blocked entries",()=>{
 const d=data();assert.equal(integratedComparison(d,{...fixture,date:"2026-12-18"}),null);
 assert.equal(integratedComparison(d,{...fixture,home:"NYR"}),null);
 assert.equal(integratedComparison(d,{...fixture,start_utc:"2026-12-19T18:00:00Z"}),null);
 d.games[0].captured_at_utc=fixture.start_utc;assert.equal(integratedComparison(d,fixture),null);
 const e=data();e.odds_used=true;assert.equal(integratedComparison(e,fixture),null);
 const f=data();f.games=[];assert.equal(integratedComparison(f,fixture),null);
});
test("misweighted summary cannot be shown as a match probability",()=>{
 const d=data();d.games[0].scenario_weighted_summary.markets.illustrative_ml={home:.5,away:.5};
 const r=integratedComparison(d,fixture);assert.equal(r.status,"conditional");assert.equal(r.probabilities,null);
});
test("a partial lineup is explicitly marked rather than promoted",()=>{
 const d=data();d.games[0].lineup_coverage={NJD:{partial:true},BOS:{partial:false}};
 assert.equal(integratedComparison(d,fixture).limited,true);
});
test("new contract reads challenger not legacy; missing inputs never substitute legacy",()=>{
 const d=data(),g=d.games[0],version="nhl-challenger-2026-27.1-v1";
 d.challenger_664={model_version:version,official:false,calibrated:false,odds_used:false};
 const candidate=p=>({status:"experimental_conditional",model_version:version,
  captured_at_utc:"2026-12-19T15:30:00Z",official:false,calibrated:false,odds_used:false,
  markets:{illustrative_ml:{home:p,away:1-p},regulation:{home:p-.1,draw:.2,away:.9-p}}});
 g.scenarios[0].challenger_664=candidate(.7);g.scenarios[1].challenger_664=candidate(.5);
 const result=integratedComparison(d,fixture);
 assert.equal(result.modelVersion,version);assert.ok(Math.abs(result.probabilities.home-.55)<1e-12);
 delete g.scenarios[1].challenger_664;
 assert.equal(integratedComparison(d,fixture).probabilities,null);
 delete g.scenarios[0].challenger_664;
 assert.equal(integratedComparison(d,fixture),null);
});

test("published #659 goalie evidence validates without a DOM and preserves challenger output",()=>{
 const d=data(),g=d.games[0],version="nhl-challenger-2026-27.1-v1";
 Object.assign(d,{generated_at_utc:g.captured_at_utc,published_at_utc:g.captured_at_utc,blocked_games:[],challenger_664:{model_version:version}});
 for(const [i,s] of g.scenarios.entries()){
  Object.assign(s,{expected_goals:{home:3,away:2},goalie_integrity_659:{status:"experimental_conditional",official:false,calibrated:false,markets:{illustrative_ml:{home:.6,away:.4}}}});
  Object.assign(s.markets,{regulation:{home:.5,draw:.2,away:.3},three_goal_lead:{home:.2,away:.1},first_to_three_goal_lead:{home:.2,away:.1}});
  const p=i===0?.7:.5;
  s.challenger_664={status:"experimental_conditional",model_version:version,captured_at_utc:g.captured_at_utc,official:false,calibrated:false,odds_used:false,markets:{illustrative_ml:{home:p,away:1-p},regulation:{home:p-.1,draw:.2,away:.9-p}}};
 }
 assert.equal(validate(d),true);
 assert.ok(Math.abs(integratedComparison(d,fixture).probabilities.home-.55)<1e-12);
 g.scenarios[0].markets.regulation.draw=1;
 assert.equal(validate(d),false);
 g.scenarios[0].markets.regulation.draw=.2;
 g.captured_at_utc=g.start_utc;
 assert.equal(validate(d),false);
});
