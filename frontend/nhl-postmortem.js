"use strict";
(async function(){
 const root=document.getElementById("nhl-postmortem");if(!root)return;
 const make=(tag,text)=>{const el=document.createElement(tag);if(text!==undefined)el.textContent=text;return el;};
 const names={ml:"Ganador",rt:"Tiempo regular",home3:"Local alcanza +3",away3:"Visitante alcanza +3",first3:"Primero en +3"};
 let index=null,selected=null;
 const reports=new Map();
 const teamNames={ANA:"Anaheim Ducks",BOS:"Boston Bruins",BUF:"Buffalo Sabres",CAR:"Carolina Hurricanes",CBJ:"Columbus Blue Jackets",CGY:"Calgary Flames",CHI:"Chicago Blackhawks",COL:"Colorado Avalanche",DAL:"Dallas Stars",DET:"Detroit Red Wings",EDM:"Edmonton Oilers",FLA:"Florida Panthers",LAK:"Los Angeles Kings",MIN:"Minnesota Wild",MTL:"Montréal Canadiens",NJD:"New Jersey Devils",NSH:"Nashville Predators",NYI:"New York Islanders",NYR:"New York Rangers",OTT:"Ottawa Senators",PHI:"Philadelphia Flyers",PIT:"Pittsburgh Penguins",SEA:"Seattle Kraken",SJS:"San Jose Sharks",STL:"St. Louis Blues",TBL:"Tampa Bay Lightning",TOR:"Toronto Maple Leafs",UTA:"Utah Mammoth",VAN:"Vancouver Canucks",VGK:"Vegas Golden Knights",WPG:"Winnipeg Jets",WSH:"Washington Capitals"};
 function team(code,score,winner){const el=make("span");el.className="postmortem-team";
  if(Object.hasOwn(teamNames,code)){const img=make("img");img.src="https://assets.nhle.com/logos/nhl/svg/"+code+"_light.svg";img.alt="";img.width=40;img.height=40;img.loading="lazy";img.addEventListener("error",()=>img.remove());el.append(img);}
  el.append(make("span",teamNames[code]||code));if(Number.isInteger(score)){const points=make("strong",String(score));points.className="postmortem-score";el.append(points);}if(winner){el.classList.add("postmortem-winner");const badge=make("span","WIN");badge.className="winner-badge";badge.setAttribute("aria-label","Ganador");el.append(badge);}return el;
 }
 function table(headers,rows,className){const wrap=make("div");wrap.className="postmortem-table-scroll";const tbl=make("table");tbl.className="postmortem-audit-table"+(className?" "+className:"");const head=make("thead"),tr=make("tr");for(const label of headers){const th=make("th",label);th.scope="col";tr.append(th);}head.append(tr);tbl.append(head);const body=make("tbody");for(const cells of rows){const line=make("tr");for(const cell of cells){const td=make("td");if(cell instanceof Node)td.append(cell);else td.textContent=String(cell??"—");line.append(td);}body.append(line);}tbl.append(body);wrap.append(tbl);return wrap;}
 function retrospectiveAuditView(data,index){
  const section=make("section");section.className="postmortem-retro-audit";
  section.append(make("h5","Auditoría retrospectiva · cobertura y comparación pareada"));
  if(!data){section.append(make("p","La auditoría aparecerá cuando se regenere el índice del post mortem."));return section;}
  section.append(make("p",data.selection_policy+" "+data.paired_policy));
  const c=data.coverage||{},cards=[
   ["Partidos oficiales",c.official_games],["Con pronóstico",c.forecast_games],
   ["Pronóstico calificado",c.graded_forecast_games],["Sin pronóstico",c.unpredicted_official_games],
   ["Sin resultado calificado",c.ungraded_forecast_games],["ML verificado · puntuado",c.verified_scored_ml_predictions],
   ["ML sin verificación · puntuado",c.unverified_scored_ml_predictions]];
  const grid=make("div");grid.className="postmortem-retro-cards";
  for(const [label,value] of cards){const card=make("div");card.className="postmortem-retro-card";card.append(make("span",label),make("strong",Number.isFinite(value)?String(value):"—"));grid.append(card);}
  section.append(grid);
  const pairs=data.paired_ml_comparisons||[];
  const pairRows=pairs.map(row=>[row.model_a,row.model_b,row.n,(100*row.model_a_accuracy).toFixed(1)+"%",(100*row.model_b_accuracy).toFixed(1)+"%",row.model_a_brier.toFixed(4),row.model_b_brier.toFixed(4),row.delta_brier_a_minus_b.toFixed(4),row.model_a_log_loss.toFixed(4),row.model_b_log_loss.toFixed(4),row.delta_log_loss_a_minus_b.toFixed(4)]);
  const pairSection=make("div");pairSection.className="postmortem-retro-pairs";pairSection.append(make("h6","Comparación ML en los mismos partidos"));
  pairSection.append(make("p","Solo incluye predicciones congeladas pregame con fuentes verificadas y resultados oficiales. Diferencia = modelo A − modelo B; valores negativos de Brier y log loss favorecen A."));
  if(pairRows.length)pairSection.append(table(["Modelo A","Modelo B","Juegos comunes","Acierto A","Acierto B","Brier A","Brier B","Δ Brier","Log loss A","Log loss B","Δ Log loss"],pairRows));
  else pairSection.append(make("p","Aún no hay pares de modelos con partidos comunes y fuentes verificadas."));
  section.append(pairSection);
  const gaps=data.gaps||[];
  if(gaps.length){const details=make("details");details.className="postmortem-retro-gaps";details.append(make("summary","Partidos con cobertura pendiente · "+gaps.length));
   const gapRows=gaps.map(row=>[row.date,row.matchup,row.game_id,row.status==="no_frozen_pregame_forecast"?"Sin pronóstico":"Sin resultado calificado",row.reason]);
   details.append(table(["Jornada","Partido","ID NHL","Estado","Detalle"],gapRows));section.append(details);}
  const note=make("p",(data.limitations||[]).join(" "));
  note.className="postmortem-retro-note";section.append(note);
  section.append(scorecardView(index));return section;
 }
 function scorecardView(data){
  const latest=(data.days||[]).map(day=>day.date).filter(Boolean).sort().at(-1)||new Date().toISOString().slice(0,10);
  const year=Number(latest.slice(0,4)),month=Number(latest.slice(5,7)),seasonStart=month>=7?year:year-1;
  const seasonDays=(data.days||[]).filter(day=>day.date>=seasonStart+"-07-01"&&day.date<(seasonStart+1)+"-07-01");
  const groups=new Map();
  for(const day of seasonDays)for(const row of day.metrics||[]){
   if(row.market!=="ml")continue;
   const verified=row.point_in_time_sources_verified===true,source=row.source_classification||"unknown",key=[row.model_version,source,verified].join("|");
   const value=groups.get(key)||{model:row.model_version,source,verified,n:0,hits:0,brier:0,logLoss:0};
   value.n+=row.n||0;value.hits+=row.modal_correct||0;value.brier+=(row.brier||0)*(row.n||0);value.logLoss+=(row.log_loss||0)*(row.n||0);groups.set(key,value);
  }
  const section=make("section");section.className="postmortem-scorecard";
  section.append(make("h5","Resultados globales NHL · temporada "+seasonStart+"–"+(seasonStart+1)));
  section.append(make("p","Aciertos, fallos y métricas de todas las jornadas archivadas de esta temporada. Las predicciones verificadas y las salidas sin verificación se muestran por separado."));
  const rows=[...groups.values()].sort((a,b)=>Number(b.verified)-Number(a.verified)||b.n-a.n||a.model.localeCompare(b.model)).map(row=>[row.model,row.verified?"Pregame verificado":"Sin verificación · "+row.source,row.n,row.hits,row.n-row.hits,(100*row.hits/row.n).toFixed(1)+"%",(row.brier/row.n).toFixed(4),(row.logLoss/row.n).toFixed(4)]);
  if(rows.length)section.append(table(["Modelo","Evidencia","Juegos","Aciertos","Fallos","Acierto","Brier","Log loss"],rows));
  else section.append(make("p","Aún no hay pronósticos de ganador evaluados esta temporada."));
  return section;
 }
 function gameAuditTable(data){const games=new Map((data.games||[]).map(game=>[String(game.game_id),game]));const rows=(data.market_scores||[]).filter(row=>row.market==="ml").sort((a,b)=>String(a.game_id).localeCompare(String(b.game_id))||a.model_version.localeCompare(b.model_version)).map(row=>{const game=games.get(String(row.game_id));if(!game)return null;const pick=row.modal_class==="home"?game.home:game.away;const actual=row.actual==="home"?game.home:row.actual==="away"?game.away:"Pendiente";const probability=row.probabilities?.[row.modal_class];const verdict=make("strong",row.modal_correct===true?"✓ Acierto":row.modal_correct===false?"✕ Fallo":"◷ Pendiente");verdict.className=row.modal_correct===true?"postmortem-hit":row.modal_correct===false?"postmortem-miss":"postmortem-pending";return[(teamNames[game.away]||game.away)+" @ "+(teamNames[game.home]||game.home),row.model_version,row.point_in_time_sources_verified===true?"Pregame verificado":row.source_classification||"Sin clasificación",(teamNames[pick]||pick)+(Number.isFinite(probability)?" · "+(probability*100).toFixed(1)+"%":""),(teamNames[actual]||actual),verdict];}).filter(Boolean);const section=make("section");section.className="postmortem-game-audit";section.append(make("h5","Resultado de las predicciones del día · "+(data.date||"jornada seleccionada")));if(rows.length)section.append(table(["Partido","Modelo","Evidencia","Pronóstico","Ganador real","Evaluación"],rows));else section.append(make("p","No hay pronósticos de ganador guardados para esta jornada."));return section;}
 function gamecenterView(game){
  const reports=game.official_reports||{},entries=Object.entries(reports).filter(([key])=>key!=="shift_chart");
  const captured=entries.filter(([,item])=>item?.status==="captured").length;
  const detail=make("details");detail.className="postmortem-gamecenter";
  detail.append(make("summary","Datos oficiales del partido · "+captured+"/"+entries.length+" reportes disponibles"));
  detail.append(make("p","Gamecenter NHL · estadísticas posteriores al partido; sirven para análisis histórico, no como variables de esta predicción."));
  const stats=game.official_stats||{},labels={shots_on_goal:"Tiros al arco",faceoff_pct:"Face-off %",power_play:"Power play",penalty_minutes:"Minutos de penalización",hits:"Golpes",blocked_shots:"Tiros bloqueados",giveaways:"Pérdidas de disco",takeaways:"Recuperaciones"};
  const rows=Object.entries(labels).filter(([key])=>stats[key]).map(([key,label])=>{
   const values=stats[key]||{};
   const format=value=>typeof value==="number"&&key==="faceoff_pct"?value.toFixed(1)+"%":value===null||value===undefined||value===""?"—":String(value);
   return[label,format(values.away),format(values.home)];
  });
  if(rows.length)detail.append(table(["Estadística",teamNames[game.away]||game.away,teamNames[game.home]||game.home],rows,"postmortem-gamecenter-stats"));
  else detail.append(make("p","Las estadísticas de equipo todavía no están disponibles para este partido."));
  const reportNames={game_summary:"Resumen del partido",event_summary:"Resumen de eventos",full_play_by_play:"Juego a juego",faceoff_comparison:"Comparación de face-offs",faceoff_summary:"Resumen de face-offs",time_on_ice_away:"Tiempo en hielo · visita",time_on_ice_home:"Tiempo en hielo · local",shot_report:"Reporte de tiros",roster_report:"Reporte de plantillas"};
  const list=make("ul");list.className="postmortem-gamecenter-links";
  for(const [key,item] of entries){
   const li=make("li"),name=reportNames[key]||key;
   if(item?.status==="captured"&&typeof item.url==="string"){
    try{const url=new URL(item.url);if(url.protocol==="https:"&&url.hostname==="www.nhl.com"){const link=make("a",name);link.href=url.href;link.target="_blank";link.rel="noopener noreferrer";li.append(link);}else li.textContent=name+" · enlace no válido";}
    catch{li.textContent=name+" · enlace no válido";}
   }else li.textContent=name+" · no disponible";
   list.append(li);
  }
  if(reports.shift_chart?.status==="covered_by_time_on_ice_reports"){const li=make("li","Turnos de jugadores · incluidos en los reportes de tiempo en hielo");list.append(li);}
  detail.append(list);return detail;
 }
 function gamesView(data){const list=make("div");list.className="postmortem-games";
  for(const game of data.games||[]){const card=make("article");card.className="postmortem-game";
   const final=game.state==="OFF"||game.state==="FINAL";
   const winner=game.outcomes?.ml_winner;
   const title=make("h5");title.append(team(game.away,final?game.away_score:null,final&&winner==="away"),make("span","—"),team(game.home,final?game.home_score:null,final&&winner==="home"));card.append(title);
   if(!final)card.append(make("p","Resultado pendiente"));
   if(final&&game.official_reports)card.append(gamecenterView(game));
   const label=k=>k==="home"?(teamNames[game.home]||game.home):k==="away"?(teamNames[game.away]||game.away):k==="draw"?"Empate":k==="none"?"Ninguno":k==="yes"?"Sí":k==="no"?"No":k;
   const rows=(data.market_scores||[]).filter(r=>String(r.game_id)===String(game.game_id));
   const graded=rows.filter(r=>typeof r.modal_correct==="boolean"),hits=graded.filter(r=>r.modal_correct).length;
   if(graded.length){const summary=make("p",hits+"/"+graded.length+" acertados · "+(100*hits/graded.length).toFixed(0)+"% de acierto"+(graded.length<rows.length?" · "+(rows.length-graded.length)+" pendientes":""));summary.className="postmortem-hit-rate";card.append(summary);}
   if(!rows.length)card.append(make("p","Sin pronóstico guardado para este partido."));
   for(const row of rows){const probability=row.probabilities?.[row.modal_class];const binary=row.market==="home3"||row.market==="away3";const side=row.market==="home3"?game.home:game.away;
    const p=make("div");p.className="postmortem-market"+(row.market==="ml"?" postmortem-pick":"");
    p.append(make("strong",binary?"Ventaja +3":names[row.market]||row.market));
    const forecast=make("p");
    const selectedTeam=binary?side:row.modal_class==="home"?game.home:row.modal_class==="away"?game.away:null;
    if(selectedTeam)forecast.append(team(selectedTeam));
    forecast.append(make("span",(binary?(row.modal_class==="yes"?" SÍ alcanza +3":" NO alcanza +3"):selectedTeam?"":label(row.modal_class))+(Number.isFinite(probability)?" ("+(probability*100).toFixed(1)+"%)":"")));p.append(forecast);
    const verdict=make("strong",row.modal_correct===true?" ✓ Acertado":row.modal_correct===false?" ⛔ Fallado":" ◷ Pendiente");verdict.className=row.modal_correct===false?"postmortem-miss":row.modal_correct===true?"postmortem-hit":"postmortem-pending";forecast.append(verdict);
    if(row.modal_correct===false){forecast.append(make("span"," · Fue: "));
     const actualTeam=binary?side:row.actual==="home"?game.home:row.actual==="away"?game.away:null;
     if(!binary&&actualTeam)forecast.append(team(actualTeam));
     forecast.append(make("span",binary?(row.actual==="yes"?"SÍ alcanzó +3":"NO alcanzó +3"):actualTeam?"":label(row.actual)));
    }
    card.append(p);}
   const playerRows=(data.player_props?.players||[]).filter(row=>String(row.game_id)===String(game.game_id));
   if(playerRows.length){
    const detail=make("details");detail.className="postmortem-player-props";
    const graded=playerRows.filter(row=>row.participation==="played").length;
    detail.append(make("summary","Pronósticos individuales · "+graded+"/"+playerRows.length+" jugadores con minutos"));
    const table=make("table");const head=make("thead"),header=make("tr");
    for(const label of ["Jugador","Proyección G · A · P","Real G · A · P","Probabilidad"]){const th=make("th",label);th.scope="col";header.append(th);}
    head.append(header);table.append(head);const body=make("tbody");
    for(const row of playerRows){
     const tr=make("tr"),name=make("th");name.scope="row";name.textContent=(row.player||("Jugador "+row.player_id))+" · "+(teamNames[row.team]||row.team);
     const projected=row.projected||{},projection=make("td");
     projection.textContent=["goals","assists","points"].map(key=>Number.isFinite(projected[key])?projected[key].toFixed(2):"—").join(" · ");
     const actual=make("td");
     if(row.participation==="played")actual.textContent=[row.actual.goals,row.actual.assists,row.actual.points].join(" · ");
     else actual.textContent=({did_not_play:"DNP",not_in_boxscore:"No figura en el boxscore",boxscore_unavailable:"Boxscore no disponible",participation_unconfirmed:"Participación sin confirmar"})[row.participation]||"Pendiente";
     const odds=make("td"),prob=row.probabilities;
     odds.textContent=prob?["goal_at_least_one","assist_at_least_one","point_at_least_one"].map(key=>Number.isFinite(prob[key])?(prob[key]*100).toFixed(0)+"%":"—").join(" · "):"Arqueros sin resolver";
     for(const cell of [name,projection,actual,odds])tr.append(cell);
     body.append(tr);
    }
    table.append(body);detail.append(table);
    detail.append(make("p","Orden: goles · asistencias · puntos. La probabilidad se muestra solo cuando los arqueros reales coinciden con un escenario guardado."));
    card.append(detail);
   }
   list.append(card);
  }return list;
 }
 async function loadDay(day){reports.set(day,{loading:true});try{const response=await fetch("./data/nhl-postmortems/"+day+".json",{cache:"no-store"});if(!response.ok)throw Error();const data=await response.json();if(data.kind!=="nhl_daily_postmortem"||data.date!==day)throw Error();reports.set(day,data);}catch{reports.set(day,{error:true});}render();}
 function render(){
  root.replaceChildren(make("h4","Post mortem automático"));
  if(!index){root.append(make("p","El cierre diario aparecerá aquí cuando se publique la primera auditoría."));return;}
  const dates=index.days||[];const previous=new Date(document.getElementById("daily-date").value+"T12:00:00Z");previous.setUTCDate(previous.getUTCDate()-1);
  const target=selected||previous.toISOString().slice(0,10),report=dates.find(x=>x.date===target);
  const select=make("select");select.setAttribute("aria-label","Fecha del post mortem");
  if(!report){const option=make("option",target+" · Pendiente");option.value=target;select.append(option);}
  for(const day of [...dates].reverse()){const option=make("option",day.date);option.value=day.date;select.append(option);}select.value=target;
  select.addEventListener("change",()=>{selected=select.value;render();});root.append(select);
  root.append(retrospectiveAuditView(index.retrospective_audit,index));
  if(!report){root.append(make("p","Todavía no está publicado el cierre de esta fecha. Se revisan las últimas siete jornadas dos veces al día."));return;}
  const state={complete:"Cierre completo",pending_results:"Esperando resultados finales",needs_review:"Hay fuentes que requieren revisión",no_forecasts:"No hubo pronósticos guardados"}[report.status]||report.status;
  const playerCount=report.player_props?.graded_players;
  root.append(make("p",state+" · "+report.graded_games+" partidos evaluados · "+report.market_forecasts_scored+" predicciones de mercado."+(Number.isInteger(playerCount)?" · "+playerCount+" jugadores evaluados":"")));
  const detail=reports.get(report.date);
  if(!detail){void loadDay(report.date);root.append(make("p","Cargando partidos y pronósticos…"));}
  else if(detail.error)root.append(make("p","No se pudieron cargar los partidos. Recarga la página para volver a intentarlo."));
  else if(detail.loading)root.append(make("p","Cargando partidos y pronósticos…"));
  else {root.append(gameAuditTable(detail));root.append(make("p","+3 significa conseguir una ventaja de tres goles, no marcar tres goles en total. En cada línea, el porcentaje corresponde al pronóstico escrito, incluido NO. Ser primero en +3 es un mercado distinto."));root.append(gamesView(detail));}
  const technical=make("details");technical.append(make("summary","Métricas y aprendizaje"));
  const metrics=make("ul");
  for(const row of report.metrics||[])metrics.append(make("li",(names[row.market]||row.market)+": "+row.modal_correct+"/"+row.n+" en la opción más probable · Brier "+row.brier.toFixed(4)));
  if(metrics.children.length)technical.append(metrics);root.append(technical);
  root.append(make("p","Las predicciones repetidas no se cuentan varias veces. El aprendizaje se guarda como observaciones; los parámetros no cambian automáticamente."));
  const link=make("a","Ver informe y métricas completas");link.href="./data/nhl-postmortems/"+report.date+".json";link.target="_blank";link.rel="noopener noreferrer";root.append(link);
 }
 document.addEventListener("pulso:date-change",()=>{selected=null;render();});render();
 try{const response=await fetch("./data/nhl-postmortem-latest.json",{cache:"no-store"});if(!response.ok)throw Error("No publication");const data=await response.json();if(data.kind!=="nhl_postmortem_index"||!Array.isArray(data.days))throw Error("Invalid index");index=data;render();}catch{render();}
})();
