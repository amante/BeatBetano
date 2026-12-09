"use strict";
(() => {
  const panel=document.getElementById("forecast-evaluation-panel");
  if(!panel)return;
  const summary=panel.querySelector("[data-evaluation-summary]");
  const recent=panel.querySelector("[data-evaluation-recent]");
  const global=panel.querySelector("[data-evaluation-global]");
  const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;};
  const pct=value=>Number.isFinite(value)?(value*100).toLocaleString("es-CL",{maximumFractionDigits:1})+"%":"—";
  const dec=value=>Number.isFinite(value)?value.toFixed(4):"—";
  const date=value=>{const d=new Date(value);return Number.isNaN(d.valueOf())?"Hora no disponible":new Intl.DateTimeFormat("es-CL",{timeZone:"America/Santiago",dateStyle:"short",timeStyle:"short"}).format(d);};
  const sports={nba:"NBA",nhl:"NHL",nfl:"NFL",soccer:"Fútbol",tennis:"Tenis"};
  const stages={initial:"Inicial",update:"Actualización",final_pregame:"Pregame final"};
  const teams={nba:{BOS:"Boston Celtics",NYK:"New York Knicks",NYK:"New York Knicks",LAL:"Los Angeles Lakers",GSW:"Golden State Warriors",DEN:"Denver Nuggets",HOU:"Houston Rockets",PHI:"Philadelphia 76ers",MIN:"Minnesota Timberwolves",SAC:"Sacramento Kings",OKC:"Oklahoma City Thunder",MIA:"Miami Heat",ORL:"Orlando Magic",CLE:"Cleveland Cavaliers",CHI:"Chicago Bulls",ATL:"Atlanta Hawks",MIL:"Milwaukee Bucks",TOR:"Toronto Raptors",MEM:"Memphis Grizzlies",POR:"Portland Trail Blazers",NOP:"New Orleans Pelicans",UTA:"Utah Jazz",IND:"Indiana Pacers",DET:"Detroit Pistons",BKN:"Brooklyn Nets",CHA:"Charlotte Hornets",PHX:"Phoenix Suns",DAL:"Dallas Mavericks",LAC:"LA Clippers",SAS:"San Antonio Spurs",WAS:"Washington Wizards"},nhl:{BOS:"Boston Bruins",BUF:"Buffalo Sabres",CAR:"Carolina Hurricanes",CBJ:"Columbus Blue Jackets",CGY:"Calgary Flames",CHI:"Chicago Blackhawks",COL:"Colorado Avalanche",DAL:"Dallas Stars",DET:"Detroit Red Wings",EDM:"Edmonton Oilers",FLA:"Florida Panthers",LAK:"Los Angeles Kings",MIN:"Minnesota Wild",MTL:"Montreal Canadiens",NJD:"New Jersey Devils",NSH:"Nashville Predators",NYI:"New York Islanders",NYR:"New York Rangers",OTT:"Ottawa Senators",PHI:"Philadelphia Flyers",PIT:"Pittsburgh Penguins",SEA:"Seattle Kraken",SJS:"San Jose Sharks",STL:"St. Louis Blues",TBL:"Tampa Bay Lightning",TOR:"Toronto Maple Leafs",UTA:"Utah Mammoth",VAN:"Vancouver Canucks",VGK:"Vegas Golden Knights",WPG:"Winnipeg Jets",WSH:"Washington Capitals",ANA:"Anaheim Ducks"},nfl:{ARI:"Arizona Cardinals",ATL:"Atlanta Falcons",BAL:"Baltimore Ravens",BUF:"Buffalo Bills",CAR:"Carolina Panthers",CHI:"Chicago Bears",CIN:"Cincinnati Bengals",CLE:"Cleveland Browns",DAL:"Dallas Cowboys",DEN:"Denver Broncos",DET:"Detroit Lions",GB:"Green Bay Packers",HOU:"Houston Texans",IND:"Indianapolis Colts",JAX:"Jacksonville Jaguars",KC:"Kansas City Chiefs",LV:"Las Vegas Raiders",LAC:"Los Angeles Chargers",LAR:"Los Angeles Rams",MIA:"Miami Dolphins",MIN:"Minnesota Vikings",NE:"New England Patriots",NO:"New Orleans Saints",NYG:"New York Giants",NYJ:"New York Jets",PHI:"Philadelphia Eagles",PIT:"Pittsburgh Steelers",SF:"San Francisco 49ers",SEA:"Seattle Seahawks",TB:"Tampa Bay Buccaneers",TEN:"Tennessee Titans",WAS:"Washington Commanders"}};
  const team=(sport,id)=>teams[sport]?.[id]||String(id||"Equipo");
  const marketLine=probs=>{
    if(!probs)return "Probabilidad no disponible";
    return Object.entries(probs).map(([k,v])=>({home:"L",draw:"E",away:"V"}[k]||k)+": "+pct(v)).join(" · ");
  };
  const render=(data)=>{
    if(!data||data.kind!=="sealed_forecast_outcome_evaluation"||!Array.isArray(data.groups))throw new Error("Formato de evaluación inválido");
    const scored=(data.evaluations||[]).filter(row=>row.evaluation_status==="scored");
    const scoredCount=scored.length||data.groups.reduce((total,group)=>total+(group.metrics?.n||0),0);
    summary.replaceChildren(
      el("span",`Pronósticos evaluados: ${scoredCount}`,"forecast-evaluation-pill"),
      el("span",`Pendientes: ${data.coverage?.pending_forecasts??0}`,"forecast-evaluation-pill"),
      el("span",`Cadenas verificadas: ${data.coverage?.verified_chains??0}`,"forecast-evaluation-pill")
    );
    if(!scored.length){
      recent.replaceChildren(el("p","Todavía no hay pares por partido en esta publicación. Las métricas agrupadas están disponibles abajo; la siguiente corrida publicará el detalle congelado.","forecast-evaluation-empty"));
    }else{
      const rows=[...scored].sort((a,b)=>Date.parse(b.start_utc)-Date.parse(a.start_utc)).slice(0,20);
      recent.replaceChildren(...rows.map(row=>{
        const card=el("article",undefined,"forecast-evaluation-game");
        const parts=row.participants||[];
        const home=parts[0],away=parts[1];
        const top=el("div",undefined,"forecast-evaluation-game__top");
        top.append(el("strong",`${team(row.sport,home)} — ${team(row.sport,away)}`),el("span",row.scoring.correct?"Acierto":"Fallo",row.scoring.correct?"is-correct":"is-wrong"));
        card.append(top);
        card.append(el("p",`${sports[row.sport]||row.sport.toUpperCase()} · ${date(row.start_utc)} · ${stages[row.stage]||row.stage} · ${row.model_version}`,"forecast-evaluation-meta"));
        card.append(el("p","Predicción: "+marketLine(row.probabilities),"forecast-evaluation-line"));
        const result=row.result||{};
        card.append(el("p",`Resultado: ${result.home_score??"—"} — ${result.away_score??"—"} · ganador: ${({home:"Local",away:"Visita",draw:"Empate"})[result.winner]||"—"}`,"forecast-evaluation-line"));
        card.append(el("small",`Brier ${dec(row.scoring.brier)} · Log loss ${dec(row.scoring.log_loss)} · fuente: ${result.source_provider||"sin proveedor"}`,"forecast-evaluation-meta"));
        const history=el("details",undefined,"forecast-evaluation-revisions");
        history.append(el("summary",`Evolución guardada · ${row.revision_history?.length||0} revisión(es)`));
        for(const revision of row.revision_history||[]){
          const marker=revision.selected_for_scoring?" · evaluada":"";
          history.append(el("p",`R${revision.revision} · ${stages[revision.stage]||revision.stage} · ${date(revision.as_of_utc)} · ${marketLine(revision.probabilities)}${marker}`,"forecast-evaluation-meta"));
        }
        card.append(history);
        const proof=el("details",undefined,"forecast-evaluation-revisions");
        proof.append(el("summary","Emisión congelada y fuente del resultado"));
        proof.append(el("p",`Corte de predicción: ${date(row.prediction_as_of_utc)} · emisión: ${date(row.emitted_at_utc)}`,"forecast-evaluation-meta"));
        proof.append(el("p",`Snapshot: ${row.snapshot_sha256||"sin hash"}`,"forecast-evaluation-meta"));
        proof.append(el("p",`Resultado: ${result.source_provider||"proveedor sin nombre"} · ID ${result.source_event_id||"sin ID"} · registro ${result.source_record_sha256||"sin hash"}`,"forecast-evaluation-meta"));
        if(result.observed_at_utc)proof.append(el("p","Resultado capturado: "+date(result.observed_at_utc),"forecast-evaluation-meta"));
        if(typeof result.source_url==="string"&&/^https:\/\//i.test(result.source_url)){
          const link=el("a","Abrir fuente del resultado","forecast-evaluation-meta");link.href=result.source_url;link.target="_blank";link.rel="noopener noreferrer";proof.append(link);
        }
        card.append(proof);
        return card;
      }));
    }
    const globalRows=[];
    for(const group of data.groups){
      for(const [season,metrics] of Object.entries(group.by_season||{})){
        globalRows.push({sport:group.sport,version:group.model_version,stage:group.stage,season,metrics});
      }
    }
    globalRows.sort((a,b)=>a.sport.localeCompare(b.sport)||b.season.localeCompare(a.season)||a.version.localeCompare(b.version)||a.stage.localeCompare(b.stage));
    if(!globalRows.length){global.replaceChildren(el("p","Todavía no hay resultados globales evaluados.","forecast-evaluation-empty"));return;}
    const table=el("table",undefined,"forecast-evaluation-table");
    const head=el("thead"),header=el("tr");
    for(const label of ["Deporte","Temporada","Versión","Etapa","N","Acierto","Brier","Log loss"])header.append(el("th",label));
    head.append(header);table.append(head);
    const body=el("tbody");
    for(const row of globalRows){
      const tr=el("tr");
      for(const value of [sports[row.sport]||row.sport.toUpperCase(),row.season,row.version,stages[row.stage]||row.stage,String(row.metrics.n),pct(row.metrics.accuracy),dec(row.metrics.brier),dec(row.metrics.log_loss)])tr.append(el("td",value));
      body.append(tr);
    }
    table.append(body);global.replaceChildren(table);
  };
  fetch("./data/forecast-evaluation-latest.json",{cache:"no-store"})
    .then(response=>{if(!response.ok)throw new Error("HTTP "+response.status);return response.json();})
    .then(render)
    .catch(()=>summary.replaceChildren(el("p","No se pudo cargar la evaluación prospectiva más reciente.","forecast-evaluation-empty")));
})();
