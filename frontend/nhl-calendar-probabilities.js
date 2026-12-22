"use strict";
(function(){
 if(new URLSearchParams(location.search).get("sport")!=="nhl")return;
 const ROOT="./data/forecast-index.json";
 const root=document.getElementById("daily-results");
 const day=value=>new Intl.DateTimeFormat("en-CA",{timeZone:"America/New_York",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date(value));
 const key=value=>String(value||"").normalize("NFD").replace(/[\u0300-\u036f]/g,"").toLowerCase().replace(/[^a-z0-9]+/g," ").trim();
 const pct=value=>(100*value).toLocaleString("es-CL",{minimumFractionDigits:1,maximumFractionDigits:1})+" %";
 const dateLabel=value=>new Date(value).toLocaleString("es-CL",{timeZone:"America/Santiago",day:"2-digit",month:"short",hour:"2-digit",minute:"2-digit"});
 let records=null,basePredictions=null,integratedPredictions=null;
 function valid(data){
  return data&&data.kind==="progressive_forecast_index"&&Array.isArray(data.events)&&Array.isArray(data.errors)&&
   data.events.every(e=>typeof e.sport==="string"&&typeof e.event_id==="string"&&Array.isArray(e.participants)&&e.participants.length===2&&
    e.latest&&e.initial&&e.latest.probabilities&&e.initial.probabilities&&Number.isFinite(Date.parse(e.start_utc)));
 }
 function teamsIn(card){
  const summary=card.querySelector(":scope > summary");
  if(!summary)return [];
  return ["away","home"].map(side=>{
   const node=summary.querySelector(".daily-team-"+side),label=node?.querySelector(".daily-team-name")?.textContent||node?.getAttribute("aria-label")||"";
   const img=node?.querySelector("img")?.getAttribute("src")||"";
   const code=img.match(/\/([A-Z]{3})_light\.svg(?:\?|$)/)?.[1]||"";
   return {side,label,code};
  });
 }
 function matchingRecord(card,date){
  const pair=teamsIn(card);
  if(!pair.every(x=>x.label))return null;
  const events=records.events.filter(e=>e.sport==="nhl"&&day(e.start_utc)===date);
  const id=String(card.dataset.nhlId||"");
  return events.find(e=>id&&e.event_id===id)||events.find(e=>{
   const participants=e.participants.map(value=>key(value));
   return pair.every(team=>participants.includes(key(team.label))||Boolean(team.code&&e.participants.some(value=>String(value).toUpperCase()===team.code)));
  })||null;
 }
 function make(tag,text,className){
  const node=document.createElement(tag);if(text!==undefined)node.textContent=text;if(className)node.className=className;return node;
 }
 function signedPoints(value){
  if(!Number.isFinite(value))return "—";
  const sign=value>0?"+":value<0?"−":"";
  return sign+(Math.abs(value)*100).toLocaleString("es-CL",{minimumFractionDigits:1,maximumFractionDigits:1})+" p.p.";
 }
 function addRunHistory(summary,record,pair,eventParticipants){
  const history=Array.isArray(record.history)&&record.history.length?record.history:[record.latest];
  const section=make("div",undefined,"nhl-run-history");
  section.setAttribute("role","group");
  section.setAttribute("aria-label","Historial de corridas de "+pair.map(team=>team.label).join(" y "));
  section.append(make("span","Corridas del modelo · "+history.length,"nhl-run-history__heading"));
  for(let index=history.length-1;index>=0;index--){
   const run=history[index],previous=history[index-1],probabilities=run?.probabilities||{};
   const values=pair.map(team=>{
    const participantIndex=eventParticipants.findIndex(value=>key(value)===key(team.label)||Boolean(team.code&&String(value).toUpperCase()===team.code));
    const probabilityKey=participantIndex===0?"home":participantIndex===1?"away":null;
    return probabilityKey?probabilities[probabilityKey]:null;
   });
   if(!values.every(value=>Number.isFinite(value)))continue;
   const item=make("div",undefined,"nhl-run-history__item");
   const revision=Number.isInteger(run.revision)?run.revision:index+1;
   const detail=make("span",undefined,"nhl-run-history__values");
   detail.textContent="#"+revision+" · "+dateLabel(run.emitted_at_utc||run.cutoff_utc)+" · "+pair[0].label+" "+pct(values[0])+" — "+pair[1].label+" "+pct(values[1]);
   if(run.model_version)detail.title=run.model_version;
   item.append(detail);
   if(previous?.probabilities){
    const priorValues=pair.map(team=>{
     const participantIndex=eventParticipants.findIndex(value=>key(value)===key(team.label)||Boolean(team.code&&String(value).toUpperCase()===team.code));
     const probabilityKey=participantIndex===0?"home":participantIndex===1?"away":null;
     return probabilityKey?previous.probabilities[probabilityKey]:null;
    });
    if(priorValues.every(Number.isFinite)){
     const delta=make("small","Cambio vs. corrida anterior: "+pair[0].label+" "+signedPoints(values[0]-priorValues[0])+" · "+pair[1].label+" "+signedPoints(values[1]-priorValues[1]),"nhl-run-history__change");
     item.append(delta);
    }
   }else item.append(make("small","Primera corrida registrada","nhl-run-history__change"));
   section.append(item);
  }
  summary.querySelector(".nhl-run-history")?.remove();
  summary.append(section);
 }
 function gameFor(data,id,date){
  if(!data||!Array.isArray(data.games))return null;
  return data.games.find(game=>String(game.game_id||"").replace(/^nhl[-_:]/,"")===String(id||"").replace(/^nhl[-_:]/,"")&&game.start_utc&&day(game.start_utc)===date)||null;
 }
 function modelValue(team,game){
  if(team.code===game.home&&Number.isFinite(game.p_home_ml))return game.p_home_ml;
  if(team.code===game.away&&Number.isFinite(game.p_away_ml))return game.p_away_ml;
  return null;
 }
 function addModelComparison(summary,pair,id,date){
  if(!summary)return;
  const rawBase=gameFor(basePredictions,id,date);
  const home=pair.find(t=>t.side==="home")?.code,away=pair.find(t=>t.side==="away")?.code;
  const base=rawBase&&rawBase.home===home&&rawBase.away===away&&
   Date.parse(rawBase.prediction_as_of_utc)<Date.parse(rawBase.start_utc)&&
   Number.isFinite(rawBase.p_home_ml)&&Number.isFinite(rawBase.p_away_ml)&&
   Math.abs(rawBase.p_home_ml+rawBase.p_away_ml-1)<1e-5?rawBase:null;
  const experimental=window.PulsoNhlIntegratedForecast?.integratedComparison(integratedPredictions,
   {game_id:id,date,home,away,start_utc:base?.start_utc});
  for(const team of pair){
   const target=summary.querySelector(".daily-team-"+team.side);if(!target)continue;
   const baseline=base?modelValue(team,base):null;
   const range=experimental?.range[team.side];
   const conditional=experimental?.status==="conditional";
   const expValue=experimental?.probabilities?.[team.side];
   const format=x=>Math.round(x*1000)/10+"%";
   const displayed=conditional&&range?(range[0]===range[1]?format(range[0]):format(range[0])+"–"+format(range[1])):Number.isFinite(expValue)?format(expValue):"—";
   const labelBase=experimental?.modelVersion==="nhl-challenger-2026-27.1-v1"?"Exp. 2026–27.1":experimental?"Exp. anterior":"Exp. 2026–27.1";
   const label=labelBase+(conditional?(experimental?.limited?" · cond./parcial":" · cond."):experimental?.limited?" · parcial":"");
   const signature=[baseline,base?.prediction_as_of_utc,displayed,label,experimental?.runId,experimental?.capturedAt].join("|");
   if(target.dataset.nhlModelComparison===signature&&target.querySelector(":scope > .nhl-model-probabilities"))continue;
   const group=target.querySelector(":scope > .nhl-model-probabilities")||make("span",undefined,"nhl-model-probabilities");
   const badges=[];
   if(Number.isFinite(baseline)){
    const badge=make("span",undefined,"nhl-inline-model-probability is-base");
    badge.append(make("span","Base","nhl-inline-model-probability__label"),make("strong",format(baseline)));
    badge.title="Modelo Base NHL · "+(base.model_version||"")+" · captura "+dateLabel(base.prediction_as_of_utc);
    badges.push(badge);
   }
   const badge=make("span",undefined,"nhl-inline-model-probability is-experimental");
   badge.append(make("span",label,"nhl-inline-model-probability__label"),make("strong",displayed));
   const note=experimental?
    (conditional?"Rango entre escenarios de arqueros disponibles, no probabilidad incondicional (masa de titularidades incompleta).":"Estimación ponderada por titularidades históricas disponibles; no calibrada.")+
    (experimental.limited?" Integración parcial: faltan algunos datos individuales o se usa referencia agregada.":" Equipos, patinadores y arqueros.")+
    (experimental.modelVersion==="nhl-challenger-2026-27.1-v1"?" · xG, regularización por situación, rivalidad, calendario y OT integrados; pesos fijos experimentales.":" · Versión anterior.")+
    " · Arqueros considerados: "+experimental.providerNames[team.side].join(", ")+" · "+experimental.scenarioCount+" escenarios · corrida "+experimental.runId+
    " · captura "+dateLabel(experimental.capturedAt):
    "No hay escenario integrado pregame verificable en esta emisión; no se sustituye por el challenger antiguo de equipos.";
   badge.title=note;badge.setAttribute("aria-label",team.label+" "+label+" "+displayed+". "+note);
   badges.push(badge);
   group.replaceChildren(...badges);
   target.querySelectorAll(":scope > .nhl-inline-model-probability").forEach(node=>node.remove());
   if(!group.isConnected)target.append(group);
   target.dataset.nhlModelComparison=signature;
  }
 }
 function probabilityFor(team,participants,probabilities){
  const participantIndex=participants.findIndex(value=>key(value)===key(team.label)||Boolean(team.code&&String(value).toUpperCase()===team.code));
  if(participantIndex<0)return null;
  const value=probabilities?.[participantIndex===0?"home":"away"];
  return Number.isFinite(value)?value:null;
 }
 function addSummaryProbabilities(summary,record,pair,eventParticipants){
  if(!summary)return;
  const history=Array.isArray(record.history)?record.history:[];
  const previous=history.length>1?history[history.length-2]:null;
  for(const team of pair){
   const target=summary.querySelector(".daily-team-"+team.side);
   if(!target)continue;
   const current=probabilityFor(team,eventParticipants,record.latest.probabilities);
   if(!Number.isFinite(current))continue;
   const prior=previous?probabilityFor(team,eventParticipants,previous.probabilities):null;
   const delta=Number.isFinite(prior)?current-prior:null;
   const badge=make("span",undefined,"nhl-calendar-probability");
   let label="Probabilidad del modelo: "+pct(current);
   badge.append(make("strong",pct(current)));
   if(Number.isFinite(delta)&&Math.abs(delta)>=0.0005){
    const up=delta>0;
    const trend=make("span",up?"↑":"↓","nhl-probability-trend "+(up?"is-up":"is-down"));
    trend.setAttribute("aria-hidden","true");
    trend.title=(up?"Subió ":"Bajó ")+Math.abs(delta*100).toLocaleString("es-CL",{minimumFractionDigits:1,maximumFractionDigits:1})+" puntos porcentuales desde la corrida anterior";
    badge.append(trend);
    label+=" · "+trend.title;
   }
   badge.setAttribute("aria-label",label);
   target.querySelector(":scope > .nhl-calendar-probability")?.remove();
   target.append(badge);
  }
 }
 function appendRotowireEvidence(container,evidence,pair){
  if(!evidence||!Array.isArray(pair))return;
  const details=make("details",undefined,"nhl-rotowire-evidence");
  details.open=true;
  details.append(make("summary","RotoWire · alineaciones y bajas (observación)"));
  if(evidence.source?.captured_at_utc)details.append(make("p","Captura: "+dateLabel(evidence.source.captured_at_utc)));
  if(evidence.source?.url){const source=make("a","Abrir RotoWire");source.href=evidence.source.url;source.target="_blank";source.rel="noopener noreferrer";details.append(source);}
  if(evidence.status!=="observed"){
   details.append(make("p","Captura o reconciliación de identidad no disponible para este partido."));
   container.append(details);return;
  }
  for(const team of pair){
   const row=evidence.teams?.[team.code];
   if(!row)continue;
   const card=make("div",undefined,"nhl-rotowire-evidence__team");
   card.append(make("strong",team.label));
   const goalie=row.goalie;
   const goalieName=goalie?.resolved_name||goalie?.name||"Sin arquero identificado";
   const goalieStatus=goalie?.reported_status?" · "+goalie.reported_status:"";
   const goalieIdentity=goalie?.player_id?"":" · identidad NHL sin conciliar";
   card.append(make("p","🥅 "+goalieName+goalieStatus+goalieIdentity+" · estado informado por RotoWire."));
   for(const [field,label] of [["power_play_1","PP1"],["power_play_2","PP2"]]){
    const section=row[field],players=section?.players||[];
    const names=players.map(player=>(player.resolved_name||player.name||"Jugador")+
      (player.player_id?"":" (identidad NHL sin conciliar)"));
    card.append(make("p",label+": "+(names.length?names.join(", "):"sin datos")));
   }
   const injuries=row.injuries?.players||[];
   const injuryText=injuries.length?injuries.map(player=>
    (player.resolved_name||player.name||"Jugador")+
    (player.reported_status?" · "+player.reported_status:"")+
    (player.player_id?"":" · identidad NHL sin conciliar")
   ).join(", "):"Sin bajas listadas";
   card.append(make("p","Disponibilidad reportada: "+injuryText));
   details.append(card);
  }
  container.append(details);
 }
 function render(){
  if(!root)return;
  const selected=document.getElementById("daily-date")?.value;
  if(!selected)return;
  for(const card of root.querySelectorAll(".nhl-game-disclosure[data-nhl-id]")){
   const panel=card.querySelector(".nba-game-disclosure__run-panel");
   const lineupPanel=card.querySelector(".nba-game-disclosure__lineup-panel");
   if(!panel)continue;
   const pair=teamsIn(card);
   addModelComparison(card.querySelector(":scope > summary"),pair,card.dataset.nhlId,selected);
   const existing=panel.querySelector(".nhl-calendar-probability-panel");
   const record=records?matchingRecord(card,selected):null;
   if(!record){existing?.remove();continue;}
   if(existing)continue;
   panel.querySelectorAll(".nba-game-disclosure__empty").forEach(node=>node.remove());
   const eventParticipants=record.participants;
   const section=make("div",undefined,"nhl-calendar-probability-panel");
   const model=record.latest.model_version||"versión no identificada";
   const currentBase=gameFor(basePredictions,card.dataset.nhlId,selected);
   const archiveRole=currentBase?.model_version===model?"Base vigente":"Historial archivado · versión anterior";
   section.append(make("p",archiveRole+" · "+model+" · emisión "+dateLabel(record.latest.emitted_at_utc),"nhl-calendar-probability__meta"));
   const rows=make("div",undefined,"nhl-calendar-probability__rows");
   for(const team of pair){
    const participantIndex=eventParticipants.findIndex(value=>key(value)===key(team.label)||Boolean(team.code&&String(value).toUpperCase()===team.code));
    if(participantIndex<0)continue;
    const probabilityKey=participantIndex===0?"home":"away";
    const current=record.latest.probabilities[probabilityKey],initial=record.initial.probabilities[probabilityKey];
    if(!Number.isFinite(current)||current<=0||current>=1)continue;
    const row=make("div",undefined,"nhl-calendar-probability__row");
    row.append(make("span",team.label),make("strong",pct(current)));
    rows.append(row);
    const delta=current-initial;
    if(Number.isFinite(delta)&&Math.abs(delta)>=0.0005){
     row.append(make("small","Desde la inicial: "+(delta>0?"+":"−")+(100*Math.abs(delta)).toLocaleString("es-CL",{minimumFractionDigits:1,maximumFractionDigits:1})+" p.p."));
    }
   }
   if(!rows.children.length)continue;
   section.append(rows);
   addRunHistory(card.querySelector(":scope > summary"),record,pair,eventParticipants);
   const isExperimentalLinePair=model.includes("line-pair-experimental");
   const archiveNote=archiveRole==="Historial archivado · versión anterior"
    ?"Esta emisión pertenece a otra versión; no es la Base vigente ni el challenger Experimental indicados junto a los equipos."
    :archiveRole==="Base vigente"?"Esta emisión corresponde al modelo Base vigente."
    :"Esta emisión corresponde al challenger Experimental vigente.";
   section.append(make("p",(isExperimentalLinePair?"🧪 Challenger de líneas/parejas 5v5 · ":"")+model+" · "+(Array.isArray(record.history)?record.history.length:1)+" corrida"+((Array.isArray(record.history)?record.history.length:1)===1?"":"s")+" · Sin calibración certificada. "+archiveNote,"nhl-calendar-probability__note"));
   const assumptions=Array.isArray(record.latest.assumptions)?record.latest.assumptions:[];
   assumptions.filter(text=>text.startsWith("Experimental only:")).forEach(text=>{
    section.append(make("p",text.replace("Experimental only: ","Ajuste experimental: "),"nhl-calendar-probability__note"));
   });
   const rotowireEvidence=record.latest.rotowire_pregame_evidence;
   if(lineupPanel&&rotowireEvidence){
    if(rotowireEvidence.status==="observed")lineupPanel.querySelectorAll(".nba-game-disclosure__empty").forEach(node=>node.remove());
    appendRotowireEvidence(lineupPanel,rotowireEvidence,pair);
   }
   panel.append(section);
  }
  const market=document.querySelector("#nhl-five-market .daily-empty");
  if(market&&records?.events.some(e=>e.sport==="nhl"&&day(e.start_utc)===selected)){
   market.textContent="El pronóstico de ganador está dentro de cada partido del calendario. No se publicaron mercados de goles para esta fecha.";
  }
 }
 document.addEventListener("pulso:date-change",render);
 document.getElementById("daily-date")?.addEventListener("change",render);
 if(root){
  const observer=new MutationObserver(()=>render());
  observer.observe(root,{childList:true,subtree:true});
 }
 Promise.all([
  fetch("./data/nhl-baseline-latest.json",{cache:"no-store"}).then(r=>r.ok?r.json():null).catch(()=>null),
  window.PulsoNhlIntegratedForecast?.ready||Promise.resolve(null)
 ]).then(([base,integrated])=>{basePredictions=base&&base.kind==="published_experimental_outcome_baseline"&&Array.isArray(base.games)?base:null;integratedPredictions=integrated;render();});
 fetch(ROOT,{cache:"no-store"}).then(response=>{
  if(!response.ok)throw Error("No se pudo cargar el registro de probabilidades.");
  return response.json();
 }).then(data=>{
  if(!valid(data))throw Error("Registro de probabilidades no válido.");
  records=data;render();
 }).catch(()=>{});
})();
