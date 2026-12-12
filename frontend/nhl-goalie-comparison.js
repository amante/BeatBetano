(function(scope){
 'use strict';
 const finite=x=>typeof x==='number'&&Number.isFinite(x);
 function select(data,slate,game){
  if(data?.kind!=='nhl_goalie_ml_comparison_v1'||data.market!=='ml'||data.official!==false||data.published_baseline_replaced!==false||!Array.isArray(data.games))return null;
  if(!slate.run_id||String(slate.run_id)!==String(data.run_id)||slate.date!==data.date)return null;
  const matches=data.games.filter(r=>String(r.game_id)===String(game.game_id)&&r.home===game.home&&r.away===game.away&&r.start_utc===game.start_utc);
  if(matches.length!==1)return null;
  const row=matches[0];
  if(!finite(row.baseline_p_home)||Math.abs(row.baseline_p_home-game.ml.home)>1e-12)return null;
  if(row.status==='goalie_model_not_executed'){
   if(!Array.isArray(row.reasons)||!row.reasons.length||row.reasons.some(x=>typeof x!=='string')||['candidate_p_home','candidate_p_away','recalibration_p_home','delta_vs_baseline_pp','delta_vs_recalibration_pp'].some(k=>row[k]!==null))return null;
   return row;
  }
  if(row.status==='experimental_goalie_scenarios_executed'){
   if(row.scenario_only!==true||!row.model_sha256||!row.scenario_history_sha256||!row.scenario_inputs_sha256||!row.baseline_forecast_sha256||!Array.isArray(row.pairings)||!row.pairings.some(p=>p.status==='experimental_goalie_ml_executed')||['candidate_p_home','candidate_p_away','recalibration_p_home','delta_vs_baseline_pp','delta_vs_recalibration_pp'].some(k=>row[k]!==null))return null;
   if(!Number.isFinite(Date.parse(row.computed_at_utc))||!Number.isFinite(Date.parse(row.baseline_as_of_utc))||Date.parse(row.baseline_as_of_utc)>Date.parse(row.computed_at_utc)||Date.parse(row.computed_at_utc)>=Date.parse(row.start_utc))return null;
   const chosen=row.selected_confirmed_pairing;
   if(chosen){
    if(chosen.status!=='experimental_goalie_ml_executed'||chosen.selection_source!=='RotoWire'||chosen.selection_status!=='both_goalies_reported_confirmed'||chosen.independent_confirmation!==false)return null;
    if(['home_goalie','away_goalie'].some(k=>chosen[k]?.source!=='RotoWire'||String(chosen[k]?.provider_status||chosen[k]?.status||'').toUpperCase()!=='CONFIRMED'))return null;
    if(['candidate_p_home','candidate_p_away','recalibration_p_home'].some(k=>!finite(chosen[k])||chosen[k]<0||chosen[k]>1)||Math.abs(chosen.candidate_p_home+chosen.candidate_p_away-1)>1e-6)return null;
    if(!finite(chosen.delta_vs_baseline_pp)||Math.abs(chosen.delta_vs_baseline_pp-100*(chosen.candidate_p_home-row.baseline_p_home))>1e-6)return null;
    if(!finite(chosen.delta_vs_recalibration_pp)||Math.abs(chosen.delta_vs_recalibration_pp-100*(chosen.candidate_p_home-chosen.recalibration_p_home))>1e-6)return null;
    if(!row.pairings.some(p=>p.status==='experimental_goalie_ml_executed'&&p.home_goalie?.player_id===chosen.home_goalie.player_id&&p.away_goalie?.player_id===chosen.away_goalie.player_id&&Math.abs(p.candidate_p_home-chosen.candidate_p_home)<1e-12))return null;
   }
   return row;
  }
  if(row.status!=='experimental_goalie_ml_executed'||!row.model_sha256||!row.evidence_sha256||!row.baseline_forecast_sha256)return null;
  if(!Number.isFinite(Date.parse(row.computed_at_utc))||!Number.isFinite(Date.parse(row.baseline_as_of_utc))||!Number.isFinite(Date.parse(row.feature_as_of_utc))||Date.parse(row.feature_as_of_utc)>Date.parse(row.baseline_as_of_utc)||Date.parse(row.baseline_as_of_utc)>Date.parse(row.computed_at_utc)||Date.parse(row.computed_at_utc)>=Date.parse(row.start_utc))return null;
  if(['candidate_p_home','candidate_p_away','recalibration_p_home'].some(k=>!finite(row[k])||row[k]<0||row[k]>1))return null;
  if(Math.abs(row.candidate_p_home+row.candidate_p_away-1)>1e-6)return null;
  if(!finite(row.delta_vs_baseline_pp)||Math.abs(row.delta_vs_baseline_pp-100*(row.candidate_p_home-row.baseline_p_home))>1e-6)return null;
  if(!finite(row.delta_vs_recalibration_pp)||Math.abs(row.delta_vs_recalibration_pp-100*(row.candidate_p_home-row.recalibration_p_home))>1e-6)return null;
  return row;
 }
 function pairings(row){
  if(!Array.isArray(row?.pairings)||row.scenario_count!==row.pairings.length)return [];
  const seen=new Set(),home=new Set(),away=new Set();
  for(const p of row.pairings){
   if(['home_goalie','away_goalie'].some(k=>!Number.isInteger(p[k]?.player_id)||p[k].player_id<=0||typeof p[k].name!=='string'||!p[k].name))return [];
   const key=p.home_goalie.player_id+':'+p.away_goalie.player_id;
   if(seen.has(key)||p.home_goalie.player_id===p.away_goalie.player_id)return [];
   seen.add(key);home.add(p.home_goalie.player_id);away.add(p.away_goalie.player_id);
   if(p.status==='goalie_model_not_executed'){
    if(!Array.isArray(p.reasons)||!p.reasons.length||p.reasons.some(x=>typeof x!=='string')||['candidate_p_home','candidate_p_away','recalibration_p_home','delta_vs_baseline_pp','delta_vs_recalibration_pp'].some(k=>p[k]!==null))return [];
   }else if(p.status==='experimental_goalie_ml_executed'){
    if(!row.model_sha256||!row.scenario_history_sha256||!row.scenario_inputs_sha256||!row.baseline_forecast_sha256)return [];
    if(!Number.isFinite(Date.parse(row.baseline_as_of_utc))||!Number.isFinite(Date.parse(row.computed_at_utc))||Date.parse(row.baseline_as_of_utc)>Date.parse(row.computed_at_utc)||Date.parse(row.computed_at_utc)>=Date.parse(row.start_utc))return [];
    if(['candidate_p_home','candidate_p_away','recalibration_p_home'].some(k=>!finite(p[k])||p[k]<0||p[k]>1)||Math.abs(p.candidate_p_home+p.candidate_p_away-1)>1e-6)return [];
    if(!finite(p.delta_vs_baseline_pp)||Math.abs(p.delta_vs_baseline_pp-100*(p.candidate_p_home-row.baseline_p_home))>1e-6||!finite(p.delta_vs_recalibration_pp)||Math.abs(p.delta_vs_recalibration_pp-100*(p.candidate_p_home-p.recalibration_p_home))>1e-6)return [];
   }else return [];
  }
  return seen.size===home.size*away.size?row.pairings:[];
 }
 function reasons(row){
  if(!row)return ['No hay una comparación verificada para esta emisión.'];
  const messages=[];
  for(const reason of row.reasons||[]){
   const value=reason==='model_failed_incremental_evaluation'?'El candidato evaluado no mejoró al modelo base y no se aplica.':reason==='missing_fitted_model'?'Falta un modelo ajustado compatible con los datos actuales.':
    reason.startsWith('invalid_or_incompatible_model')?'El modelo disponible no cumple el contrato de variables.':
    reason==='missing_provider_confirmed_goalie_identity'?'Falta un arquero identificado y confirmado por el proveedor.':
    reason==='missing_prior_goalie_history'?'Falta historial previo del arquero.':
    reason==='fixture_already_started'?'El encuentro ya había comenzado al intentar el cálculo.':
    reason==='model_unavailable_at_baseline_issuance'?'El modelo todavía no estaba disponible al emitir el baseline.':
    'Falta evidencia verificada de esta emisión.';
   if(!messages.includes(value))messages.push(value);
  }
  return messages;
 }
 function goalieStatusLabel(goalie){
  const status=String(goalie?.provider_status||goalie?.status||'').toUpperCase();
  return ({CONFIRMED:'confirmado',LIKELY:'probable',EXPECTED:'esperado',PROBABLE:'probable',PROJECTED:'proyectado'}[status]||'sin confirmar');
 }
 function displayPairing(row){
  const pairs=pairings(row).filter(pair=>pair.status==='experimental_goalie_ml_executed');
  if(!pairs.length)return null;
  const selected=row?.selected_confirmed_pairing;
  if(selected)return pairs.find(pair=>pair.home_goalie.player_id===selected.home_goalie.player_id&&pair.away_goalie.player_id===selected.away_goalie.player_id)||null;
  const sourceScore=goalie=>goalie.source==='RotoWire'?0:100;
  const statusScore=goalie=>({CONFIRMED:0,LIKELY:1,EXPECTED:2,PROBABLE:3,PROJECTED:4}[String(goalie.provider_status||goalie.status||'').toUpperCase()]??10);
  return pairs.slice().sort((a,b)=>(sourceScore(a.home_goalie)+sourceScore(a.away_goalie)+statusScore(a.home_goalie)+statusScore(a.away_goalie))-(sourceScore(b.home_goalie)+sourceScore(b.away_goalie)+statusScore(b.home_goalie)+statusScore(b.away_goalie)))[0];
 }
 function mainLines(row){
  const pair=displayPairing(row);if(!pair)return [];
  return [
   {team:row.away,side:'away',goalie:pair.away_goalie,opponentGoalie:pair.home_goalie,probability:pair.candidate_p_away,baseProbability:1-row.baseline_p_home},
   {team:row.home,side:'home',goalie:pair.home_goalie,opponentGoalie:pair.away_goalie,probability:pair.candidate_p_home,baseProbability:row.baseline_p_home}
  ].filter(line=>finite(line.probability)&&line.probability>=0&&line.probability<=1&&finite(line.baseProbability)&&line.baseProbability>=0&&line.baseProbability<=1&&line.goalie?.name);
 }
 const api={select,reasons,pairings,displayPairing,mainLines};
 if(typeof module!=='undefined')module.exports=api;
 if(typeof document==='undefined')return;
 let data=null,teamExperimentalData=null;
 api.ready=fetch('./data/nhl-goalie-comparison-latest.json',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error();return r.json();}).then(value=>{data=value;renderMainGoalieLines();}).catch(()=>{});
 fetch('./data/nhl-shadow/latest.json',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error();return r.json();}).then(value=>{if(value?.kind==='prospective_challenger_shadow'&&Array.isArray(value.games))teamExperimentalData=value;renderMainGoalieLines();}).catch(()=>{});
 const make=(tag,text,cls)=>{const el=document.createElement(tag);if(text!==undefined)el.textContent=text;if(cls)el.className=cls;return el;};
 const pct=x=>(100*x).toFixed(1).replace('.',',')+'%';
 const pp=x=>(x>0?'+':'')+x.toFixed(2).replace('.',',')+' pp';
 function renderMainGoalieLines(){
  if(typeof document.getElementById!=='function'||!data)return;
  const selected=document.getElementById('daily-date')?.value,root=document.getElementById('daily-results');
  if(!selected||!root?.querySelectorAll)return;
  for(const rowElement of root.querySelectorAll('.daily-match[data-nhl-id]')){
   const id=String(rowElement.dataset.nhlId||'').replace(/^nhl[-_:]/,'');
   const game=data.date===selected?data.games?.find(item=>String(item.game_id||'').replace(/^nhl[-_:]/,'')===id):null;
   const lines=game?mainLines(game):[];
   const teamForecast=game&&teamExperimentalData?.kind==='prospective_challenger_shadow'?teamExperimentalData.games.find(candidate=>String(candidate.game_id||'').replace(/^nhl[-_:]/,'')===id&&candidate.home===game.home&&candidate.away===game.away&&candidate.start_utc===game.start_utc&&candidate.status==='shadow_prediction'):null;
   if(lines.length!==2){
    rowElement.querySelector(':scope > .nhl-goalie-main-pair')?.remove();
    rowElement.classList.remove('has-nhl-goalie-main-probabilities');
    rowElement.dataset.nhlGoaliePairLine='';
    continue;
   }
   const signature=lines.map(line=>[line.side,line.goalie.player_id,line.goalie.name,goalieStatusLabel(line.goalie),line.probability,line.baseProbability].join(':')).join('|')+'|teams:'+String(teamForecast?.p_home_ml??'')+':'+String(teamForecast?.p_away_ml??'')+':'+String(teamForecast?.model_version??'');
   rowElement.classList.add('has-nhl-goalie-main-probabilities');
   if(rowElement.dataset.nhlGoaliePairLine===signature&&rowElement.querySelector(':scope > .nhl-goalie-main-pair'))continue;
   rowElement.querySelector(':scope > .nhl-goalie-main-pair')?.remove();
   rowElement.dataset.nhlGoaliePairLine=signature;
   const group=make('div',undefined,'nhl-goalie-main-pair');
   const addRow=(label,field,kind)=>{
    const row=make('div',undefined,'nhl-goalie-probability-row is-'+kind);
    row.append(make('strong',label,'nhl-goalie-probability-row__label'));
    for(const [index,line] of lines.entries()){
     if(index)row.append(make('span','|','nhl-goalie-main-pair__divider'));
     const item=make('span',undefined,'nhl-goalie-probability-item');
     const value=line[field];
     item.append(make('strong',pct(value)),make('span',line.team+' — '+line.goalie.name+(kind==='experimental'?' · '+goalieStatusLabel(line.goalie):'')));
     item.setAttribute('aria-label',label+' '+line.team+' '+pct(value)+' con '+line.goalie.name);
     if(kind==='base')item.title='Probabilidad Base; no está condicionada por el arquero. El nombre solo identifica al arquero del escenario.';
     else item.title='Probabilidad experimental condicional a la pareja '+line.goalie.name+' y '+line.opponentGoalie.name+'.';
     row.append(item);
    }
    group.append(row);
   };
   addRow('BASE','baseProbability','base');
   const teamRow=make('div',undefined,'nhl-goalie-probability-row is-teams');
   const teamEvidence=Array.isArray(teamForecast?.evidence)?teamForecast.evidence:[];
   const historyAge=teamEvidence.reduce((age,item)=>Number.isFinite(item?.age_days)?Math.max(age,item.age_days):age,0);
   teamRow.append(make('strong','EXP. EQUIPOS'+(historyAge>14?' · '+historyAge+' d':''),'nhl-goalie-probability-row__label'));
   if(teamForecast){
    for(const [index,line] of lines.entries()){
     if(index)teamRow.append(make('span','|','nhl-goalie-main-pair__divider'));
     const value=line.side==='home'?teamForecast.p_home_ml:teamForecast.p_away_ml;
     const item=make('span',undefined,'nhl-goalie-probability-item');
     item.append(make('strong',finite(value)?pct(value):'—'),make('span',line.team));
     const version=teamForecast.model_version||'challenger de equipos';
     const evidence=teamEvidence.find(entry=>entry.team===(line.side==='home'?teamForecast.home:teamForecast.away));
     item.title=version+(evidence?.history_last_date?' · historial hasta '+evidence.history_last_date+(Number.isFinite(evidence.age_days)?' · '+evidence.age_days+' días de antigüedad':''):'');
     teamRow.append(item);
    }
   }else{
    const missing=make('span','Sin pronóstico experimental de equipos en esta corrida.','nhl-goalie-probability-unavailable');
    teamRow.append(missing);
   }
   group.append(teamRow);
   addRow('EXP. ARQUEROS','probability','experimental');
   group.append(make('p','Exp. equipos y Exp. arqueros son modelos independientes; no se promedian y pueden diferir.','nhl-goalie-probability-note'));
   rowElement.append(group);
  }
 }
 document.addEventListener?.('pulso:date-change',renderMainGoalieLines);
 document.getElementById?.('daily-date')?.addEventListener?.('change',renderMainGoalieLines);
 const calendarRoot=document.getElementById?.('daily-results');
 if(calendarRoot&&typeof MutationObserver!=='undefined'&&calendarRoot.querySelectorAll){
  new MutationObserver(renderMainGoalieLines).observe(calendarRoot,{childList:true,subtree:true});
 }
 const goalieQuality=(pair,goalie)=>{
  const row=(pair.goalie_quality||[]).find(x=>x.player_id===goalie.player_id);
  return row&&finite(row.season_save_pct)?'SV% temporada '+pct(row.season_save_pct)+' · '+row.games+' PJ · '+row.shots_against+' tiros':'Historial de rendimiento no disponible';
 };
 function goalieLabel(goalie){
  const status=String(goalie.provider_status||goalie.status||'').toUpperCase();
  const source=goalie.source==='RotoWire'?'RotoWire':goalie.source==='Daily Faceoff/NHL roster'?'Daily Faceoff':'';
  const state={CONFIRMED:'confirmado',LIKELY:'probable',EXPECTED:'esperado'}[status];
  return goalie.name+(source?' · '+source+(state?' '+state:''):'');
 }
 function appendPairings(root,row,game){
  const allPairs=pairings(row);
  const selected=row?.selected_confirmed_pairing;
  // When RotoWire reports both starters as CONFIRMED, show only that exact
  // combination. Keep the full scenario grid when there is no confirmed pair.
  const pairs=selected
   ?allPairs.filter(pair=>pair.home_goalie.player_id===selected.home_goalie.player_id&&pair.away_goalie.player_id===selected.away_goalie.player_id)
   :allPairs;
  const unresolved=Object.entries(row?.unresolved_editorial_candidates||{}).flatMap(([team,names])=>Array.isArray(names)?names.filter(n=>typeof n==='string').map(name=>team+' · '+name):[]);
  if(!pairs.length&&!unresolved.length)return;
  const section=make('details',undefined,'nhl-goalie-pairings');section.open=true;
  section.append(make('summary',selected?'Pareja confirmada por RotoWire · 1 cruce':'Arqueros potenciales · '+pairs.length+' cruces'));
  section.append(make('p',selected
   ?'RotoWire reportó CONFIRMED a ambos arqueros; se muestra solo esa combinación. El estado de la fuente no equivale a confirmación directa del club.'
   :'Cada escenario supone que juega esa pareja. No se elige un titular ni se promedian los cruces.','daily-source'));
  const grid=make('div',undefined,'nhl-goalie-pair-grid');
  for(const pair of pairs){
   const isSelected=selected&&selected.home_goalie.player_id===pair.home_goalie.player_id&&selected.away_goalie.player_id===pair.away_goalie.player_id;
   const card=make('article',undefined,'nhl-goalie-pair'+(isSelected?' nhl-goalie-pair-selected':''));
   if(isSelected)card.append(make('strong','Pareja usada para comparación experimental · RotoWire confirmó ambos'));
   for(const [team,goalie,value] of [[game.away,pair.away_goalie,pair.candidate_p_away],[game.home,pair.home_goalie,pair.candidate_p_home]]){
    const line=make('p',undefined,'nhl-goalie-pair-team');line.append(make('span',team+' · '+goalieLabel(goalie)),make('strong',finite(value)?pct(value):'Por calcular'));card.append(line);
    if(pair.status==='experimental_goalie_ml_executed')card.append(make('p',goalieQuality(pair,goalie),'daily-source'));
   }
   if(pair.status==='experimental_goalie_ml_executed')card.append(make('p','Diferencia para '+game.home+': '+pp(pair.delta_vs_baseline_pp)+' frente a la base.','daily-source'));
   else for(const message of reasons(pair))card.append(make('p',message,'daily-source'));
   grid.append(card);
  }
  section.append(grid);
  for(const name of unresolved)section.append(make('p','Candidato pendiente de identidad: '+name,'daily-source'));
  root.append(section);
 }
 function appendSelectedComparison(root,row,game){
  const chosen=row.selected_confirmed_pairing;
  if(!chosen)return false;
  root.append(make('p','Comparación experimental · pareja de arqueros reportada CONFIRMED por RotoWire','nhl-goalie-state'));
  const table=make('table',undefined,'nhl-market-table');
  const head=make('thead'),tr=make('tr');
  for(const label of ['Equipo','Predicción Base','Predicción Experimental (Con arquero)','Diferencia'])tr.append(make('th',label));
  head.append(tr);table.append(head);
  const body=make('tbody');
  for(const [team,base,candidate,delta] of [
   [game.away,1-row.baseline_p_home,chosen.candidate_p_away,-chosen.delta_vs_baseline_pp],
   [game.home,row.baseline_p_home,chosen.candidate_p_home,chosen.delta_vs_baseline_pp]
  ]){
   const line=make('tr');
   for(const [i,value] of [team,pct(base),pct(candidate),pp(delta)].entries())line.append(make(i===0?'th':'td',value));
   body.append(line);
  }
  table.append(body);const scroll=make('div',undefined,'nhl-table-scroll');scroll.append(table);root.append(scroll);
  root.append(make('p','Arquero local: '+goalieLabel(chosen.home_goalie)+' · '+goalieQuality(chosen,chosen.home_goalie),'daily-source'));
  root.append(make('p','Arquero visita: '+goalieLabel(chosen.away_goalie)+' · '+goalieQuality(chosen,chosen.away_goalie),'daily-source'));
  root.append(make('p','El challenger usa el porcentaje condicional de esta pareja y lo compara con la base congelada. Es experimental y su evaluación histórica no superó el modelo base; no se usa como predicción oficial.','daily-source'));
  return true;
 }
 api.create=(slate,game)=>{
  const row=select(data,slate,game),root=make('section',undefined,'nhl-goalie-comparison');
  root.append(make('h5','Comparación con arquero · ganador ML'));
  if(row?.status==='experimental_goalie_scenarios_executed'){
   if(!appendSelectedComparison(root,row,game)){
    root.append(make('p','Escenarios condicionales con arqueros · experimentales','nhl-goalie-state'));
    root.append(make('p','Aún no hay una pareja única con ambos arqueros reportados CONFIRMED por RotoWire; por eso no se muestra un porcentaje challenger de partido.','daily-source'));
   }
   appendPairings(root,row,game);
   return root;
  }
  if(!row||row.status!=='experimental_goalie_ml_executed'){
   root.append(make('p','Modelo con arquero no ejecutado','nhl-goalie-state'));
   for(const message of reasons(row))root.append(make('p',message,'daily-source'));
   root.append(make('p','La probabilidad de arriba usa el modelo histórico y no incorpora al arquero.','daily-source'));
   appendPairings(root,row,game);
   return root;
  }
  root.append(make('p','Candidato experimental · no reemplaza la probabilidad base','nhl-goalie-state'));
  const table=make('table',undefined,'nhl-market-table');
  const head=make('thead'),tr=make('tr');for(const label of ['Equipo','Predicción Base','Predicción Experimental (Con arquero)','Diferencia'])tr.append(make('th',label));head.append(tr);table.append(head);
  const body=make('tbody');
  for(const [team,base,candidate,delta] of [[game.away,1-row.baseline_p_home,row.candidate_p_away,-row.delta_vs_baseline_pp],[game.home,row.baseline_p_home,row.candidate_p_home,row.delta_vs_baseline_pp]]){
   const line=make('tr');for(const [i,value] of [team,pct(base),pct(candidate),pp(delta)].entries())line.append(make(i===0?'th':'td',value));body.append(line);
  }
  table.append(body);const scroll=make('div',undefined,'nhl-table-scroll');scroll.append(table);root.append(scroll);
  const detail=make('details');detail.append(make('summary','Qué incluye la diferencia'));
  detail.append(make('p','Incluye la recalibración del modelo. Frente al mismo control sin datos del arquero, la diferencia para '+game.home+' es '+pp(row.delta_vs_recalibration_pp)+'. No demuestra un efecto causal.','daily-source'));
  detail.append(make('p','Calculado: '+new Date(row.computed_at_utc).toLocaleString('es-CL',{timeZone:'America/Santiago',dateStyle:'short',timeStyle:'short'})+' · Chile. Solo ML; los mercados RT y +3 conservan su modelo.','daily-source'));
  root.append(detail);appendPairings(root,row,game);return root;
 };
 scope.PulsoNhlGoalieComparison=api;
})(typeof window==='undefined'?globalThis:window);
