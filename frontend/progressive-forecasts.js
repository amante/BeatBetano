"use strict";
(function(){
 const sports=["nba","nfl","nhl","soccer","tennis"],stages={initial:"Inicial",update:"Actualización",final_pregame:"Última pregame"};
 const date=x=>typeof x==="string"&&Number.isFinite(Date.parse(x));
 function validRevision(r,sport){
  const keys=sport==="soccer"?["home","draw","away"]:["home","away"];
  return r&&Number.isInteger(r.revision)&&r.revision>0&&Object.hasOwn(stages,r.stage)&&date(r.emitted_at_utc)&&date(r.cutoff_utc)&&date(r.start_utc)&&
   Date.parse(r.cutoff_utc)<=Date.parse(r.emitted_at_utc)&&Date.parse(r.emitted_at_utc)<Date.parse(r.start_utc)&&
   typeof r.model_version==="string"&&r.model_version.trim()&&typeof r.snapshot_sha256==="string"&&/^[a-f0-9]{64}$/.test(r.snapshot_sha256)&&r.calibration_certified===false&&["NOT_EVALUATED","PASS"].includes(r.selection_status)&&
   Array.isArray(r.assumptions)&&r.assumptions.every(x=>typeof x==="string")&&Array.isArray(r.unresolved_inputs)&&r.unresolved_inputs.every(x=>typeof x==="string")&&
   r.probabilities&&Object.keys(r.probabilities).length===keys.length&&keys.every(k=>typeof r.probabilities[k]==="number"&&Number.isFinite(r.probabilities[k])&&r.probabilities[k]>0&&r.probabilities[k]<1)&&
   Math.abs(keys.reduce((n,k)=>n+r.probabilities[k],0)-1)<1e-6;
 }
 const nbaTeamNames={ATL:"Atlanta Hawks",BOS:"Boston Celtics",BKN:"Brooklyn Nets",CHA:"Charlotte Hornets",CHI:"Chicago Bulls",CLE:"Cleveland Cavaliers",DAL:"Dallas Mavericks",DEN:"Denver Nuggets",DET:"Detroit Pistons",GS:"Golden State Warriors",GSW:"Golden State Warriors",HOU:"Houston Rockets",IND:"Indiana Pacers",LAC:"LA Clippers",LAL:"Los Angeles Lakers",MEM:"Memphis Grizzlies",MIA:"Miami Heat",MIL:"Milwaukee Bucks",MIN:"Minnesota Timberwolves",NO:"New Orleans Pelicans",NOP:"New Orleans Pelicans",NY:"New York Knicks",NYK:"New York Knicks",OKC:"Oklahoma City Thunder",ORL:"Orlando Magic",PHI:"Philadelphia 76ers",PHX:"Phoenix Suns",POR:"Portland Trail Blazers",SAC:"Sacramento Kings",SA:"San Antonio Spurs",SAS:"San Antonio Spurs",TOR:"Toronto Raptors",UTA:"Utah Jazz",UTAH:"Utah Jazz",WAS:"Washington Wizards"};
 function validateNbaPublication(x){
  if(!x||x.kind!=="nba_pulso_research_publication_v1"||!/^[0-9]+$/.test(String(x.run_id||""))||!date(x.created_at_utc)||!Array.isArray(x.predictions)||!/^([a-f0-9]{64})$/.test(x.snapshot_sha256||""))return false;
  const seen=new Set();for(const g of x.predictions){if(!g||!String(g.game_id||"")||seen.has(String(g.game_id))||!g.home_team||!g.away_team||g.home_team===g.away_team||!date(g.tipoff_utc)||!Number.isFinite(g.statistical_baseline_p_home)||g.statistical_baseline_p_home<=0||g.statistical_baseline_p_home>=1||!Number.isFinite(g.model_p_home)||g.model_p_home<=0||g.model_p_home>=1||!Array.isArray(g.probability_adjustments_applied))return false;seen.add(String(g.game_id));}return true;
 }
 function nbaForDay(x,d){return x.predictions.filter(g=>day(g.tipoff_utc)===d).sort((a,b)=>a.tipoff_utc.localeCompare(b.tipoff_utc));}
 function nbaReason(s,type){
  if(!s)return "No se publicó escenario; sin ajuste.";
  const multi=type==="injury"?(s.multi_source_scenario||s):null;
  const teamRows=Object.values(multi?.teams||{});
  const unresolvedCount=teamRows.reduce((n,team)=>n+(Array.isArray(team.unresolved_out_claims)?team.unresolved_out_claims.length:0),0)+(Array.isArray(multi?.unresolved_out_claims)?multi.unresolved_out_claims.length:0);
  if(type==="injury"&&s.status==="research_scenario"){
   const appliedOuts=Number(s.secondary_provider_out_count||multi?.secondary_provider_out_count||s.secondary_consensus_out_count||multi?.secondary_consensus_out_count||0)+Number(s.official_out_count||multi?.official_out_count||0);
   return "Ajuste experimental aplicado con "+appliedOuts+" baja(s) identificada(s)"+(unresolvedCount?"; "+unresolvedCount+" reclamo(s) conflictivo(s) quedaron fuera":"")+"; no está calibrado.";
  }
  if(s.status==="blocked"){
   if(type==="injury"){
    if(unresolvedCount)return "Sin filas oficiales; "+unresolvedCount+" reclamo(s) de baja de CBS/ESPN sin resolución quedaron fuera del cálculo.";
    if(String(s.reason||"").includes("no_official_report_row_for_team"))return "Sin filas oficiales de lesiones para ambos equipos; este módulo no ajustó el porcentaje.";
    if(String(s.reason||"").includes("unresolved_source_claims"))return "Fuentes complementarias con reclamos sin consenso; no se ajustó el porcentaje.";
   }
   return type==="matchup"?"Sin datos históricos utilizables para estos cruces.":"Datos insuficientes para el ajuste.";
  }
  return s.applied||s.base_prediction_changed?"Ajuste experimental aplicado.":"Escenario disponible, sin cambio en el porcentaje.";
 }
 function renderNbaPublication(x,selected,root,el,local,pct){
  const rows=nbaForDay(x,selected);
  root.append(el("p","Corrida automática #"+x.run_id+" · captura "+local(x.created_at_utc)+" · hora de Chile","forecast-meta"));
  root.append(el("p","Porcentajes experimentales; sin calibración certificada.","forecast-intro"));
  if(!rows.length){root.append(el("p","No hay captura NBA archivada para esta fecha.","forecast-empty"));return;}
  const grid=el("div",undefined,"forecast-grid");let travelCount=0,injuryCount=0,matchupCount=0;
  for(const g of rows){
   const card=el("article",undefined,"forecast-card"),home=nbaTeamNames[g.home_team]||g.home_team,away=nbaTeamNames[g.away_team]||g.away_team;
   const travel=g.travel_probability_scenario,injury=g.injury_probability_scenario,matchup=g.player_matchup_probability_scenario;
   const t=Boolean(travel?.applied||g.probability_adjustments_applied.includes("travel")),i=Boolean(injury?.applied||injury?.base_prediction_changed||g.probability_adjustments_applied.includes("injury")),m=Boolean(matchup?.applied||matchup?.base_prediction_changed||g.probability_adjustments_applied.includes("matchup"));
   travelCount+=Number(t);injuryCount+=Number(i);matchupCount+=Number(m);
   const top=el("div",undefined,"forecast-card-top");top.append(el("span","Candidato · #"+x.run_id,"forecast-badge"),el("span","Sin calibración certificada","forecast-state"));card.append(top);
   card.append(el("h3",away+" — "+home),el("p",local(g.tipoff_utc)+" · Ganador","forecast-meta"));
   const base=g.statistical_baseline_p_home,candidate=g.model_p_home,delta=(candidate-base)*100;
   const table=el("table",undefined,"forecast-table"),thead=el("thead"),hr=el("tr");for(const v of ["Resultado","Base","Candidato"])hr.append(el("th",v));thead.append(hr);table.append(thead);
   const body=el("tbody");for(const [name,b,c] of [[away,1-base,1-candidate],[home,base,candidate]]){const row=el("tr");row.append(el("th",name),el("td",pct(b)),el("td",pct(c)));body.append(row);}table.append(body);card.append(table);
   card.append(el("p","Cambio neto local: "+(delta>0?"+":"")+delta.toLocaleString("es-CL",{minimumFractionDigits:2,maximumFractionDigits:2})+" p.p.","forecast-meta"));
   const details=el("details");details.append(el("summary","Qué módulos entraron al porcentaje"));
   details.append(el("p",(t?"✓":"○")+" Viajes y zona horaria · "+(t?"sí ajustó":"sin ajuste")));
   details.append(el("p",(i?"✓":"○")+" Lesiones · "+nbaReason(injury,"injury")));
   details.append(el("p",(m?"✓":"○")+" Cruces de jugadores · "+nbaReason(matchup,"matchup")));
   details.append(el("p","La alineación y disponibilidad se capturaron como evidencia, pero no figuran entre los ajustes aplicados a esta predicción."));
   card.append(details);
   const teams=g.player_stat_projections?.teams;
   if(teams&&typeof teams==="object"){
    const playersDetails=el("details");playersDetails.append(el("summary","Proyecciones individuales · PTS / REB / AST"));
    for(const [team,info] of Object.entries(teams)){
     const players=Array.isArray(info?.players)?info.players:[],teamDetails=el("details");
     teamDetails.append(el("summary",(nbaTeamNames[team]||team)+" · "+players.filter(p=>p.projection_status==="estimated").length+" estimados"));
     const pt=el("table",undefined,"forecast-table"),ph=el("thead"),pr=el("tr");for(const v of ["Jugador","PTS","REB","AST"])pr.append(el("th",v));ph.append(pr);pt.append(ph);
     const pb=el("tbody");for(const p of players){const row=el("tr");row.append(el("th",p.player||"Sin identificar"),el("td",Number.isFinite(p.points_projection)?String(p.points_projection):"—"),el("td",Number.isFinite(p.rebounds_projection)?String(p.rebounds_projection):"—"),el("td",Number.isFinite(p.assists_projection)?String(p.assists_projection):"—"));pb.append(row);}pt.append(pb);teamDetails.append(pt);playersDetails.append(teamDetails);
    }card.append(playersDetails);
   }
   card.append(el("p","Candidato de investigación; requiere seguimiento y calibración.","forecast-footnote"));grid.append(card);
  }
  root.append(el("p",rows.length+" partidos · viajes: "+travelCount+" ajustados · lesiones: "+injuryCount+" ajustados · cruces: "+matchupCount+" ajustados","forecast-meta"));root.append(grid);
 }
 function validate(data){
  if(!data||data.kind!=="progressive_forecast_index"||!Array.isArray(data.events)||!Array.isArray(data.errors)||!date(data.generated_at_utc)||data.errors.some(e=>!e||typeof e.sport!=="string"))return false;
  const seen=new Set();
  for(const e of data.events){
   const key=e.sport+":"+e.event_id;
   if(!sports.includes(e.sport)||typeof e.event_id!=="string"||seen.has(key)||!date(e.start_utc)||!Array.isArray(e.participants)||e.participants.length!==2||e.participants.some(x=>typeof x!=="string"||!x)||e.participants[0]===e.participants[1])return false;
   seen.add(key);
   if(!Array.isArray(e.history)||!e.history.length||e.history.some((r,i)=>!validRevision(r,e.sport)||r.revision!==i+1||(i&&Date.parse(r.cutoff_utc)<=Date.parse(e.history[i-1].cutoff_utc))))return false;
   if(JSON.stringify(e.initial)!==JSON.stringify(e.history[0])||JSON.stringify(e.latest)!==JSON.stringify(e.history[e.history.length-1])||e.start_utc!==e.latest.start_utc)return false;
   if(!e.delta||Object.keys(e.delta).length!==Object.keys(e.initial.probabilities).length)return false;
   for(const k of Object.keys(e.initial.probabilities))if(typeof e.delta[k]!=="number"||!Number.isFinite(e.delta[k])||Math.abs(e.delta[k]-(e.latest.probabilities[k]-e.initial.probabilities[k]))>1e-10)return false;
  }
  return true;
 }
 const day=x=>new Intl.DateTimeFormat("en-CA",{timeZone:"America/Santiago",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date(x));
 const forDay=(data,sport,value)=>data.events.filter(e=>e.sport===sport&&day(e.start_utc)===value);
 if(typeof module!=="undefined")module.exports={validate,forDay};
 if(typeof window==="undefined"||typeof document==="undefined")return;
 const sport=new URLSearchParams(location.search).get("sport");if(!sports.includes(sport))return;
 const root=document.getElementById("progressive-forecasts");if(!root)return;
 if(sport==="nba"&&window.PulsoNbaMatchExpansion){root.hidden=true;if(root.style)root.style.display="none";return;}
 const el=(tag,text,cls)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;};
 const local=x=>new Date(x).toLocaleString("es-CL",{timeZone:"America/Santiago",day:"2-digit",month:"short",hour:"2-digit",minute:"2-digit"});
 const pct=x=>(100*x).toLocaleString("es-CL",{minimumFractionDigits:1,maximumFractionDigits:1})+" %";
 const change=x=>x===0?"Sin cambio":(x>0?"+":"−")+(100*Math.abs(x)<.05?"<0,1":(100*Math.abs(x)).toLocaleString("es-CL",{minimumFractionDigits:1,maximumFractionDigits:1}))+" p.p.";
 const textMap={
  "Current lineup and availability not verified by this adapter":"Alineación y disponibilidad aún sin verificar.",
  "Existing source-model forecast; availability has not been independently audited by this adapter.":"Base del modelo disponible; alineación y disponibilidad todavía pendientes de verificar.",
  "Existing Premier League season-frozen Poisson model; no current lineup adjustment.":"Base histórica de Premier League, sin ajuste de la alineación actual.",
  "Confirmed lineup and current availability":"Alineación confirmada y disponibilidad actual."
 };
 let data=null,error="",lineupScenarioData=null;
 function render(){
  root.replaceChildren();
  const header=el("div",undefined,"forecast-heading"),heading=el("div");heading.append(el("div","PRONÓSTICOS · EVOLUCIÓN PREGAME","eyebrow"),el("h2","Predicciones y actualizaciones"));header.append(heading);
  const legacy=document.getElementById("daily-date"),picker=el("input"),label=el("label","Fecha de pronósticos","forecast-date");picker.type="date";picker.value=legacy?.value||day(new Date().toISOString());picker.setAttribute("aria-label","Fecha de pronósticos");
  picker.addEventListener("change",()=>{if(!/^20\d{2}-\d{2}-\d{2}$/.test(picker.value))return;if(legacy){legacy.value=picker.value;legacy.dispatchEvent(new Event("change",{bubbles:true}));}});label.append(picker);header.append(label);root.append(header);
  if(sport==="nhl")root.append(el("p","Historial pregame de la Base · no es un pronóstico validado. El modelo NHL aún no tiene certificación.","forecast-intro"));else if(sport==="nfl")root.append(el("p","Elo histórico aparece como Experimental. NFL aún no declara una Base oficial; el porcentaje no está certificado.","forecast-intro"));else if(sport!=="nba")root.append(el("p","La primera base y sus revisiones, sin esperar alineaciones confirmadas.","forecast-intro"));
  if(error){root.append(el("p","No se pudieron cargar las predicciones. Intenta actualizar la página.","forecast-empty"));return;}
  if(!data){root.append(el("p","Cargando predicciones…","forecast-empty"));return;}
  const selected=document.getElementById("daily-date")?.value||day(new Date().toISOString());
  if(sport==="nba"){renderNbaPublication(data,selected,root,el,local,pct);return;}
  const rows=forDay(data,sport,selected);
  const relevant=data.errors.filter(e=>e.sport===sport);
  root.append(el("p",selected+" · "+rows.length+" partido"+(rows.length===1?"":"s")+" con pronóstico archivado · Hora de Chile","forecast-meta"));
  if(relevant.length)root.append(el("p",relevant.length+" registro(s) requieren revisión; sus porcentajes no se muestran.","forecast-notice"));
  if(!rows.length){root.append(el("p",sport==="tennis"?"Todavía no hay un modelo numérico de tenis conectado.":"No hay pronósticos archivados para este deporte y fecha. Esto no significa que no haya partidos.","forecast-empty"));return;}
  const grid=el("div",undefined,"forecast-grid");
  for(const e of rows){
   const first=e.initial,last=e.latest,card=el("article",undefined,"forecast-card");
   const lineupScenario=sport==="nhl"?(lineupScenarioData?.games||[]).find(g=>String(g.game_id)===String(e.event_id)&&Date.parse(g.start_utc)===Date.parse(e.start_utc)):null;
   const keys=Object.keys(last.probabilities),previous=e.history.length>1?e.history[e.history.length-2]:null;
   const noProbabilityChange=previous&&keys.every(key=>pct(previous.probabilities[key])===pct(last.probabilities[key]));
   const role=last.forecast_role==="experimental"?"Experimental":"Base";
    const state=Date.now()>=Date.parse(e.start_utc)?"Historial pregame · "+role+" · partido iniciado":last.source_classification==="illustrative"?"Ejemplo ilustrativo":last.calibration_certified?"Calibración certificada":role+" · sin certificar";
    const top=el("div",undefined,"forecast-card-top");top.append(el("span",noProbabilityChange?"Actualización · sin cambio":stages[last.stage],"forecast-badge"),el("span",state,"forecast-state"));card.append(top);
   card.append(el("h3",e.participants[1]+" — "+e.participants[0]),el("p",local(e.start_utc)+" · "+(sport==="soccer"?"Resultado en 90 minutos":"Ganador"),"forecast-meta"));
   card.append(el("p","Inicial: "+local(first.emitted_at_utc)+" · Última: "+local(last.emitted_at_utc),"forecast-meta"));
   if(Date.now()<Date.parse(e.start_utc)&&Date.now()-Date.parse(last.emitted_at_utc)>8*3600000)card.append(el("p","Sin actualización en las últimas 8 horas.","forecast-notice"));
   const table=el("table",undefined,"forecast-table"),head=el("thead"),hr=el("tr");for(const t of ["Resultado","Inicial","Última","Cambio"])hr.append(el("th",t));head.append(hr);table.append(head);const body=el("tbody");
   for(const key of (sport==="soccer"?["home","draw","away"]:["home","away"])){
    const tr=el("tr");tr.append(el("th",key==="draw"?"Empate":e.participants[key==="home"?0:1]),el("td",pct(first.probabilities[key])),el("td",pct(last.probabilities[key])),el("td",change(e.delta[key])));body.append(tr);
   }table.append(body);card.append(table);
   const experimental=Array.isArray(last.experimental_forecasts)?last.experimental_forecasts:[];
   for(const candidate of experimental){
    if(candidate?.forecast_role!=="experimental"||!candidate.probabilities)continue;
    const panel=el("section",undefined,"forecast-experimental-scenario");
    panel.append(el("h4","Experimental · "+candidate.model_version));
    const candidateTable=el("table",undefined,"forecast-table"),candidateHead=el("thead"),candidateRow=el("tr");
    for(const title of ["Resultado","Probabilidad"])candidateRow.append(el("th",title));
    candidateHead.append(candidateRow);candidateTable.append(candidateHead);
    const candidateBody=el("tbody");
    for(const key of (sport==="soccer"?["home","draw","away"]:["home","away"])){
     const row=el("tr");row.append(el("th",key==="draw"?"Empate":e.participants[key==="home"?0:1]),el("td",pct(candidate.probabilities[key])));candidateBody.append(row);
    }
    candidateTable.append(candidateBody);panel.append(candidateTable);
    panel.append(el("p","Escenario experimental separado de la Base · no certificado ni aprobado para reemplazarla.","forecast-meta"));
    card.append(panel);
   }
   const scenarioAwayBaseline=Number.isFinite(lineupScenario?.baseline_ml_away)
    ?lineupScenario.baseline_ml_away
    :Number.isFinite(lineupScenario?.baseline_ml_home)?1-lineupScenario.baseline_ml_home:NaN;
   if(lineupScenario?.status==="experimental_minute_scenario"&&
      Number.isFinite(lineupScenario.baseline_ml_home)&&Number.isFinite(lineupScenario.scenario_ml_home)&&
      Number.isFinite(scenarioAwayBaseline)&&Number.isFinite(lineupScenario.scenario_ml_away)){
    const panel=el("section",undefined,"nhl-lineup-scenario");
    panel.append(el("h4","Escenario experimental · disponibilidad y minutos"));
    panel.append(el("p","Análisis independiente del historial del modelo base; no es una predicción validada ni lo reemplaza.","forecast-meta"));
    panel.append(el("p",e.participants[0]+" (local): "+pct(lineupScenario.baseline_ml_home)+" → "+pct(lineupScenario.scenario_ml_home)));
    panel.append(el("p",e.participants[1]+" (visita): "+pct(scenarioAwayBaseline)+" → "+pct(lineupScenario.scenario_ml_away)));
    const delta=Number(lineupScenario.delta_home_pp);
    panel.append(el("p","Cambio local: "+(delta>0?"+":"")+delta.toLocaleString("es-CL",{minimumFractionDigits:2,maximumFractionDigits:2})+" p.p. · corte "+local(lineupScenarioData.as_of_utc),"forecast-notice"));
    if(Array.isArray(lineupScenario.adjusted_sides))panel.append(el("p","Ajuste aplicado a: "+lineupScenario.adjusted_sides.join(", ")+(lineupScenario.excluded_sides?.length?" · sin ajuste para: "+lineupScenario.excluded_sides.join(", "):""),"forecast-notice"));
    panel.append(el("p","Sin validación predictiva; usa tasas históricas por minuto y Poisson independiente. No es el porcentaje principal de PULSO.","forecast-meta"));
    card.append(panel);
   }else if(lineupScenario?.status==="blocked"){
    const pending=el("details",undefined,"nhl-lineup-scenario-pending");
    pending.append(el("summary","Escenario experimental de disponibilidad no calculado"));
    pending.append(el("p",lineupScenario.reason||"Falta evidencia completa para ambos equipos."));
    card.append(pending);
   }
   if(first.model_version!==last.model_version)card.append(el("p","La versión del modelo cambió entre estas corridas.","forecast-notice"));
   const info=el("details"),summary=el("summary",sport==="nfl"?"Datos de la corrida · entradas y pendientes":"Supuestos e información pendiente");info.append(summary);
   info.append(el("p","Supuestos","forecast-detail-label"));for(const value of last.assumptions)info.append(el("p",textMap[value]||value));
   info.append(el("p","Pendiente","forecast-detail-label"));if(!last.unresolved_inputs.length)info.append(el("p","No se declararon pendientes en esta corrida."));for(const value of last.unresolved_inputs)info.append(el("p",textMap[value]||value));
   info.append(el("p","Versión: "+last.model_version),el("p","Campo de probabilidad: "+(last.source_probability_field||"no declarado")),el("p","Corte de datos: "+local(last.cutoff_utc)));
    if(sport==="nfl")window.PulsoNflInputs?.append(info,e);
    card.append(info);
   const history=el("details");history.append(el("summary","Ver "+e.history.length+" corridas"));
   for(const [index,r] of [...e.history].reverse().entries()){
    const previous=r.revision>1?e.history.find(revision=>revision.revision===r.revision-1):null;
    const unchanged=previous&&Object.keys(r.probabilities).every(key=>pct(previous.probabilities[key])===pct(r.probabilities[key]));
    const state=r.revision===1?"Inicial":unchanged?"Sin cambio de probabilidad":"Probabilidad modificada";
    const row=el("div",undefined,"forecast-run"+(r.revision===last.revision?" forecast-run-latest":""));
    if(r.revision===last.revision)row.append(el("span","ÚLTIMA CORRIDA","forecast-run-latest-badge"));
    row.append(el("p","#"+r.revision+" · "+stages[r.stage]+" · "+local(r.emitted_at_utc)+" · "+state+" · Modelo: "+r.model_version+" · "+Object.entries(r.probabilities).map(([k,v])=>(k==="draw"?"Empate":e.participants[k==="home"?0:1])+" "+pct(v)).join(" / ")));
    history.append(row);
   }card.append(history);
   card.append(el("p",last.calibration_certified?"Calibración certificada.":role==="experimental"?"Pronóstico Experimental · calibración no certificada; no se presenta como Base.":"Historial de Base · calibración no certificada; la evidencia prospectiva aún no completa los requisitos de validación.","forecast-footnote"));grid.append(card);
  }root.append(grid);
 }
 const ready=(async()=>{render();try{
  const source=sport==="nba"?"./data/nba-predictions-latest.json":"./data/forecast-index.json";
  const response=await fetch(source,{cache:"no-store"});if(!response.ok)throw Error("Missing forecast source");
  const payload=await response.json(),valid=sport==="nba"?validateNbaPublication(payload):validate(payload);
  if(!valid)throw Error("Invalid forecast source");data=payload;
 }catch(e){error=e.message;}
  if(sport==="nhl")try{const response=await fetch("./data/nhl-minute-adjusted-ml.json",{cache:"no-store"});if(response.ok){const scenario=await response.json();if(scenario.kind==="nhl_minute_adjusted_ml_v1"&&Array.isArray(scenario.games)&&date(scenario.as_of_utc))lineupScenarioData=scenario;}}catch{}
  if(sport==="nfl")await window.PulsoNflInputs?.ready;
  render();})();
 document.getElementById("daily-date")?.addEventListener("change",render);
 window.PulsoProgressiveForecasts={ready,render};
})();
