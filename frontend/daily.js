"use strict";
const $=id=>document.getElementById(id);
const SPORTS={nba:"NBA",nfl:"NFL",nhl:"NHL",soccer:"Fútbol",tennis:"Tenis"};
const qs=new URLSearchParams(location.search),sport=qs.get("sport");
if(!Object.hasOwn(SPORTS,sport)){location.replace("./index.html");throw Error("Seleccione una disciplina desde la portada");}
// Shared markup is owned by one discipline; keep it out of every other route.
document.querySelectorAll('[data-sport-only]').forEach(panel=>{
 const visible=panel.dataset.sportOnly===sport;
 panel.hidden=!visible;panel.style.display=visible?"":"none";
});
const title=SPORTS[sport];
const NHL_TEAMS={ANA:"Anaheim Ducks",BOS:"Boston Bruins",BUF:"Buffalo Sabres",CAR:"Carolina Hurricanes",CBJ:"Columbus Blue Jackets",CGY:"Calgary Flames",CHI:"Chicago Blackhawks",COL:"Colorado Avalanche",DAL:"Dallas Stars",DET:"Detroit Red Wings",EDM:"Edmonton Oilers",FLA:"Florida Panthers",LAK:"Los Angeles Kings",MIN:"Minnesota Wild",MTL:"Montreal Canadiens",NJD:"New Jersey Devils",NSH:"Nashville Predators",NYI:"New York Islanders",NYR:"New York Rangers",OTT:"Ottawa Senators",PHI:"Philadelphia Flyers",PIT:"Pittsburgh Penguins",SEA:"Seattle Kraken",SJS:"San Jose Sharks",STL:"St. Louis Blues",TBL:"Tampa Bay Lightning",TOR:"Toronto Maple Leafs",UTA:"Utah Mammoth",VAN:"Vancouver Canucks",VGK:"Vegas Golden Knights",WPG:"Winnipeg Jets",WSH:"Washington Capitals"};
const NBA_TEAMS={ATL:{name:"Atlanta Hawks",id:1610612737},BOS:{name:"Boston Celtics",id:1610612738},BKN:{name:"Brooklyn Nets",id:1610612751},CHA:{name:"Charlotte Hornets",id:1610612766},CHI:{name:"Chicago Bulls",id:1610612741},CLE:{name:"Cleveland Cavaliers",id:1610612739},DAL:{name:"Dallas Mavericks",id:1610612742},DEN:{name:"Denver Nuggets",id:1610612743},DET:{name:"Detroit Pistons",id:1610612765},GSW:{name:"Golden State Warriors",id:1610612744},HOU:{name:"Houston Rockets",id:1610612745},IND:{name:"Indiana Pacers",id:1610612754},LAC:{name:"LA Clippers",id:1610612746},LAL:{name:"Los Angeles Lakers",id:1610612747},MEM:{name:"Memphis Grizzlies",id:1610612763},MIA:{name:"Miami Heat",id:1610612748},MIL:{name:"Milwaukee Bucks",id:1610612749},MIN:{name:"Minnesota Timberwolves",id:1610612750},NOP:{name:"New Orleans Pelicans",id:1610612740},NYK:{name:"New York Knicks",id:1610612752},OKC:{name:"Oklahoma City Thunder",id:1610612760},ORL:{name:"Orlando Magic",id:1610612753},PHI:{name:"Philadelphia 76ers",id:1610612755},PHX:{name:"Phoenix Suns",id:1610612756},POR:{name:"Portland Trail Blazers",id:1610612757},SAC:{name:"Sacramento Kings",id:1610612758},SAS:{name:"San Antonio Spurs",id:1610612759},TOR:{name:"Toronto Raptors",id:1610612761},UTA:{name:"Utah Jazz",id:1610612762},WAS:{name:"Washington Wizards",id:1610612764}};
const NBA_ALIASES={NY:"NYK",NO:"NOP",SA:"SAS",UTAH:"UTA",WSH:"WAS",GS:"GSW"};
const NFL_TEAMS={ARI:"Arizona Cardinals",ATL:"Atlanta Falcons",BAL:"Baltimore Ravens",BUF:"Buffalo Bills",CAR:"Carolina Panthers",CHI:"Chicago Bears",CIN:"Cincinnati Bengals",CLE:"Cleveland Browns",DAL:"Dallas Cowboys",DEN:"Denver Broncos",DET:"Detroit Lions",GB:"Green Bay Packers",HOU:"Houston Texans",IND:"Indianapolis Colts",JAX:"Jacksonville Jaguars",KC:"Kansas City Chiefs",LV:"Las Vegas Raiders",LAC:"Los Angeles Chargers",LAR:"Los Angeles Rams",MIA:"Miami Dolphins",MIN:"Minnesota Vikings",NE:"New England Patriots",NO:"New Orleans Saints",NYG:"New York Giants",NYJ:"New York Jets",PHI:"Philadelphia Eagles",PIT:"Pittsburgh Steelers",SF:"San Francisco 49ers",SEA:"Seattle Seahawks",TB:"Tampa Bay Buccaneers",TEN:"Tennessee Titans",WSH:"Washington Commanders"};
const teamKey=value=>Array.from(String(value||"").normalize("NFD")).filter(ch=>ch.codePointAt(0)<768||ch.codePointAt(0)>879).join("").toLowerCase().replaceAll(".","").trim().split(" ").filter(Boolean).join(" ");
function teamInfo(raw,league=sport){
 const value=String(raw||""),code=value.toUpperCase();
 if(league==="nhl"){
  const found=NHL_TEAMS[code]?code:Object.keys(NHL_TEAMS).find(k=>teamKey(NHL_TEAMS[k])===teamKey(value));
  return found?{code:found,name:NHL_TEAMS[found],logo:"https://assets.nhle.com/logos/nhl/svg/"+found+"_light.svg"}:{code:"",name:value,logo:""};
 }
 if(league==="nba"){
  const resolved=NBA_ALIASES[code]||code;
  let found=NBA_TEAMS[resolved]?resolved:Object.keys(NBA_TEAMS).find(k=>teamKey(NBA_TEAMS[k].name)===teamKey(value));
  if(!found)found=Object.keys(NBA_TEAMS).find(k=>teamKey(NBA_TEAMS[k].name.replace("LA ","Los Angeles "))===teamKey(value));
  return found?{code:found,name:NBA_TEAMS[found].name,logo:"https://cdn.nba.com/logos/nba/"+NBA_TEAMS[found].id+"/global/L/logo.svg"}:{code:"",name:value,logo:""};
 }
 if(league==="nfl"){
  let found=NFL_TEAMS[code]?code:Object.keys(NFL_TEAMS).find(k=>teamKey(NFL_TEAMS[k])===teamKey(value));
  if(!found)found=Object.keys(NFL_TEAMS).find(k=>teamKey(NFL_TEAMS[k])===teamKey(value.replace("Las Vegas","Las Vegas")));
  return found?{code:found,name:NFL_TEAMS[found],logo:"https://a.espncdn.com/i/teamlogos/nfl/500/"+found.toLowerCase()+".png"}:{code:"",name:value,logo:""};
 }
 return {code:"",name:value,logo:""};
}
function appendTeam(row,raw,side,league,providedLogo,probability,probabilityRole){
 const info=teamInfo(raw,league),team=make("span",undefined,"daily-team daily-team-"+side);
 team.setAttribute?.("aria-label",info.name);
 const mark=make("span",undefined,"daily-team-logo");
 const initials=info.name.split(" ").filter(Boolean).map(x=>x[0]).slice(0,2).join("").toUpperCase();
 mark.append(make("span",initials,"daily-team-initials"));
 const source=providedLogo||info.logo;
 if(source&&/^https:\/\//i.test(source)){
  const img=document.createElement("img");img.src=source;img.alt="";img.loading="lazy";img.decoding="async";
  img.addEventListener?.("error",()=>img.remove(),{once:true});mark.append(img);
 }
 team.append(mark,make("span",info.name,"daily-team-name"));
 if(league==="nfl"&&probability!=null&&Number.isFinite(Number(probability))){
  const role=probabilityRole==="experimental"?"EXP. Elo":"BASE";
  const badge=make("span",role+" "+(Number(probability)*100).toFixed(1).replace(".",",")+"%","daily-probability is-"+(probabilityRole||"base"));
  badge.setAttribute("aria-label",(probabilityRole==="experimental"?"Probabilidad experimental de Elo histórico: ":"Probabilidad base: ")+(Number(probability)*100).toFixed(1)+" por ciento");
  team.append(badge);
 }
 row.append(team);return info;
}
function matchState(g,options={}){
 const status=String(g.status||"").toUpperCase(),hasScore=g.away_score!=null&&g.home_score!=null;
 const supplied=options.stateText||"";
 if(hasScore){
  const label=g.completed||/final/i.test(supplied)?"Final":/en juego|intermedio|entretiempo/i.test(supplied)?"En juego":"";
  return String(g.away_score)+" : "+String(g.home_score)+(label?" · "+label:"");
 }
 if(supplied)return supplied;
 if(g.completed||["FINAL","OFF","STATUS_FINAL"].includes(status))return "Finalizado";
 return ({FUT:"Por comenzar",PRE:"Por comenzar",SCHEDULED:"Por comenzar",STATUS_SCHEDULED:"Por comenzar",LIVE:"En juego",CRIT:"En juego",STATUS_IN_PROGRESS:"En juego",STATUS_HALFTIME:"Entretiempo",STATUS_POSTPONED:"Aplazado",POSTPONED:"Aplazado",STATUS_CANCELED:"Cancelado",STATUS_DELAYED:"Demorado"}[status]||g.status||"Programado");
}
function makeMatchRow(g,options={}){
 const league=options.sport||g.sport||sport,row=make("article",undefined,"daily-match daily-match-card");
 if(row.dataset)row.dataset.sport=league;
 const time=Number.isFinite(Date.parse(g.start_utc))?new Intl.DateTimeFormat("es-CL",{timeZone:"America/Santiago",hour:"2-digit",minute:"2-digit"}).format(new Date(g.start_utc)):"Hora no disponible";
 row.append(make("time",time,"daily-time"));
 const away=appendTeam(row,g.away,"away",league,g.away_logo||g.awayLogo||g.away_badge,g.away_probability,g.away_probability_role);
 row.append(make("span","—","daily-match-versus"));
 const home=appendTeam(row,g.home,"home",league,g.home_logo||g.homeLogo||g.home_badge,g.home_probability,g.home_probability_role);
 const state=make("span",matchState(g,options),"daily-state");
 const text=state.textContent.toLowerCase();if(text.includes("en juego")||text.includes("entretiempo"))state.classList?.add("is-live");if(text.includes("final")||g.completed)state.classList?.add("is-final");
 row.append(state);
 if(league==="nhl"&&g.id!=null&&row.dataset){row.dataset.nhlId=String(g.id).replace(/^nhl[-_:]/,"");row.dataset.home=home.code||String(g.home);row.dataset.away=away.code||String(g.away);}
 else if(league!=="nhl"&&text.includes("en juego")&&g.home_score==null&&g.away_score==null)row.append(make("small","Marcador en vivo no disponible; se conserva la última información del calendario.","live-note"));
 return row;
}
if(typeof window!=="undefined")window.PulsoCalendar={makeMatchRow,teamInfo,matchState};
const localDay=()=>new Intl.DateTimeFormat("en-CA",{timeZone:"America/Santiago",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date());
const usDay=()=>new Intl.DateTimeFormat("en-CA",{timeZone:"America/New_York",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date());
const jornadaDayOf=g=>sport==="nhl"?(g.schedule_date||new Intl.DateTimeFormat("en-CA",{timeZone:"America/New_York",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date(g.start_utc))):dayOf(g.start_utc);
const previousDay=d=>{const x=new Date(d+"T12:00:00Z");x.setUTCDate(x.getUTCDate()-1);return x.toISOString().slice(0,10);};
const dayOf=utc=>new Intl.DateTimeFormat("en-CA",{timeZone:"America/Santiago",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date(utc));
const make=(tag,content,cls)=>{const el=document.createElement(tag);if(content!==undefined)el.textContent=content;if(cls)el.className=cls;return el;};
let snapshot=null,history=[],predictions=[],runtime={},feedFailure="",nhlCalendar=null,nbaPublication=null,nflPublication=null;
function isGame(g){return g&&g.sport===sport&&g.id!=null&&g.start_utc&&g.home&&g.away;}
function result(g){if(!g.completed)return null;const a=Number(g.away_score),h=Number(g.home_score);if(g.home_score==null||g.away_score==null||!Number.isFinite(a)||!Number.isFinite(h))return null;return h>a?"home":h<a?"away":"draw";}
function checkPick(p,g){
 return String(p.game_id??p.event_id)===String(g.id)&&p.sport===g.sport&&p.market==="winner"&&["home","away","draw"].includes(p.pick)&&
 p.odds_used_in_model===false&&p.point_in_time_sources_verified===true&&
 Boolean(p.model_version)&&Number.isFinite(Date.parse(p.prediction_as_of_utc))&&
 Date.parse(p.prediction_as_of_utc)<Date.parse(g.start_utc);
}
function scored(){
 const map=new Map(history.filter(isGame).map(g=>[g.id+"",g])),seen=new Set(),out=[];
 for(const p of predictions){
  const id=String(p.game_id??p.event_id??"");const g=map.get(id);
  if(!g||!checkPick(p,g)||result(g)===null)continue;
  const key=id+":"+(p.market||"")+":"+p.model_version;
  if(seen.has(key))continue;seen.add(key);
  out.push({game:g,pick:p.pick,actual:result(g),won:p.pick===result(g)});
 }
 return out;
}
function stats(){
 const wins=scored().filter(x=>x.won).length,total=scored().length;
 const values=[total,total?((wins/total)*100).toFixed(1)+" %":"—",wins,total-wins];
 const labels=["PREDICCIONES TOTALES EVALUADAS","PORCENTAJE DE ACIERTO","GANADAS","PERDIDAS"];
 $("daily-stats").replaceChildren(...labels.map((label,i)=>{const card=make("article",undefined,"metric");card.append(make("span",label),make("strong",String(values[i])));return card;}));
 const date=previousDay($("daily-date").value);$("yesterday-label").textContent="Resultado de predicciones · "+date;
 const yesterday=scored().filter(x=>jornadaDayOf(x.game)===date),root=$("yesterday-results");
 root.replaceChildren();
 if(!yesterday.length)root.append(make("p","No hay predicciones verificadas y resueltas del día anterior.","daily-empty"));
 for(const x of yesterday)root.append(make("div",x.game.away+" — "+x.game.home+" | "+(x.won?"✓ Ganada":"✕ Perdida")+" | Predicción: "+x.pick+" | Resultado: "+x.actual,"daily-match"));
}
function selectedSnapshot(){
 const date=$("daily-date").value;
 if(sport==="nhl"&&nhlCalendar?.included_dates?.includes(date))return nhlCalendar;
 if(sport==="nba"&&Array.isArray(nbaPublication?.predictions)){
  const games=new Map((snapshot?.games||[]).filter(isGame).map(g=>[String(g.id),g]));
  for(const p of nbaPublication.predictions){
   const id=String(p.game_id),current=games.get(id),home=teamInfo(p.home_team,"nba"),away=teamInfo(p.away_team,"nba");
   games.set(id,{...(current||{}),id,sport:"nba",home:home.name||p.home_team,away:away.name||p.away_team,start_utc:p.tipoff_utc,status:current?.completed?current.status:current?.status||"STATUS_SCHEDULED",completed:Boolean(current?.completed),source:current?.source||"Captura automática NBA",source_event_id:id});
  }
  return {...(snapshot||{}),games:[...games.values()]};
 }
 if(sport==="nfl"&&nflPublication?.kind==="nfl_pregame_input_inventory_v1"&&Array.isArray(nflPublication.games)){
  const games=new Map((snapshot?.games||[]).map(g=>[String(g.id),g]));
  for(const p of nflPublication.games){
   const id=String(p.event_id),current=games.get(id);
   const elo=(p.groups||[]).flatMap(group=>group.rows||[]).find(row=>row.label==="Elo histórico")?.value||{};
   const homeName=p.home_name||teamInfo(p.home,"nfl").name||p.home;
   const awayName=p.away_name||teamInfo(p.away,"nfl").name||p.away;
   games.set(id,{...(current||{}),id,sport:"nfl",home:homeName,away:awayName,home_code:p.home,away_code:p.away,start_utc:p.start_utc,status:current?.completed?current.status:current?.status||"STATUS_SCHEDULED",completed:Boolean(current?.completed),home_probability:elo.home_probability,away_probability:elo.away_probability,home_probability_role:"experimental",away_probability_role:"experimental",source:"Corrida NFL · "+nflPublication.run_id,source_event_id:id});
  }
  const included_dates=[...new Set([...(snapshot?.included_dates||[]),...nflPublication.games.map(game=>dayOf(game.start_utc))])];
  return {...(snapshot||{}),games:[...games.values()],included_dates};
 }
 return snapshot;
}
function selectedDateKnown(){const source=selectedSnapshot();return Boolean(source?.included_dates?.includes($("daily-date").value)||(source?.games||[]).some(g=>isGame(g)&&jornadaDayOf(g)===$("daily-date").value));}
function activeGames(){return(selectedSnapshot()?.games||[]).filter(g=>isGame(g)&&jornadaDayOf(g)===$("daily-date").value).sort((a,b)=>a.start_utc.localeCompare(b.start_utc));}
function nhlSummary(games){
 const root=$("nhl-day-summary");if(!root)return;
 const pending=games.filter(g=>!g.completed&&Date.parse(g.start_utc)>Date.now());
 root.replaceChildren(...[games.length+" en la jornada",pending.length+" por comenzar",games.filter(g=>["LIVE","CRIT","STATUS_IN_PROGRESS"].includes(g.status)).length+" en juego",games.filter(g=>g.completed).length+" finalizados"].map(text=>make("span",text,"nhl-summary-chip")));
 $("nhl-pending-summary").textContent=pending.length?pending.length+" encuentro"+(pending.length===1?"":"s")+" pendiente"+(pending.length===1?"":"s")+" de comenzar.":"No hay encuentros pendientes para esta fecha.";
}
function renderGames(){
 const games=activeGames(),root=$("daily-results"),source=selectedSnapshot(),known=selectedDateKnown();root.replaceChildren();
 $("daily-label").textContent=sport==="nhl"?title+" · Jornada EE. UU. "+$("daily-date").value+" · "+games.length+" partidos · horas de Chile":title+" · "+$("daily-date").value+" · "+games.length+" partidos";
 if(!games.length){
  const message=known
   ?(sport==="nhl"||sport==="nba"?"No hay partidos programados hoy ("+title+" · "+$("daily-date").value+").":"No hay partidos programados para esta fecha.")
   :"El calendario de esta fecha aún no está publicado. Elige una fecha disponible.";
  root.append(make("p",message,"daily-empty"));
 }
 const grouped=new Map();
 for(const g of games){
  const country=sport==="soccer"?(g.country||"País no identificado"):null;
  const league=sport==="soccer"?(g.league||"Liga no identificada"):sport==="tennis"?(g.league||g.competition||"Circuito"):"Partidos";
  const key=sport==="soccer"?country+" / "+league:league;
  if(!grouped.has(key))grouped.set(key,[]);
  grouped.get(key).push(g);
 }
 for(const [group,items] of grouped){
  const sec=make("section",undefined,"daily-group");if(group!=="Partidos")sec.append(make("h3",group));
  for(const g of items){
   const row=makeMatchRow(g);
   if(sport==="nfl"&&window.PulsoNflInputs){
    const card=make("div",undefined,"nfl-calendar-match");card.append(row);
    window.PulsoNflInputs.append(card,{event_id:g.id,participants:[g.home_code,g.away_code],start_utc:g.start_utc});sec.append(card);
   }else sec.append(row);
  }root.append(sec);
 }
 const errors=(source?.errors||[]).filter(x=>x.sport===sport);
 const feedSource=sport==="nfl"&&nflPublication?"NFL · corrida #"+nflPublication.run_id:source?.source;
 const feedAsOf=sport==="nfl"&&nflPublication?nflPublication.generated_at_utc:source?.as_of_utc;
 $("feed-message").textContent=source
 ? "Fuente: "+(feedSource?feedSource+" · ":"")+feedAsOf+(errors.length?" · "+errors.length+" errores en fuentes. Cobertura posiblemente incompleta.":" · Calendario de la corrida. NHL/NBA y demás feeds conservan su captura propia.")+(sport==="nfl"?" · Elo exploratorio; no certificado ni ajustado por lesiones.":"")
 : "No se pudo cargar el calendario. "+feedFailure;
 if(sport==="soccer"){
  const coverage=source?.soccer_feeds_by_date?.[$("daily-date").value];
  if(Array.isArray(coverage)){
   const verified=coverage.filter(c=>c.complete===true).length;
   const active=coverage.filter(c=>c.predictor_status==="existing_base_candidate").length;
   $("feed-message").textContent+=" · Fútbol: "+verified+"/"+coverage.length+" fuentes verificadas para esta fecha; "+active+" competición con BASE existente. Las demás son solo calendario.";
  }
 }
 nhlSummary(games);renderSelection(games);stats();
 if(sport==="nhl"){
  const date=$("daily-date").value;
  $("run-simulation").disabled=!known||!games.some(g=>!g.completed&&Date.parse(g.start_utc)>Date.now());
  $("run-simulation").textContent="Ejecutar jornada · "+date;
  if(!known&&$("nhl-pending-summary"))$("nhl-pending-summary").textContent="Calendario no disponible para "+date+". No se puede ejecutar todavía.";
  if($("nhl-selected-date"))$("nhl-selected-date").textContent=new Date(date+"T12:00:00Z").toLocaleDateString("es-CL",{timeZone:"UTC",weekday:"long",day:"numeric",month:"long"});
  document.dispatchEvent(new CustomEvent("pulso:date-change",{detail:{date,known}}));
 }
}
function renderSelection(games){
 const root=$("simulation-games");root.replaceChildren();
 const radio=document.querySelector('input[name="simulation-scope"]:checked');
 $("simulation-selection").hidden=radio?.value!=="selected";
 for(const g of games){
  if(g.completed||Date.parse(g.start_utc)<=Date.now())continue;
  const label=make("label",undefined,"selection-item"),check=document.createElement("input");
  check.type="checkbox";check.value=String(g.id);check.name="chosen-game";
  label.append(check,make("span",g.away+" — "+g.home+(sport==="soccer"?" · "+(g.country||"")+" / "+(g.league||""):"")));
  root.append(label);
 }
 if(!root.children.length)root.append(make("p","No existen partidos pendientes de inicio para seleccionar.","daily-empty"));
}
async function runSimulation(){
 const candidates=activeGames().filter(g=>!g.completed&&Date.parse(g.start_utc)>Date.now());
 const scope=document.querySelector('input[name="simulation-scope"]:checked').value;
 const selected=new Set([...document.querySelectorAll('input[name="chosen-game"]:checked')].map(x=>x.value));
 const games=scope==="all"?candidates:candidates.filter(g=>selected.has(String(g.id)));
 const status=$("simulation-status");
 if(!games.length){status.textContent="Selecciona al menos un encuentro que aún no haya comenzado.";return;}
 if(sport==="nhl"&&scope!=="all"){status.textContent="El workflow NHL actual solo admite la jornada completa. Selecciona «Todos los partidos».";return;}
 if(!runtime.simulation_endpoint){status.textContent="Ejecución protegida aún no configurada. Utiliza el enlace a GitHub Actions en el panel NHL.";return;}
 const url=new URL(runtime.simulation_endpoint,location.href);
 const authorizedOrigin=runtime.simulation_endpoint_origin || location.origin;
 if(url.protocol!=="https:"||url.origin!==authorizedOrigin||url.pathname!=="/api/nhl/run"||url.username||url.password||url.search||url.hash||sport!=="nhl"){
  status.textContent="Endpoint de ejecución no autorizado.";return;
 }
 const today=sport==="nhl"?usDay():localDay(),last=new Date(today+"T12:00:00Z");last.setUTCDate(last.getUTCDate()+7);
 if($("daily-date").value<today||$("daily-date").value>last.toISOString().slice(0,10)){
  status.textContent=sport==="nhl"?"Selecciona una jornada oficial NHL entre hoy y siete días más (fecha de EE. UU.; horarios mostrados en Chile).":"Selecciona una fecha entre hoy y siete días más (hora de Santiago).";return;
 }
 const button=$("run-simulation");button.disabled=true;status.textContent="Solicitando ejecución protegida…";
 try{
  const response=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},credentials:"include",redirect:"error",
   body:JSON.stringify({sport,date:$("daily-date").value,scope,event_ids:games.map(g=>String(g.id))})});
  if(response.status===401||response.status===403)throw Error("Autenticación requerida o acceso denegado");
  if(!response.ok)throw Error("El servicio respondió HTTP "+response.status);
  if(!(response.headers.get("Content-Type")||"").includes("application/json"))throw Error("El servicio no devolvió una confirmación JSON");
  const data=await response.json();status.textContent=data.accepted?"Solicitud aceptada por GitHub Actions. Comprueba la ejecución en el enlace del panel NHL; todavía no hay resultado.":"No se confirmó la solicitud.";
 }catch(err){
  status.textContent="No se confirmó la ejecución. "+err.message+". Inicia sesión en Cloudflare Access y vuelve aquí. Si persiste, revisa CORS y cookies entre sitios. No reintentes automáticamente: comprueba primero GitHub Actions. ";
  const login=make("a","Iniciar sesión en Cloudflare Access");login.href=url.href;login.target="_blank";login.rel="noopener noreferrer";status.append(login);
 }finally{button.disabled=false;}
}
function nhlScheduleSnapshot(slate){
 if(sport!=="nhl"||slate?.kind!=="nhl_daily_complete_slate_274"||!Array.isArray(slate.games)||!slate.schedule_captured_at)return null;
 const games=slate.games.filter(g=>g.game_id&&g.home&&g.away&&Number.isFinite(Date.parse(g.start_utc))).map(g=>({
  id:String(g.game_id),sport:"nhl",home:g.home,away:g.away,start_utc:g.start_utc,schedule_date:g.schedule_date||new Intl.DateTimeFormat("en-CA",{timeZone:"America/New_York",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date(g.start_utc)),
  completed:["OFF","FINAL"].includes(g.game_state_at_capture),status:g.game_state_at_capture||"Estado no disponible"
 }));
 return {games,included_dates:[...new Set(games.map(g=>g.schedule_date))].sort(),as_of_utc:slate.schedule_captured_at,errors:[],source:"Calendario oficial NHL publicado"};
}
function renderCertificationReadiness(report){
 const root=$("certification-readiness");if(!root)return;
 root.replaceChildren();
 if(!report||!Array.isArray(report.models)){root.textContent="Aún no se publicó el informe de evidencia.";return;}
 const rows=report.models.filter(item=>item.sport===sport);
 if(!rows.length){root.textContent="Todavía no hay pronósticos evaluados para este deporte.";return;}
 const labels={
  two_independent_seasons_and_temporal_holdout_not_provided:"Falta una prueba temporal en dos temporadas independientes.",
  paired_baseline_and_ablation_walk_forward_not_provided:"Falta comparar, en los mismos partidos, el modelo base y las variables añadidas.",
  training_data_and_model_code_lineage_not_attested:"Falta la trazabilidad verificable del código y datos de entrenamiento.",
  independent_source_and_reliability_review_not_attested:"Falta la revisión independiente de fuentes, filtraciones temporales y calibración.",
  certification_evidence_packet_missing:"Todavía no existe un expediente de certificación para esta versión.",
  model_lineage_incomplete:"Falta identificar el código y la huella de los datos con su fecha de corte.",
  prospective_holdout_sample_incomplete:"La cohorte prospectiva sigue reuniendo partidos asentados: se requieren 100 por temporada en al menos dos temporadas."
 };
 for(const item of rows){
  const card=document.createElement("article");card.className="certification-model";
  const heading=document.createElement("h4");heading.textContent=item.model_version;
  const summary=document.createElement("p");summary.textContent=(item.eligible_for_certification_review?"Listo para revisión humana · ":"Revisión pendiente · ")+item.scored_forecasts+" resultados evaluados";
  card.append(heading,summary);
  const seasons=Object.entries(item.holdout_by_season||{});
  if(seasons.length){
   const holdout=document.createElement("p");holdout.className="certification-holdout";
   holdout.textContent="Muestra prospectiva · "+(item.holdout_frozen_forecasts||0)+" partidos congelados · "+seasons.map(([season,counts])=>season+": "+(counts.settled_forecasts_scored||0)+"/100 resultados").join(" · ");
   card.append(holdout);
  }
  const list=document.createElement("ul");
  for(const reason of item.blockers||[]){
   const li=document.createElement("li");li.textContent=labels[reason]||reason;list.append(li);
  }
  if(list.children.length)card.append(list);
  root.append(card);
 }
 const note=document.createElement("p");note.className="certification-note";
 note.textContent="Los resultados descriptivos no certifican el modelo. La aprobación requiere revisión humana; no se activa automáticamente.";
 root.append(note);
}
async function load(){
 $("daily-date").value=sport==="nhl"?usDay():localDay();
 // NBA has a separate frozen-cohort source; do not load the legacy shared feed.
 if(sport==="nba"){fetch("./data/certification-readiness-latest.json",{cache:"no-store"}).then(response=>response.ok?response.json():null).then(renderCertificationReadiness).catch(()=>renderCertificationReadiness(null));return;}
 const paths=["./data/daily.json","./data/history.json","./data/predictions.json","./data/runtime-config.json","./data/nhl-complete-slate-latest.json","./data/nhl-schedule.json","./data/certification-readiness-latest.json","./data/nfl-pregame-inputs-latest.json"];
 const requests=paths.map(async path=>{
  const response=await fetch(path,{cache:"no-store"});if(!response.ok)throw Error(path+" "+response.status);return response.json();
 });
 const allEntries=Promise.allSettled(requests);
 if(sport==="nhl"){
  $("daily-label").textContent="NHL · Cargando calendario oficial…";
  $("daily-results").replaceChildren(make("p","Cargando calendario oficial NHL…","daily-empty"));
  const [schedule]=await Promise.allSettled([requests[5]]);
  nhlCalendar=schedule.status==="fulfilled"&&schedule.value?.kind==="nhl_calendar"&&Array.isArray(schedule.value.games)&&Array.isArray(schedule.value.included_dates)?schedule.value:null;
  let slate=null;
  if(!nhlCalendar){
   const fallback=await Promise.allSettled([requests[4]]);
   slate=fallback[0].status==="fulfilled"?fallback[0].value:null;
  }
  snapshot=nhlCalendar?null:nhlScheduleSnapshot(slate);
  feedFailure=schedule.status==="rejected"?schedule.reason.message:"";
  renderGames();
 }
 const entries=await allEntries;
 const got=i=>entries[i].status==="fulfilled"?entries[i].value:null;
 const readiness=entries[6]?.status==="fulfilled"?entries[6].value:null;
 feedFailure=[0,...(sport==="nhl"?[4,5]:[])].map(i=>entries[i].status==="rejected"?entries[i].reason.message:"").filter(Boolean).join(" · ");
 nhlCalendar=got(5)?.kind==="nhl_calendar"&&Array.isArray(got(5).games)&&Array.isArray(got(5).included_dates)?got(5):null;
 snapshot=got(0)||nhlScheduleSnapshot(got(4));history=Array.isArray(got(1))?got(1):[];const p=got(2);
 predictions=Array.isArray(p)?p:Array.isArray(p?.predictions)?p.predictions:[];runtime=got(3)||{};nflPublication=got(7);
 renderCertificationReadiness(readiness);
 nbaPublication=sport==="nba"?got(7):null;
 if(sport==="nfl")await window.PulsoNflInputs?.ready;
 renderGames();
}
function changeDate(){
 const date=$("daily-date").value;
 if(!/^20\d{2}-\d{2}-\d{2}$/.test(date)||!Number.isFinite(Date.parse(date+"T12:00:00Z")))return;
 $("simulation-status").textContent="";if(sport==="nba")return;renderGames();
}
$("daily-date").addEventListener("change",changeDate);
document.querySelectorAll('input[name="simulation-scope"]').forEach(r=>r.addEventListener("change",()=>renderSelection(activeGames())));
$("run-simulation").addEventListener("click",runSimulation);
$("crumb").textContent=title.toUpperCase();
$("sport-nav").append(make("div",title,"nav active"));
const menuButton=$("menu");
const sidebar=typeof document.querySelector==="function"?document.querySelector(".sidebar"):null;
if(menuButton&&sidebar&&typeof document.addEventListener==="function"){
 function setMenuOpen(open,restoreFocus=false){
  sidebar.classList.toggle("open",open);
  menuButton.setAttribute("aria-expanded",String(open));
  if(open)sidebar.querySelector("[data-nav]")?.focus();
  else if(restoreFocus)menuButton.focus();
 }
 menuButton.addEventListener("click",()=>setMenuOpen(!sidebar.classList.contains("open")));
 document.addEventListener("keydown",event=>{
  if(event.key==="Escape"&&sidebar.classList.contains("open"))setMenuOpen(false,true);
 });
 window.PulsoNavigation={close:()=>setMenuOpen(false)};
}
load();
