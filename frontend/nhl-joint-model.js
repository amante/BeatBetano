"use strict";
(function(scope){
 const finite=x=>typeof x==="number"&&Number.isFinite(x);
 const inRange=x=>finite(x)&&x>=0&&x<=1;
 const sumToOne=xs=>xs.every(inRange)&&Math.abs(xs.reduce((a,b)=>a+b,0)-1)<=xs.length*0.000005+Number.EPSILON*4;
 const dayOf=utc=>new Intl.DateTimeFormat("en-CA",{timeZone:"America/Santiago",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date(utc));
 function validate(data){
  if(!data||data.kind!=="nhl_joint_match_daily_runs_v322"||data.official!==false||data.calibrated!==false||data.odds_used!==false||data.public_base_replaced!==false||!Array.isArray(data.games)||!Array.isArray(data.blocked_games))return false;
  if(data.date!==null&&!/^\d{4}-\d{2}-\d{2}$/.test(data.date))return false;
  if(data.date!==null&&(!Number.isFinite(Date.parse(data.generated_at_utc))||!Number.isFinite(Date.parse(data.published_at_utc))))return false;
  const seen=new Set();
  for(const game of data.games){
   const id=String(game&&game.game_id||"");
   if(!id||seen.has(id)||!game.home||!game.away||!Number.isFinite(Date.parse(game.start_utc))||!Number.isFinite(Date.parse(game.captured_at_utc))||Date.parse(game.captured_at_utc)>=Date.parse(game.start_utc)||game.status!=="conditional_unvalidated_scenarios"||game.publishable!==false||game.calibrated!==false||!Array.isArray(game.scenarios)||game.scenario_count!==game.scenarios.length||!game.scenario_count)return false;
   seen.add(id);
   for(const scenario of game.scenarios){
    if(!scenario.home_goalie||!scenario.away_goalie||!scenario.home_goalie.name||!scenario.away_goalie.name||!finite(scenario.expected_goals&&scenario.expected_goals.home)||scenario.expected_goals.home<=0||!finite(scenario.expected_goals&&scenario.expected_goals.away)||scenario.expected_goals.away<=0)return false;
    if(scenario.scenario_weight!==null&&scenario.scenario_weight!==undefined&&!inRange(scenario.scenario_weight))return false;
    for(const goalie of [scenario.home_goalie,scenario.away_goalie])if(goalie.starter_probability!==null&&goalie.starter_probability!==undefined&&!inRange(goalie.starter_probability))return false;
    const integrity=scenario.goalie_integrity_659;
  if(integrity?.status==="experimental_conditional"&&integrity.official===false&&integrity.calibrated===false&&inRange(integrity.markets?.illustrative_ml?.home)){
   const details=make("details",undefined,"nhl-joint-goal-audit");
   details.append(make("summary","Arqueros · 5v5 y situaciones especiales regularizados #659"));
   details.append(make("p","ML local #659: "+pct(integrity.markets.illustrative_ml.home)+" · v12: "+pct(scenario.markets.illustrative_ml.home)+(inRange(reliable?.markets?.illustrative_ml?.home)?" · #658: "+pct(reliable.markets.illustrative_ml.home):"")));
   for(const [goalie,components] of [[scenario.home_goalie,integrity.away_components],[scenario.away_goalie,integrity.home_components]]){
    const evidence=goalie.goalie_integrity_659, audit=evidence?.reconciliation;
    details.append(make("p",goalie.name+" · "+(audit?audit.reconciled_games+"/"+audit.requested_games+" partidos reconciliados":"sin evidencia situacional; factor neutro")));
    if(audit)details.append(make("small","Tiros 5v5 PBP "+audit.pbp_shots_5v5+" · EDGE "+(audit.edge_shots_5v5??"sin datos")+" · diferencia "+(audit.edge_minus_pbp??"sin comparación")));
    for(const phase of ["EV","PP","SH"]){
     for(const row of components?.[phase]?.states||[]){
      details.append(make("small",row.state+" · SV% ajustado "+pct(1-row.goal_rate)+" · peso de evidencia "+pct(row.data_weight)+" · referencia "+pct(1-row.reference_rate)));
     }
    }
   }
   details.append(make("small","Comparación experimental; referencia de candidatos reconciliados, sin calidad de tiros (GSAx). No modifica Base ni v12."));
   card.append(details);
  }
  const m=scenario.markets;
    if(!m||!sumToOne([m.illustrative_ml&&m.illustrative_ml.home,m.illustrative_ml&&m.illustrative_ml.away])||!sumToOne([m.regulation&&m.regulation.home,m.regulation&&m.regulation.draw,m.regulation&&m.regulation.away])||!inRange(m.three_goal_lead&&m.three_goal_lead.home)||!inRange(m.three_goal_lead&&m.three_goal_lead.away)||!inRange(m.first_to_three_goal_lead&&m.first_to_three_goal_lead.home)||!inRange(m.first_to_three_goal_lead&&m.first_to_three_goal_lead.away)||m.first_to_three_goal_lead.home+m.first_to_three_goal_lead.away>1.00001)return false;
    if(m.comeback_after_two_goal_deficit&&(!inRange(m.comeback_after_two_goal_deficit.home)||!inRange(m.comeback_after_two_goal_deficit.away)))return false;
    if(m.strong_win_regulation&&(!inRange(m.strong_win_regulation.home)||!inRange(m.strong_win_regulation.away)||m.strong_win_regulation.home+m.strong_win_regulation.away>1.00001))return false;
    if(m.double_chance_regulation&&(!inRange(m.double_chance_regulation.home)||!inRange(m.double_chance_regulation.away)))return false;
    if(scenario.player_probabilities!==undefined){
     for(const players of Object.values(scenario.player_probabilities)){
      if(!Array.isArray(players)||players.some(p=>!p||!p.player_id||!p.name||!p.expected||!p.probability||
       !finite(p.expected.goals)||p.expected.goals<0||
       (p.expected.assists!==null&&p.expected.assists!==undefined&&(!finite(p.expected.assists)||p.expected.assists<0))||
       (p.expected.points!==null&&p.expected.points!==undefined&&(!finite(p.expected.points)||p.expected.points<0))||
       !inRange(p.probability.goal_at_least_one)||
       (p.probability.assist_at_least_one!==null&&p.probability.assist_at_least_one!==undefined&&!inRange(p.probability.assist_at_least_one))||
       (p.probability.point_at_least_one!==null&&p.probability.point_at_least_one!==undefined&&!inRange(p.probability.point_at_least_one))||
       (p.probability.point_two_or_more!==null&&p.probability.point_two_or_more!==undefined&&!inRange(p.probability.point_two_or_more))))return false;
     }
    }
   }
  }
  return data.blocked_games.every(x=>x&&x.game_id&&x.home&&x.away&&typeof x.reason==="string"&&(!x.category||["lineup_not_confirmed","other_input_unavailable"].includes(x.category)));
 }
 function goalieKey(value){return String(value||"").normalize("NFD").replace(/\p{M}/gu,"").toLowerCase().trim();}
 function scenarioSelection(game){
  const scenarios=game&&game.scenarios;if(!Array.isArray(scenarios))return {scenarios:[],confirmedSides:0};
  const confirmed={home:new Set(),away:new Set()};
  for(const scenario of scenarios)for(const side of ["home","away"]){const goalie=scenario[side+"_goalie"];if(goalie&&goalie.provider_confirmed===true&&String(goalie.confirmation_source||"").toLowerCase()==="rotowire"&&goalie.name)confirmed[side].add(goalieKey(goalie.name));}
  const selected=scenarios.filter(scenario=>["home","away"].every(side=>!confirmed[side].size||confirmed[side].has(goalieKey(scenario[side+"_goalie"]&&scenario[side+"_goalie"].name))));
  return {scenarios:selected,confirmedSides:Number(confirmed.home.size>0)+Number(confirmed.away.size>0)};
 }
 function scenarioCoverage(game,scenarios){
  const sides={};
  for(const side of ["home","away"]){const goalies=scenarios.map(s=>s[side+"_goalie"]);const names=new Set(goalies.map(g=>goalieKey(g.name)));const confirmed=goalies.length>0&&names.size===1&&goalies.every(g=>g.provider_confirmed===true&&String(g.confirmation_source||"").toLowerCase()==="rotowire");sides[side]=confirmed?"confirmado":names.size===1?"candidato único, no confirmado":names.size>1?"múltiples candidatos":"sin escenario compatible";}
  return sides;
 }
 function weighted(game,scenarioList){
  const scenarios=Array.isArray(scenarioList)?scenarioList:scenarioSelection(game).scenarios;if(!scenarios.length)return null;
  const rawWeights=scenarios.map(s=>s.scenario_weight),total=rawWeights.reduce((sum,value)=>sum+value,0);
  if(!rawWeights.every(inRange)||!finite(total)||total<=0)return null;
  const weights=rawWeights.map(value=>value/total);
  const avg=(selector)=>scenarios.reduce((sum,s,i)=>sum+weights[i]*selector(s),0);
  const keys=["regulation","illustrative_ml","three_goal_lead","first_to_three_goal_lead"];
  if(scenarios.every(s=>s.markets.comeback_after_two_goal_deficit))keys.push("comeback_after_two_goal_deficit");
  if(scenarios.every(s=>s.markets.strong_win_regulation))keys.push("strong_win_regulation");
  if(scenarios.every(s=>s.markets.double_chance_regulation))keys.push("double_chance_regulation");
  const markets={};
  for(const key of keys){const first=scenarios[0].markets[key];markets[key]={};for(const outcome of Object.keys(first))markets[key][outcome]=avg(s=>s.markets[key][outcome]);}
  const homeGoals=avg(s=>s.expected_goals.home),awayGoals=avg(s=>s.expected_goals.away);
  const hasStrength=scenarios.every(s=>s.expected_goals_by_strength&&[game.home,game.away].every(team=>
   ["EV","PP","SH"].every(key=>finite(s.expected_goals_by_strength[team]&&s.expected_goals_by_strength[team][key]))));
  const byStrength={};
  if(hasStrength)for(const team of [game.home,game.away]){
   byStrength[team]={};
   for(const key of ["EV","PP","SH"])byStrength[team][key]=avg(s=>s.expected_goals_by_strength[team][key]);
  }
  const restRows=scenarios.map(s=>s.schedule_rest_effect);
  const restComplete=restRows.every(x=>x&&["applied_experimental","observed_no_difference"].includes(x.status));
  const scheduleRestEffect=restComplete?{status:restRows.some(x=>x.status==="applied_experimental")?"applied_experimental":"observed_no_difference",
   home_rest_days:restRows[0].home_rest_days,away_rest_days:restRows[0].away_rest_days,
   rest_differential_days:restRows[0].rest_differential_days,
   probability_before:avg(s=>s.schedule_rest_effect.probability_before),
   probability_after:markets.illustrative_ml.home,
   probability_delta_home_percentage_points:(markets.illustrative_ml.home-avg(s=>s.schedule_rest_effect.probability_before))*100,
   coefficient_logit_per_day:restRows[0].coefficient_logit_per_day,calibrated:false}:null;
  const edgeRows=scenarios.map(s=>s.goalie_edge_effect||{status:"not_applied"});
  const edgeApplied=edgeRows.filter(x=>x.status==="applied_experimental").length;
  const goalieEdgeEffect={status:edgeApplied?"applied_experimental":"not_applied",
   applied_scenarios:edgeApplied,total_scenarios:scenarios.length,
   probability_delta_home_percentage_points:avg(s=>{
    const value=s.goalie_edge_effect?.probability_delta?.illustrative_ml?.home;
    return finite(value)?value:0;
   })*100,official:false,calibrated:false};
  return {expected_goals:{home:homeGoals,away:awayGoals,total:homeGoals+awayGoals},
   expected_goals_by_strength:hasStrength?byStrength:null,markets,schedule_rest_effect:scheduleRestEffect,
   goalie_edge_effect:goalieEdgeEffect};
 }
 function selectDate(data,date){if(!validate(data)||!date||date!==data.date)return null;return data.games.filter(g=>dayOf(g.start_utc)===date);}
 // Headline probabilities come exclusively from the integrated engine.
 // Missing historical starter mass is not silently normalized, and a single
 // unconfirmed pairing is still conditional (not a match-level forecast).
 function integratedComparison(data,fixture){
  if(!data||data.kind!=="nhl_joint_match_daily_runs_v322"||data.odds_used!==false||
     data.official!==false||data.calibrated!==false||data.public_base_replaced!==false||
     data.date!==fixture.date||!Array.isArray(data.games))return null;
  const normalize=id=>String(id||"").replace(/^nhl[-_:]/,"");
  const matches=data.games.filter(g=>normalize(g.game_id)===normalize(fixture.game_id)&&
    g.home===fixture.home&&g.away===fixture.away&&(!fixture.start_utc||Date.parse(g.start_utc)===Date.parse(fixture.start_utc)));
  if(matches.length!==1)return null;
  const g=matches[0];
  if(g.status!=="conditional_unvalidated_scenarios"||g.publishable!==false||
     g.calibrated!==false||!(Date.parse(g.captured_at_utc)<Date.parse(g.start_utc))||
     !Array.isArray(g.scenarios)||g.scenario_count!==g.scenarios.length)return null;
  const selected=scenarioSelection(g);
  const scenarios=selected.scenarios;
  if(!scenarios.length||scenarios.some(s=>!sumToOne([s.markets?.illustrative_ml?.home,s.markets?.illustrative_ml?.away])))return null;
  const providerNames={home:[...new Set(scenarios.map(s=>s.home_goalie?.name).filter(Boolean))],
                       away:[...new Set(scenarios.map(s=>s.away_goalie?.name).filter(Boolean))]};
  const proxy=scenarios.some(s=>!Number.isInteger(s.home_goalie?.id)||!Number.isInteger(s.away_goalie?.id));
  const limited=proxy||g.forecast_basis!=="projected_skaters_and_goalie_scenarios"||Object.values(g.lineup_coverage||{}).some(c=>c.partial);
  // Once the challenger contract is published, do not silently use legacy
  // scenario markets as the headline experimental probability.
  if(data.challenger_664?.model_version==="nhl-challenger-2026-27.1-v1"){
   const candidate=s=>s.challenger_664;
   const valid=s=>{
    const c=candidate(s),ml=c?.markets?.illustrative_ml,rt=c?.markets?.regulation;
    return c?.status==="experimental_conditional"&&c.model_version===data.challenger_664.model_version&&
     c.official===false&&c.calibrated===false&&c.odds_used===false&&
     Date.parse(c.captured_at_utc)<Date.parse(g.start_utc)&&
     sumToOne([ml?.home,ml?.away])&&sumToOne([rt?.home,rt?.draw,rt?.away])&&
     ml.home>=rt.home-2e-5&&ml.home<=rt.home+rt.draw+2e-5;
   };
   const markets=scenarios.filter(valid);
   const range={};
   for(const side of ["home","away"])if(markets.length){
    const values=markets.map(s=>candidate(s).markets.illustrative_ml[side]);
    range[side]=[Math.min(...values),Math.max(...values)];
   }
   const ws=g.scenarios.map(s=>s.scenario_weight);
   const mass=["home","away"].every(side=>{
    const d=g.goalie_start_distribution?.[g[side]];
    return d?.probabilities_sum_to_one===true&&["source_confirmed_provider","complete_empirical_share"].includes(d.status);
   });
   const full=mass&&sumToOne(ws)&&g.scenarios.every((s,i)=>ws[i]===0||valid(s));
   const probabilities=full?Object.fromEntries(["home","away"].map(side=>[side,
    g.scenarios.reduce((sum,s,i)=>sum+(ws[i]?ws[i]*candidate(s).markets.illustrative_ml[side]:0),0)])):null;
   // Consumers assume a conditional range exists. If the candidate is entirely
   // unavailable, return null (not a legacy probability).
   if(!full&&!markets.length)return null;
   return {status:full?"weighted":"conditional",probabilities,range,providerNames,
    confirmedSides:selected.confirmedSides,scenarioCount:scenarios.length,limited,
    coverage:g.lineup_coverage,forecastBasis:g.forecast_basis,runId:data.run_id,
    modelVersion:data.challenger_664.model_version,capturedAt:g.captured_at_utc};
  }
  const summary=g.scenario_weighted_summary;
  const weights=scenarios.map(s=>s.scenario_weight);
  const massComplete=["home","away"].every(side=>{
   const d=g.goalie_start_distribution?.[g[side]];
   return d?.probabilities_sum_to_one===true&&["source_confirmed_provider","complete_empirical_share"].includes(d.status);
  });
  const full=summary?.status==="empirically_weighted_scenarios"&&summary.official===false&&summary.calibrated===false&&
   massComplete&&sumToOne(weights)&&Math.abs(summary.scenario_weight_sum-1)<1e-5&&
   sumToOne([summary.markets?.illustrative_ml?.home,summary.markets?.illustrative_ml?.away])&&
   ["home","away"].every(side=>Math.abs(summary.markets.illustrative_ml[side]-
     scenarios.reduce((sum,s,i)=>sum+weights[i]*s.markets.illustrative_ml[side],0))<1e-5);
  const range={};
  for(const side of ["home","away"]){
   const values=scenarios.map(s=>s.markets.illustrative_ml[side]);
   range[side]=[Math.min(...values),Math.max(...values)];
  }
  return {status:full?"weighted":"conditional",probabilities:full?summary.markets.illustrative_ml:null,
   range,providerNames,confirmedSides:selected.confirmedSides,scenarioCount:scenarios.length,limited,
   coverage:g.lineup_coverage,forecastBasis:g.forecast_basis,runId:data.run_id,modelVersion:g.model_version,
   capturedAt:g.captured_at_utc};
 }
 const integratedApi={integratedComparison,validate};
 scope.PulsoNhlIntegratedForecast=integratedApi;
 if(typeof module==="object"&&module.exports)module.exports={validate,selectDate,dayOf,weighted,scenarioSelection,scenarioCoverage,integratedComparison};
 const doc=scope.document;if(!doc)return;
 const root=doc.getElementById("nhl-joint-model");if(!root||new URLSearchParams(scope.location.search).get("sport")!=="nhl")return;
 const make=(tag,text,cls)=>{const el=doc.createElement(tag);if(text!==undefined)el.textContent=text;if(cls)el.className=cls;return el;};
 const pct=x=>inRange(x)?(x*100).toFixed(1).replace(".",",")+"%":"—";
 let feed=null,error=null,dateInput=doc.getElementById("daily-date");
 let rotowireFeed=null;
 function rotowirePlayerText(player){
  if(!player||!player.name)return "";
  const identity=player.player_id?"ID NHL "+player.player_id:"identidad pendiente";
  const status=player.reported_status?" · "+player.reported_status:"";
  return player.name+" · "+identity+status;
 }
 function rotowireSectionText(section){
  if(!section||!Array.isArray(section.players)||!section.players.length)return "Sin nombres identificados";
  return section.players.map(rotowirePlayerText).join(" · ");
 }
 function addRotowireEvidence(parent,game){
  const embedded=game&&game.rotowire_pregame;
  const record=embedded?{
   game_id:game.game_id,home:game.home,away:game.away,status:embedded.status,
   teams:embedded.teams,market_observation:embedded.market_observation,source:embedded.source
  }:(rotowireFeed&&Array.isArray(rotowireFeed.games)?rotowireFeed.games.find(x=>String(x.game_id)===String(game.game_id)):null);
  if(!record)return;
  const details=make("details",undefined,"nhl-joint-context");
  const effectLabel=embedded
   ? embedded.probabilities_modified===true
    ? " · efecto aplicado al escenario experimental"
    : " · capturado, sin cambio cuantificado"
   : " · fuente observada; efecto del modelo no informado";
  details.append(make("summary","RotoWire · evidencia pregame"+effectLabel));
  if(record.status!=="observed"){
   details.append(make("p","Captura RotoWire no disponible para este partido."));
   if(record.source_error||record.reason)details.append(make("small",record.source_error||record.reason));
   parent.append(details);return;
  }
  if(embedded){
   details.append(make("p",embedded.probabilities_modified===true
    ? "RotoWire cambió los goles esperados y las probabilidades de estos escenarios experimentales. El porcentaje base publicado se mantiene separado y no fue reemplazado."
    : "RotoWire se capturó para este partido, pero no produjo un cambio cuantificado en los escenarios. El porcentaje base publicado se mantiene separado."));
  }
  for(const team of [record.home,record.away]){
   const evidence=record.teams&&record.teams[team];
   if(!evidence)continue;
   details.append(make("strong",team));
   details.append(make("p","Portero · "+(evidence.goalie?rotowirePlayerText({...evidence.goalie,reported_status:evidence.goalie.reported_status}):"sin identificación")));
   details.append(make("p","PP1 · "+rotowireSectionText(evidence.power_play_1)));
   details.append(make("p","PP2 · "+rotowireSectionText(evidence.power_play_2)));
   details.append(make("p","Lesiones · "+rotowireSectionText(evidence.injuries)));
  }
  const market=record.market_observation||{};
  const ml=market.moneyline||{},total=market.total_goals||{};
  details.append(make("p","Mercado RotoWire · ML "+(ml.raw||"s/d")+" · Total "+(total.line??"s/d")));
  details.append(make("small","Capturado "+(record.source&&record.source.captured_at_utc||rotowireFeed.captured_at_utc||"s/d")+" · Las cuotas son informativas. PP1/PP2 solo entra al cálculo si ambas unidades y sus jugadores quedan identificados y tienen historial."));
  parent.append(details);
 }
 function addRotowireDepthChart(parent,game){
  const record=game&&game.rotowire_depth_chart;
  if(!record)return;
  const details=make("details",undefined,"nhl-joint-context");
  details.append(make("summary","RotoWire · profundidad por puesto"));
  details.append(make("p","Jerarquía de plantilla y marcas del proveedor. El orden no confirma líneas del partido ni disponibilidad independiente."));
  const labels={LW:"Ala izquierda",C:"Centro",RW:"Ala derecha",LD:"Defensa izquierda",RD:"Defensa derecha",G:"Arquero"};
  for(const team of [game.home,game.away]){
   const evidence=record.teams&&record.teams[team];
   details.append(make("strong",team));
   if(!evidence||["not_found","source_unavailable"].includes(evidence.status)){
    details.append(make("p","Depth chart no disponible para este equipo."));
    continue;
   }
   if(evidence.status==="subscriber_restricted"){
    details.append(make("p","RotoWire no expuso este depth chart en la captura."));
    continue;
   }
   if(evidence.status==="source_not_available_before_puck_drop"){
    details.append(make("p","La captura no fue anterior al inicio del partido; no se usa."));
    continue;
   }
   let found=false;
   for(const position of ["LW","C","RW","LD","RD","G"]){
    const players=evidence.positions&&evidence.positions[position];
    if(!Array.isArray(players)||!players.length)continue;
    found=true;
    details.append(make("p",labels[position]+" · "+players.map(player=>{
     const name=player.name||"Jugador sin resolver";
     const rank="#"+(player.depth_rank||"—");
     const status=player.reported_status?" · "+player.reported_status:"";
     return rank+" "+name+status;
    }).join(" · ")));
   }
   if(!found)details.append(make("p","Sin jugadores reconciliados."));
  }
  details.append(make("small","Fuente RotoWire · "+(record.source&&record.source.captured_at_utc||"hora no disponible")+" · Estados editoriales; no modifican probabilidades."));
  parent.append(details);
 }
 function addOpponentStyleCandidate(parent,game){
  const item=game&&game.opponent_style_matchup;if(!item)return;
  const details=make("details",undefined,"nhl-joint-context");
  const candidate=item.status==="experimental_candidate";
  details.append(make("summary",candidate?"Estilo y emparejamiento rival · candidato experimental":"Estilo y emparejamiento rival · "+(item.status||"pendiente")));
  if(candidate){
   details.append(make("p","Escenario por goles esperados · "+game.home+" "+pct(item.home_probability)+" · "+game.away+" "+pct(item.away_probability)));
   details.append(make("p","Goles esperados · "+game.home+" "+Number(item.expected_goals[game.home]).toFixed(2)+" · "+game.away+" "+Number(item.expected_goals[game.away]).toFixed(2)));
   const delta=finite(item.delta_home_percentage_points)?(item.delta_home_percentage_points>0?"+":"")+item.delta_home_percentage_points.toFixed(2).replace(".",",")+" pp":"—";
   details.append(make("p","Cambio del escenario vs su propio baseline de estilo · "+delta));
   details.append(make("small","Ventana "+item.feature_window_games+" partidos · histórico previo disponible: "+item.prior_games_in_source+" partidos. Holdout retrospectivo: "+(item.holdout&&item.holdout.games||"—")+" juegos."));
  }else{
   details.append(make("p","No se calculó un porcentaje de estilo para este partido: "+(item.status||"evidencia pendiente")+"."));
  }
  details.append(make("small","Candidato experimental con tiros/ubicación histórica estrictamente previa y Poisson ilustrativo. No reemplaza ni modifica el porcentaje base publicado; no está aprobado para producción ni usa cuotas."));
  parent.append(details);
 }
 function addRosterImpactAudit(parent,game){
  const impact=game&&game.lineup_impact;
  if(!impact||typeof impact!=="object")return;
  const details=make("details",undefined,"nhl-joint-context");
  details.append(make("summary","Plantilla y bajas · efecto incluido en el cálculo"));
  let rendered=false;
  for(const team of [game.home,game.away]){
   const row=impact[team];
   if(!row||typeof row!=="object")continue;
   const availability=row.availability||row.rotowire_availability_adjustment;
   if(availability&&typeof availability==="object"){
    rendered=true;
    if(availability.applied===true){
     const lost=finite(availability.excluded_goal_rate)?availability.excluded_goal_rate.toFixed(2).replace(".",","):"—";
     details.append(make("p",team+" · "+(availability.players||[]).length+" bajas OUT/IR reconciliadas · −"+lost+" goles por partido de equipo incorporados antes de calcular probabilidades."));
     for(const player of availability.players||[]){
      const rate=finite(player.historical_goals_per_team_game)?player.historical_goals_per_team_game.toFixed(2).replace(".",","):"—";
      details.append(make("small",player.name+" · "+player.status+" · aporte histórico "+rate+" goles/partido de equipo."));
     }
     details.append(make("small","No se inventa un reemplazo: su aporte queda sin estimar hasta tener una alineación activa identificada."));
    }else{
     details.append(make("p",team+" · ajuste de bajas no aplicado: "+(availability.reason||"evidencia insuficiente")+".")); 
    }
    for(const missing of availability.unresolved||[])details.append(make("small",missing.name+" · "+missing.status+" · identidad/historial sin reconciliar; no modifica el cálculo."));
   }
   if(Array.isArray(row.out_of_projection)||row.team_net_change_vs_previous_roster_per_game){
    rendered=true;
    for(const player of row.out_of_projection||[]){
     const p=player.contribution_per_game||{};
     details.append(make("small",team+" · fuera de la proyección: "+player.name+" · "+(finite(p.goals)?p.goals.toFixed(2):"—")+" G, "+(finite(p.assists)?p.assists.toFixed(2):"—")+" A por partido según su historial."));
    }
    for(const player of row.incoming_to_projected_lineup||[]){
     const p=player.projected_contribution_per_game||{};
     details.append(make("small",team+" · reemplazo: "+player.name+" · "+(finite(p.goals)?p.goals.toFixed(2):"—")+" G, "+(finite(p.assists)?p.assists.toFixed(2):"—")+" A/partido tras redistribuir minutos."));
    }
    const net=row.team_net_change_vs_previous_roster_per_game;
    if(net&&finite(net.goals))details.append(make("p",team+" · cambio neto estimado: "+(net.goals>0?"+":"")+net.goals.toFixed(2).replace(".",",")+" goles por partido frente a la plantilla de referencia."));
   }
  }
  if(!rendered)return;
  details.append(make("small","Efectos experimentales basados en producción histórica y disponibilidad reportada; no están calibrados."));
  parent.append(details);
 }
 function addRotowirePPAudit(parent,game){
  const distribution=game&&game.minute_distribution||{};
  const teams=[game.home,game.away];
  const rows=teams.map(team=>({team,audit:distribution[team]&&distribution[team].rotowire_power_play}));
  if(!rows.some(x=>x.audit))return;
  const details=make("details",undefined,"nhl-joint-context");
  const applied=rows.filter(x=>x.audit&&x.audit.applied).length;
  details.append(make("summary",applied?"PP1/PP2 · ajuste aplicado a "+applied+" equipo"+(applied===1?"":"s"):"PP1/PP2 · sin ajuste por evidencia incompleta"));
  const reasons={
   rotowire_observation_unavailable:"captura RotoWire no disponible",
   power_play_1_not_observed:"unidad PP1 no observada",
   power_play_2_not_observed:"unidad PP2 no observada",
   power_play_1_does_not_have_five_resolved_players:"PP1 no tiene cinco jugadores identificados",
   power_play_2_does_not_have_five_resolved_players:"PP2 no tiene cinco jugadores identificados",
   power_play_1_contains_unresolved_player_identity:"faltan identidades confirmadas en PP1",
   power_play_2_contains_unresolved_player_identity:"faltan identidades confirmadas en PP2",
   player_appears_in_both_power_play_units:"un jugador aparece en ambas unidades",
   no_projected_team_power_play_minutes:"sin minutos PP proyectados",
   no_historical_PP_minutes_for_RotoWire_units:"historial de minutos PP insuficiente",
   historical_PP_minutes_cannot_allocate_full_budget:"no se pudo distribuir el presupuesto PP",
   could_not_conserve_projected_power_play_minutes:"no se pudo conservar el total de minutos PP",
   projected_power_play_budget_exceeds_unit_capacity:"la capacidad de minutos de las unidades no alcanza"
  };
  for(const row of rows){
   const audit=row.audit;if(!audit)continue;
   if(audit.applied){
    const delta=finite(audit.projected_PP_goal_delta)?(audit.projected_PP_goal_delta>0?"+":"")+audit.projected_PP_goal_delta.toFixed(3).replace(".",","):"—";
    details.append(make("p",row.team+" · "+audit.team_PP_minutes_before?.toFixed(1)+" min PP conservados · contribución PP1/PP2 "+audit.projected_PP_goals_before?.toFixed(3)+" → "+audit.projected_PP_goals_after?.toFixed(3)+" goles · Δ "+delta+" goles"));
    for(const key of ["PP1","PP2"]){const unit=audit.units&&audit.units[key];if(Array.isArray(unit))details.append(make("small",key+" · "+unit.map(p=>p.name+" ("+(p.projected_PP_minutes||0).toFixed(1)+" min)").join(" · ")));}
   }else details.append(make("p",row.team+" · sin ajuste: "+(reasons[audit.reason]||audit.reason||"evidencia insuficiente")));
  }
  details.append(make("small","Reasigna el presupuesto PP existente según el tiempo histórico en PP; no crea minutos ni confirma las alineaciones. Escenario experimental, sin calibración."));
  parent.append(details);
 }
 function ppImpactText(impact,game){
  if(!impact||impact.status!=="applied_unvalidated_scenario_delta")return null;
  const delta=impact.market_probability_delta||{},ml=delta.illustrative_ml||{};
  const pp=x=>finite(x)?(x>0?"+":"")+(x*100).toFixed(2).replace(".",",")+" pp":"—";
  const goals=[];
  for(const code of [game.home,game.away]){
   const before=impact[code===game.home?"home_expected_goals_without_PP1_PP2":"away_expected_goals_without_PP1_PP2"];
   const after=code===game.home?impact.current_home_expected_goals:impact.current_away_expected_goals;
   if(finite(before)&&finite(after))goals.push(code+" Δ "+(after-before>0?"+":"")+(after-before).toFixed(3).replace(".",",")+" goles");
  }
  return "Efecto PP1/PP2 vs cálculo base · ML "+game.home+" "+pp(ml.home)+" · "+game.away+" "+pp(ml.away)+(goals.length?" · "+goals.join(" · "):"")+" · experimental";
 }
 function weightedPPImpactText(game,scenarioList){
  const scenarios=Array.isArray(scenarioList)?scenarioList:scenarioSelection(game).scenarios;
  if(!scenarios.length)return null;
  const impacts=scenarios.map(s=>s.rotowire_pp_impact),rawWeights=scenarios.map(s=>s.scenario_weight),total=rawWeights.reduce((sum,value)=>sum+value,0);
  if(impacts.some(x=>!x||x.status!=="applied_unvalidated_scenario_delta")||!finite(total)||total<=0)return null;
  const weights=rawWeights.map(value=>value/total);
  const avg=selector=>impacts.reduce((sum,item,i)=>sum+weights[i]*selector(item),0);
  const mlHome=avg(x=>x.market_probability_delta?.illustrative_ml?.home);
  const mlAway=avg(x=>x.market_probability_delta?.illustrative_ml?.away);
  const homeGoals=avg(x=>x.current_home_expected_goals-x.home_expected_goals_without_PP1_PP2);
  const awayGoals=avg(x=>x.current_away_expected_goals-x.away_expected_goals_without_PP1_PP2);
  const pp=x=>finite(x)?(x>0?"+":"")+(x*100).toFixed(2).replace(".",",")+" pp":"—";
  const g=x=>finite(x)?(x>0?"+":"")+x.toFixed(3).replace(".",","):"—";
  return "Efecto PP1/PP2 ponderado vs base · "+game.home+" "+pp(mlHome)+" ML, "+g(homeGoals)+" goles · "+game.away+" "+pp(mlAway)+" ML, "+g(awayGoals)+" goles · escenario experimental";
 }
 function addPlayerProbabilities(parent,team,players){
  if(!Array.isArray(players)||!players.length)return;
  const details=make("details",undefined,"nhl-joint-player-props");
  details.append(make("summary",team+" · probabilidades individuales ("+players.length+")"));
  const list=make("div",undefined,"nhl-joint-player-list");
  for(const player of players){
   const row=make("article",undefined,"nhl-joint-player-row");
   row.append(make("strong",player.name));
   const p=player.probability||{};
   row.append(make("span","Gol ≥1 "+pct(p.goal_at_least_one)+" · Asistencia ≥1 "+pct(p.assist_at_least_one)+" · Punto ≥1 "+pct(p.point_at_least_one)+" · 2+ puntos "+pct(p.point_two_or_more)));
   row.append(make("small","Proyección: "+(player.expected.goals??0).toFixed(2)+" G + "+(player.expected.assists==null?"s/d":player.expected.assists.toFixed(2)+" A")+" = "+(player.expected.points==null?"s/d":player.expected.points.toFixed(2)+" P")+" · escenario experimental, sin calibrar"));
   const assistSplit=player.expected.assists_by_strength;if(assistSplit)row.append(make("small","Asistencias estimadas por uso · EV "+(finite(assistSplit.EV)?assistSplit.EV.toFixed(2):"—")+" · PP "+(finite(assistSplit.PP)?assistSplit.PP.toFixed(2):"—")+" · PK "+(finite(assistSplit.SH)?assistSplit.SH.toFixed(2):"—")));
   list.append(row);
  }
  details.append(list);parent.append(details);
 }
 function goalProjectionText(game,goals){
  if(!goals||!finite(goals.home)||!finite(goals.away))return "Proyección de goles no disponible";
  const total=finite(goals.total)?goals.total:goals.home+goals.away;
  return "Goles esperados en 60 min · "+game.home+" "+goals.home.toFixed(2)+" — "+goals.away.toFixed(2)+" "+game.away+" · total "+total.toFixed(2);
 }
 function goalStrengthText(game,byTeam){
  if(!byTeam||!byTeam[game.home]||!byTeam[game.away])return null;
  const side=(team)=>team+" · EV "+(finite(byTeam[team].EV)?byTeam[team].EV.toFixed(2):"—")+
   " · PP "+(finite(byTeam[team].PP)?byTeam[team].PP.toFixed(2):"—")+
   " · PK/SH "+(finite(byTeam[team].SH)?byTeam[team].SH.toFixed(2):"—");
  return "Desglose de goles · "+side(game.home)+" · "+side(game.away);
 }
 function goalInputAudit(game){
  const details=make("details",undefined,"nhl-joint-goal-audit");
  details.append(make("summary","Qué entra y qué falta en la proyección"));
  const coverage=game.lineup_coverage||{};
  const aggregateTeams=[game.home,game.away].filter(team=>coverage[team]?.mode==="team_aggregate_fallback");
  const legacyAggregate=game.forecast_basis==="team_aggregate_fallback"&&aggregateTeams.length===0;
  if(legacyAggregate)aggregateTeams.push(game.home,game.away);
  const individualTeams=[game.home,game.away].filter(team=>!aggregateTeams.includes(team));
  if(aggregateTeams.length===2){
   details.append(make("p","Ambos equipos usan el baseline agregado: goles a favor/en contra, tiros permitidos y escenario de arquero. No hay producción individual de líneas, props, ni reemplazos atribuidos."));
  }else if(aggregateTeams.length===1){
   details.append(make("p",aggregateTeams[0]+" usa baseline agregado de equipo; "+individualTeams[0]+" sí incorpora sus patinadores identificados, sus minutos y probabilidades individuales. La estimación del equipo agregado no atribuye producción a jugadores."));
  }else{
   details.append(make("p","Incluye producción y minutos individuales de los patinadores proyectados; tiros permitidos y goles recibidos por el rival a nivel de equipo; PP frente a PK y exposición a penalidades; escenarios de arquero; y, si hay evidencia, rivalidad/división."));
  }
  details.append(make("p","Las líneas entran por los jugadores y su despliegue, pero no se estima química de tríos. La defensa usa tasas colectivas: falta medir la supresión individual de cada par."));
  const rest=game.schedule_rest_effect||game.scenario_weighted_summary?.schedule_rest_effect;
  if(rest&&rest.status==="applied_experimental"){
   const delta=finite(rest.probability_delta_home_percentage_points)?(rest.probability_delta_home_percentage_points>0?"+":"")+rest.probability_delta_home_percentage_points.toFixed(2).replace(".",",")+" pp":"—";
   details.append(make("p","Descanso diferencial aplicado solo al ganador experimental: "+game.home+" "+(rest.home_rest_days??"—")+" días vs "+game.away+" "+(rest.away_rest_days??"—")+" días · cambio ponderado "+delta+". No cambia los goles esperados."));
  }else if(rest&&rest.status==="observed_no_difference"){
   details.append(make("p","Descanso capturado para ambos equipos; diferencial 0 días, por eso no cambió el ganador experimental."));
  }else{
   details.append(make("p","Descanso no aplicado al ganador experimental: "+(rest?.reason||"faltan fuentes pregame completas para ambos equipos")+"."));
  }
  details.append(make("p","Viaje, zona horaria y secuencia de ruta siguen como contexto sin coeficiente estimado. Árbitros: falta enlazar crews con penalidades históricas."));
  details.append(make("small","Escenario de goles reglamentarios experimental, sin calibración; no reemplaza el pronóstico base de PULSO."));
  return details;
 }
 function addScenario(game,scenario,index){
  const card=make("article",undefined,"nhl-joint-scenario"),goalie=(g)=>g.name+(g.provider_confirmed&&g.confirmation_source==="RotoWire"?" · confirmado por RotoWire":inRange(g.starter_probability)?" · peso experimental "+pct(g.starter_probability):" · candidato");
  card.append(make("h5","Escenario "+(index+1)+" · Local: "+goalie(scenario.home_goalie)+" · Visita: "+goalie(scenario.away_goalie)));
  card.append(make("p",goalProjectionText(game,scenario.expected_goals),"nhl-joint-goals"));
  const audit=scenario.experimental_audit;
  if(audit?.delta_pp){
   const details=make("details",undefined,"nhl-joint-footnote");
   const pp=x=>finite(x)?(x>0?"+":"")+x.toFixed(2).replace(".",",")+" pp":"—";
   details.append(make("summary","Impacto experimental · "+game.home+" · sin calibrar"));
   for(const [key,label] of [["without_goalie","Arqueros frente al promedio defensivo"],["without_rivalry","División y rivalidad"],["without_both","Efecto conjunto"]]){
    const d=audit.delta_pp[key];
    if(d)details.append(make("p",label+" · ML "+pp(d.illustrative_ml.home)+" · RT "+pp(d.regulation.home)+" · 1X "+pp(d.double_chance_regulation.home)+" · FUERTE "+pp(d.strong_win_regulation.home)+" · +3 "+pp(d.three_goal_lead.home)+" · Primero +3 "+pp(d.first_to_three_goal_lead.home)));
   }
   const ot=audit.ot;
   if(ot)details.append(make("p","Alternativa sin descanso · ML local "+pct(ot.ml_home)+" · OT/SO local "+pct(ot.home)+" en "+ot.games+" empates históricos · "+pp(ot.delta_vs_even_pp)+" frente a reparto 50/50"));
   for(const g of [scenario.home_goalie,scenario.away_goalie]){
    if(g.form)details.append(make("p",g.name+" · Atajadas en últimos cinco partidos o menos "+pct(g.form.recent_sv)+" · anteriores "+(finite(g.form.previous_sv)?pct(g.form.previous_sv):"sin muestra")+" · temporada "+pct(g.form.pooled_sv)));
   }
   details.append(make("small","Cada diferencia compara el mismo escenario al retirar el factor indicado. Los efectos pueden solaparse."));
   card.append(details);
  }
  const restEffect=scenario.schedule_rest_effect;
  if(restEffect){
   const signed=finite(restEffect.probability_delta_home_percentage_points)?(restEffect.probability_delta_home_percentage_points>0?"+":"")+restEffect.probability_delta_home_percentage_points.toFixed(2).replace(".",",")+" pp":"—";
   const restText=restEffect.status==="applied_experimental"?"Descanso · "+game.home+" "+restEffect.home_rest_days+" días / "+game.away+" "+restEffect.away_rest_days+" días · Δ ganador experimental "+signed:restEffect.status==="observed_no_difference"?"Descanso observado · diferencial 0 días · sin cambio de probabilidad":"Descanso sin ajuste · "+(restEffect.reason||"evidencia incompleta");
   card.append(make("p",restText,"nhl-joint-footnote"));
  }
  const splitText=goalStrengthText(game,scenario.expected_goals_by_strength);if(splitText)card.append(make("p",splitText,"nhl-joint-footnote"));const ppText=ppImpactText(scenario.rotowire_pp_impact,game);if(ppText)card.append(make("p",ppText,"nhl-joint-footnote"));
  const shadow=scenario.goalie_strength_state_shadow;
  if(shadow?.status==="experimental_conditional"&&shadow.official===false&&shadow.calibrated===false&&inRange(shadow.markets?.illustrative_ml?.home)){
   const details=make("details",undefined,"nhl-joint-goal-audit");
   details.append(make("summary","Arqueros por situación · comparación experimental"));
   details.append(make("p","ML local con 5v5 + estados especiales: "+pct(shadow.markets.illustrative_ml.home)+" · v12: "+pct(scenario.markets.illustrative_ml.home)));
   for(const goalie of [scenario.home_goalie,scenario.away_goalie]){
    const profile=goalie.strength_state;
    if(profile?.status!=="observed"||!profile.states)continue;
    details.append(make("p",goalie.name+" · "+profile.reconciled_games+"/"+profile.requested_games+" partidos reconciliados"));
    for(const state of ["5v5","4v5","3v5","5v4","5v3"]){
     const row=profile.states[state];if(!row||!finite(row.shots)||!finite(row.goals))continue;
     details.append(make("small",state+" · "+row.shots+" tiros · "+(row.shots>0?pct(1-row.goals/row.shots):"sin muestra")+" SV%"));
    }
   }
   details.append(make("small","Muestra reciente de eventos oficiales. No calibrado; no sustituye la Base ni el integrado v12."));
   card.append(details);
  }
  const reliable=scenario.goalie_strength_reliability_658;
  if(reliable?.status==="experimental_conditional"&&reliable.official===false&&reliable.calibrated===false&&inRange(reliable.markets?.illustrative_ml?.home)){
   const details=make("details",undefined,"nhl-joint-goal-audit");
   details.append(make("summary","Arqueros por situación · ajuste de fiabilidad #658"));
   details.append(make("p","ML local ajustado: "+pct(reliable.markets.illustrative_ml.home)+" · v12: "+pct(scenario.markets.illustrative_ml.home)+(inRange(shadow?.markets?.illustrative_ml?.home)?" · sin regularizar: "+pct(shadow.markets.illustrative_ml.home):"")));
   for(const [goalie,component] of [[scenario.home_goalie,reliable.away_components],[scenario.away_goalie,reliable.home_components]]){
    if(!component)continue;
    details.append(make("p",goalie.name+" · "+(goalie.strength_season_658?.reconciled_games??"—")+" partidos de temporada reconciliados"));
    for(const phase of ["PP","SH"]){
     for(const row of component[phase]?.states||[]){
      details.append(make("small",row.state+" · "+row.recent_shots+" tiros recientes + "+row.older_shots+" anteriores · SV% ajustado "+pct(row.candidate_save_pct)+" · peso de los datos "+pct(row.data_weight)));
     }
    }
   }
   details.append(make("small","Prior de 40 tiros; exposición anterior ponderada al 50%. Parámetros experimentales, no calibrados. Base y v12 sin cambios."));
   card.append(details);
  }
  const m=scenario.markets,none=Math.max(0,1-m.first_to_three_goal_lead.home-m.first_to_three_goal_lead.away),grid=make("div",undefined,"nhl-joint-market-grid");
  const rows=[["Ganador ilustrativo",game.home+" "+pct(m.illustrative_ml.home),game.away+" "+pct(m.illustrative_ml.away)],["Tiempo regular",game.home+" "+pct(m.regulation.home),"Empate "+pct(m.regulation.draw)+" · "+game.away+" "+pct(m.regulation.away)],["Alcanza ventaja de +3",game.home+" "+pct(m.three_goal_lead.home),game.away+" "+pct(m.three_goal_lead.away)],["Primero en +3",game.home+" "+pct(m.first_to_three_goal_lead.home),game.away+" "+pct(m.first_to_three_goal_lead.away)+" · Ninguno "+pct(none)]];
  if(m.strong_win_regulation)rows.push(["FUERTE · gana por 2+ (60 min)",game.home+" "+pct(m.strong_win_regulation.home),game.away+" "+pct(m.strong_win_regulation.away)]);
  if(m.double_chance_regulation)rows.push(["DUAL · gana o empata (60 min)",game.home+" 1X "+pct(m.double_chance_regulation.home),game.away+" X2 "+pct(m.double_chance_regulation.away)]);
  if(m.comeback_after_two_goal_deficit)rows.push(["Remontada: cae por 2 y gana",game.home+" "+pct(m.comeback_after_two_goal_deficit.home),game.away+" "+pct(m.comeback_after_two_goal_deficit.away)]);
  rows.forEach(row=>{const item=make("div",undefined,"nhl-joint-market");item.append(make("strong",row[0]),make("span",row[1]),make("span",row[2]));grid.append(item);});card.append(grid);
  if(m.comeback_after_two_goal_deficit)card.append(make("p","Cuenta si el equipo queda dos goles abajo en algún momento y aun así gana; el empate al final del tiempo regular se divide 50/50 para la prórroga del ML ilustrativo.","nhl-joint-footnote"));
  const context=scenario.division_rivalry;
  if(context){
   const details=make("details",undefined,"nhl-joint-context");
   const delta=context.applied_goal_differential_delta??context.expected_goal_differential_delta??0;
   const signed=typeof delta==="number"?(delta>0?"+":"")+delta.toFixed(2).replace(".",",")+" goles":"—";
   const status=context.applied_to_percentages?"Ajuste aplicado · "+signed+" al diferencial esperado":
    context.status==="insufficient_history"?"Sin ajuste · muestra histórica insuficiente":
    context.status==="context_only"?"Contexto divisional; sin señal histórica aplicable":"Sin cambio direccional histórico";
   details.append(make("summary","División y rivalidad · "+status));
   const evidence=context.evidence||{};
   for(const code of [game.home,game.away]){
    const row=evidence[code];
    if(row&&typeof row==="object")details.append(make("p",code+" · "+(row.division_games??0)+" partidos divisionales · "+(row.other_games??0)+" contra otras divisiones"));
   }
   if(Number.isFinite(evidence.head_to_head_games))details.append(make("p","Enfrentamientos directos previos: "+evidence.head_to_head_games));
   if(context.source&&context.source.latest_label_date)details.append(make("p","Historial oficial disponible hasta: "+context.source.latest_label_date));
   details.append(make("small","Solo resultados en tiempo regular anteriores a la fecha del partido · ajuste experimental, sin calibración."));
   card.append(details);
  }
  const props=scenario.player_probabilities||{};
  addPlayerProbabilities(card,game.home,props[game.home]);
  addPlayerProbabilities(card,game.away,props[game.away]);
  return card;
 }
 const compareRoot=make("section",undefined,"panel nhl-joint-panel");
 compareRoot.id="nhl-champion-challenger";
 compareRoot.setAttribute("aria-label","Seguimiento de modelo base versus experimental");
 root.before(compareRoot);
 let comparisonFeed=null,comparisonError=null;
 function renderComparison(){
  compareRoot.replaceChildren(make("h3","Base vs experimental · seguimiento diario"));
  const c=comparisonFeed?.champion_challenger;
  if(!c||c.model_version!=="nhl-challenger-2026-27.1-v1"||c.odds_used!==false||c.official!==false){
   compareRoot.append(make("p",comparisonError?"No se pudo cargar el seguimiento: "+comparisonError:"Pendiente de la primera captura del challenger 2026–27.1.","daily-source"));return;
  }
  const selected=dateInput?.value||comparisonFeed.current_capture?.date;
  const daily=c.daily?.[selected],all=c.comparison;
  const fmt=v=>finite(v)?v.toFixed(4).replace(".",","):"—";
  compareRoot.append(make("p","Base #206 y Challenger 2026–27.1 originales · candidatos calibrados separados · primera captura pregame por partido, sin cuotas.","nhl-joint-note"));
  compareRoot.append(make("p","Acumulado: "+c.frozen+" partidos congelados · "+c.settled+" resueltos · "+all.n+" comparables · "+(c.coverage?.challenger_664||0)+" con challenger.","daily-source"));
  const summary=make("article",undefined,"nhl-joint-scenario");
  for(const [market,label] of [["ml","ML"],["rt","RT"]]){
   const m=all.metrics?.[market];
   summary.append(make("p",label+" originales · Brier base "+fmt(m?.baseline?.brier)+" / experimental "+fmt(m?.candidate?.brier)+" · Log Loss base "+fmt(m?.baseline?.log_loss)+" / experimental "+fmt(m?.candidate?.log_loss)));
  }
  summary.append(make("small",all.verdict==="eligible_for_manual_review"?"Elegible para revisión manual; sin promoción automática.":all.verdict==="do_not_promote"?"No promover: el gate no se superó.":"Evidencia todavía insuficiente; ambos modelos siguen separados."));
  compareRoot.append(summary);
  const four=c.four_way;
  const names=[["public_206","Base original"],["public_206_calibrated","Base calibrado"],["challenger_664","Experimental original"],["challenger_664_calibrated","Experimental calibrado"]];
  if(four){
   const box=make("article",undefined,"nhl-joint-scenario");
   box.append(make("h5","Cuatro modelos · misma cohorte de evaluación"));
   box.append(make("p","Calibración conjunta ML/RT, mínimo 100 resultados previos observados por modelo. "+four.common_n+" partidos resueltos con las cuatro predicciones. No se modifica el pronóstico original.","nhl-joint-footnote"));
   for(const [name,label] of names){
    const values=four.common?.[name];
    box.append(make("p",label+" · cobertura "+(four.coverage?.[name]||0)+" · ML Brier "+fmt(values?.ml?.brier)+" / LL "+fmt(values?.ml?.log_loss)+" · RT Brier "+fmt(values?.rt?.brier)+" / LL "+fmt(values?.rt?.log_loss)));
   }
   for(const [raw,cal,label] of [["public_206","public_206_calibrated","Base"],["challenger_664","challenger_664_calibrated","Experimental"]]){
    const pair=four.pairs?.[raw+"__vs__"+cal];
    box.append(make("small",label+" · "+(pair?.n||0)+" comparables raw/cal · Δ Brier ML "+fmt(pair?.metrics?.ml?.brier?.delta)+" · Δ Brier RT "+fmt(pair?.metrics?.rt?.brier?.delta)));
   }
   compareRoot.append(box);
  }
  if(!daily){compareRoot.append(make("p","Sin primera captura congelada para "+(selected||"esta fecha")+".","daily-empty"));return;}
  compareRoot.append(make("p",selected+" · "+daily.baseline_available+"/"+daily.frozen+" base · "+daily.challenger_available+"/"+daily.frozen+" experimental · "+daily.paired_settled+" comparables con resultado.","daily-source"));
  for(const [market,label] of [["ml","ML"],["rt","RT"]]){
   const b=daily.paired_base?.[market],x=daily.paired_challenger?.[market];
   compareRoot.append(make("p",label+" del día · Brier "+fmt(b?.brier)+" / "+fmt(x?.brier)+" · Log Loss "+fmt(b?.log_loss)+" / "+fmt(x?.log_loss),"nhl-joint-footnote"));
  }
  if(daily.four_common){
   compareRoot.append(make("p","Cuatro modelos del día · "+daily.four_common_n+" partidos comparables","daily-source"));
   for(const [name,label] of names){
    const v=daily.four_common[name];
    compareRoot.append(make("p",label+" · ML Brier "+fmt(v?.ml?.brier)+" / LL "+fmt(v?.ml?.log_loss)+" · RT Brier "+fmt(v?.rt?.brier)+" / LL "+fmt(v?.rt?.log_loss),"nhl-joint-footnote"));
   }
  }
  for(const g of c.recent_games?.[selected]||[]){
   const card=make("article",undefined,"nhl-joint-scenario");
   card.append(make("h5",g.away+" @ "+g.home));
   for(const [key,label] of [["baseline","Base original #206"],["baseline_calibrated","Base calibrado"],["challenger","Experimental 2026–27.1 original"],["challenger_calibrated","Experimental 2026–27.1 calibrado"]]){
    const p=g[key];
    card.append(make("p",p?label+" · ML "+g.home+" "+pct(p.ml.home)+" / "+g.away+" "+pct(p.ml.away)+" · RT "+pct(p.rt.home)+" / empate "+pct(p.rt.draw)+" / "+pct(p.rt.away):label+" · no disponible","nhl-joint-footnote"));
   }
   for(const [name,label] of [["public_206_calibrated","Base calibrado"],["challenger_664_calibrated","Experimental calibrado"]]){
    const fit=g.calibration?.[name],missing=g.calibration_missing?.[name];
    if(fit)card.append(make("small",label+" · "+fit.training_n+"/"+fit.minimum_prior_results+" previos"+(missing==="raw_model_unavailable"?" · original no disponible":fit.status==="fitted_research"?" · T="+fit.temperature:" · calentamiento; sin pronóstico calibrado")));
   }
   if(g.challenger_missing)card.append(make("small",g.challenger_missing==="unknown_or_invalid_scenario_weights"?"Sin pesos completos de arqueros; no se imputan.":"Faltan componentes requeridos para el challenger."));
   card.append(make("p",g.result?"Final: "+g.home+" "+g.result.home_score+" – "+g.result.away_score+" "+g.away+" ("+g.result.stage+")":"Resultado oficial pendiente","nhl-joint-footnote"));
   compareRoot.append(card);
  }
 }
 fetch("./data/nhl-integrated-validation-latest.json",{cache:"no-store"}).then(r=>{if(!r.ok)throw new Error("HTTP "+r.status);return r.json();}).then(data=>{comparisonFeed=data;renderComparison();}).catch(e=>{comparisonError=e.message;renderComparison();});
 function renderView(){
  root.hidden=false;root.style.display="";
  root.replaceChildren(make("h3","Modelo integrado NHL · escenarios y controles de ablación"));root.dataset.publishedDate=feed?.date||"";const meta=make("div",undefined,"nhl-joint-meta");meta.append(make("span","Experimental · no calibrado","nhl-experimental-badge"));root.append(meta);
  root.append(make("p","Los goles proyectados por jugador alimentan los goles esperados y las probabilidades del partido. Las asistencias completan G+A=Puntos y generan probabilidades individuales de gol, asistencia y puntos por escenario de arquero. Es experimental, no calibrado ni reemplaza el baseline oficial de PULSO.","nhl-joint-note"));
  const status=make("p","Consultando última ejecución…","daily-source");root.append(status);
  if(!feed){status.textContent=error?"No se pudo cargar el modelo integrado: "+error:"El primer escenario aparecerá después de la próxima ejecución diaria.";return;}
  if(!validate(feed)){status.textContent="La publicación integrada no superó la validación. No se muestran sus probabilidades.";return;}
  if(!feed.date){status.textContent="Aún no hay una ejecución diaria publicada.";return;}
  const date=dateInput&&dateInput.value||feed.date;
  const lineupPending=feed.blocked_games.filter(g=>g.category==="lineup_not_confirmed").length;
  const otherPending=feed.blocked_games.length-lineupPending;
  status.textContent="Última captura: "+feed.date+" · "+feed.games.length+" partidos con escenarios integrados · "+lineupPending+" alineaciones por confirmar · "+otherPending+" pendientes por otros datos · publicada "+new Date(feed.published_at_utc).toLocaleString("es-CL",{timeZone:"America/Santiago",dateStyle:"short",timeStyle:"short"})+" (Chile)";
  if(date!==feed.date){root.append(make("p","No hay escenarios publicados para "+date+". La última captura es del "+feed.date+". No mostramos datos de otra fecha.","daily-empty"));return;}
  if(!feed.games.length&&!feed.blocked_games.length)root.append(make("p","La captura no encontró partidos elegibles para esta fecha.","daily-empty"));
  feed.games.forEach(game=>{const selection=scenarioSelection(game),visibleScenarios=selection.scenarios;const match=make("section",undefined,"nhl-joint-game");match.dataset.gameId=String(game.game_id);match.append(make("h4",game.away+" @ "+game.home));match.append(make("p",new Date(game.start_utc).toLocaleString("es-CL",{timeZone:"America/Santiago",dateStyle:"medium",timeStyle:"short"})+" · "+visibleScenarios.length+" escenarios mostrados"+(selection.confirmedSides?" · titularidad confirmada aplicada":" · candidatos por confirmar"),"nhl-joint-kicker"));const coverage=game.lineup_coverage||{};for(const team of [game.home,game.away]){const source=(game.lineup_sources||{})[team];if(source&&source.provider)match.append(make("p",team+" · Alineación "+(source.certainty==="experimental_estimate"?"estimación experimental de personal; no son líneas confirmadas":source.lineup_status==="editorial_projection_not_confirmed"||source.certainty==="projected"?"proyectada por NHL.com, no confirmada":"observada por "+source.provider),"nhl-joint-footnote"));}const aggregateTeams=[game.home,game.away].filter(team=>coverage[team]?.mode==="team_aggregate_fallback");if(game.forecast_basis==="team_aggregate_fallback"&&aggregateTeams.length===0)aggregateTeams.push(game.home,game.away);if(aggregateTeams.length){const reasons=aggregateTeams.flatMap(team=>coverage[team]?.fallback_reasons||[]);const unique=[...new Set(reasons)];const rosterImpact=game.lineup_impact||{};const availabilityApplied=aggregateTeams.some(team=>rosterImpact[team]?.availability?.applied===true);const modeledTeams=[game.home,game.away].filter(team=>!aggregateTeams.includes(team));const warning=aggregateTeams.length===2?"⚠ Ambos equipos usan tasas agregadas; no hay jugadores individuales en el cálculo.": "⚠ "+aggregateTeams.join(", ")+" usa baseline agregado. "+modeledTeams.join(", ")+" sí aporta sus patinadores identificados y probabilidades individuales.";match.append(make("p",availabilityApplied?warning+" Bajas OUT/IR cuantificadas donde se pudieron reconciliar.":warning,"nhl-joint-footnote"));if(unique.length){const details=make("details",undefined,"nhl-joint-blocked");details.append(make("summary","Fuentes y ajustes omitidos"));unique.forEach(reason=>details.append(make("p",reason)));match.append(details);}}const partialTeams=[game.home,game.away].filter(team=>coverage[team]&&coverage[team].partial&&coverage[team].mode!=="team_aggregate_fallback");if(partialTeams.length){const counts=partialTeams.map(team=>team+" "+(coverage[team].modeled_skaters||0)+"/"+(coverage[team].expected_skaters||18)).join(" · ");match.append(make("p","⚠ Alineación parcial · "+counts+" identificados; el resto queda en baseline de equipo y no se infieren titulares.","nhl-joint-footnote"));}const derivedEv=[game.home,game.away].reduce((sum,team)=>sum+Number(coverage[team]&&coverage[team].ev_toi_derived_player_count||0),0);if(derivedEv)match.append(make("p","ℹ Minutos EV derivados del TOI oficial total menos PP y PK para "+derivedEv+" jugador"+(derivedEv===1?"":"es")+"; el origen queda auditado.","nhl-joint-footnote"));addRotowireEvidence(match,game);addRotowireDepthChart(match,game);addOpponentStyleCandidate(match,game);addRosterImpactAudit(match,game);addRotowirePPAudit(match,game);for(const team of [game.home,game.away]){const info=game.minute_distribution&&game.minute_distribution[team]&&game.minute_distribution[team].return_to_play;const returns=info&&info.players;if(Array.isArray(returns)&&returns.length){const details=make("details",undefined,"nhl-joint-return");details.append(make("summary","Retorno tras lesión · "+team+" · "+returns.length+" jugador"+(returns.length===1?"":"es")));for(const player of returns){const applied=player.status==="adjustment_applied";const change=applied?"Ajuste experimental aplicado · "+player.minutes_before.toFixed(1)+" → "+player.minutes_after.toFixed(1)+" min":player.status==="insufficient_return_history"?"Sin ajuste · muestra histórica insuficiente ("+player.historical_players+" jugadores)":player.status==="minutes_reallocation_unavailable"?"Sin ajuste · no se pudieron redistribuir minutos":"Sin ajuste · "+player.status;details.append(make("p",player.name+" · "+change+" · "+player.days_out+" días desde el reporte"));}match.append(details);}}const goalieCoverage=scenarioCoverage(game,visibleScenarios);match.append(make("p","Arqueros · "+game.home+": "+goalieCoverage.home+" · "+game.away+": "+goalieCoverage.away,"nhl-joint-footnote"));const mix=weighted(game,visibleScenarios);if(mix){const card=make("article",undefined,"nhl-joint-scenario");card.append(make("h5","Estimación combinada · titularidades históricas"));card.append(make("p",goalProjectionText(game,mix.expected_goals),"nhl-joint-goals"));const strengthText=goalStrengthText(game,mix.expected_goals_by_strength);if(strengthText)card.append(make("p",strengthText,"nhl-joint-footnote"));const edge=mix.goalie_edge_effect;if(edge){const delta=finite(edge.probability_delta_home_percentage_points)?(edge.probability_delta_home_percentage_points>0?"+":"")+edge.probability_delta_home_percentage_points.toFixed(2).replace(".",",")+" pp":"—";card.append(make("p",edge.status==="applied_experimental"?"NHL EDGE 5v5 · aplicado a goles EV · cambio ponderado del ganador experimental "+delta+" · "+edge.applied_scenarios+"/"+edge.total_scenarios+" escenarios. Solo experimental, la base queda intacta.":"NHL EDGE 5v5 · sin ajuste aplicado en los escenarios de este partido.","nhl-joint-footnote"));card.append(make("small","Las métricas de alto peligro y GAA quedan registradas para análisis; requieren tasas de tiros rivales comparables antes de entrar al cálculo."));}const m=mix.markets;card.append(make("p","Ganador ilustrativo · "+game.home+" "+pct(m.illustrative_ml.home)+" · "+game.away+" "+pct(m.illustrative_ml.away)));card.append(make("p","Tiempo regular · "+game.home+" "+pct(m.regulation.home)+" · Empate "+pct(m.regulation.draw)+" · "+game.away+" "+pct(m.regulation.away)));card.append(make("p","Alcanza ventaja de +3 · "+game.home+" "+pct(m.three_goal_lead.home)+" · "+game.away+" "+pct(m.three_goal_lead.away)));card.append(make("p","Primero en +3 · "+game.home+" "+pct(m.first_to_three_goal_lead.home)+" · "+game.away+" "+pct(m.first_to_three_goal_lead.away)));if(m.strong_win_regulation)card.append(make("p","FUERTE · gana por 2+ en 60 min · "+game.home+" "+pct(m.strong_win_regulation.home)+" · "+game.away+" "+pct(m.strong_win_regulation.away)));if(m.double_chance_regulation)card.append(make("p","DUAL · gana o empata en 60 min · local 1X "+pct(m.double_chance_regulation.home)+" · visita X2 "+pct(m.double_chance_regulation.away)));if(m.comeback_after_two_goal_deficit)card.append(make("p","Remontada: cae por 2 y gana · "+game.home+" "+pct(m.comeback_after_two_goal_deficit.home)+" · "+game.away+" "+pct(m.comeback_after_two_goal_deficit.away)));const weightedPp=weightedPPImpactText(game,visibleScenarios);if(weightedPp)card.append(make("p",weightedPp,"nhl-joint-footnote"));const weightedRest=mix.schedule_rest_effect;if(weightedRest&&weightedRest.status==="applied_experimental"){const delta=weightedRest.probability_delta_home_percentage_points;card.append(make("p","Descanso · ganador experimental "+(delta>0?"+":"")+delta.toFixed(2).replace(".",",")+" pp vs escenario sin descanso · sin validar","nhl-joint-footnote"));}match.append(card);}else{match.append(make("p","Sin estimación combinada: faltan ponderaciones válidas de titularidad. Los escenarios individuales son condicionales; un candidato único no equivale a titular confirmado.","nhl-joint-footnote"));}match.append(goalInputAudit(game));if(visibleScenarios.length)visibleScenarios.forEach((s,i)=>match.append(addScenario(game,s,i)));else match.append(make("p","No hay escenarios compatibles con los porteros confirmados en esta captura.","nhl-joint-footnote"));root.append(match);});
  if(feed.blocked_games.length){
   const pending=feed.blocked_games.filter(g=>g.category==="lineup_not_confirmed");
   if(pending.length){
    const details=make("details",undefined,"nhl-joint-blocked");details.append(make("summary",pending.length+" partidos: alineación aún no confirmada"));
    pending.forEach(g=>details.append(make("p",g.away+" @ "+g.home+" · Alineación aún no confirmada.")));
    root.append(details,make("p","El baseline de PULSO permanece vigente. El ajuste por líneas se incorpora cuando exista una proyección confirmada.","nhl-joint-footnote"));
   }
   const other=feed.blocked_games.filter(g=>g.category!=="lineup_not_confirmed");
   if(other.length){const details=make("details",undefined,"nhl-joint-blocked");details.append(make("summary",other.length+" escenarios integrados pendientes por otras fuentes"));other.forEach(g=>details.append(make("p",g.away+" @ "+g.home+" · "+g.reason)));root.append(details);}
  }
  root.append(make("p","La estimación combinada usa la proporción de partidos iniciados por cada candidato en la temporada actual. Solo aparece si el historial de candidatos cubre todos los partidos previos del equipo. Es una frecuencia descriptiva sin calibración; el modelo sigue siendo experimental y no oficial.","nhl-joint-footnote"));
 }
 function render(){renderView();renderComparison();doc.dispatchEvent(new CustomEvent("pulso:nhl-joint-rendered"));}
 doc.addEventListener("pulso:date-change",render);if(dateInput)dateInput.addEventListener("change",render);render();
 fetch("./data/nhl-rotowire-pregame-latest.json",{cache:"no-store"}).then(r=>{if(!r.ok)throw new Error("HTTP "+r.status);return r.json();}).then(data=>{if(data&&data.kind==="nhl_rotowire_reconciled_pregame_v475"&&data.official===false&&data.probabilities_modified===false)rotowireFeed=data;render();}).catch(()=>{rotowireFeed=null;});
 integratedApi.ready=fetch("./data/nhl-joint-model-latest.json",{cache:"no-store"}).then(r=>{if(!r.ok)throw new Error("HTTP "+r.status);return r.json();}).then(data=>{if(!validate(data))throw new Error("formato no válido");feed=data;error=null;render();return data;}).catch(e=>{error=e.message;render();return null;});
})(typeof window!=="undefined"?window:globalThis);

