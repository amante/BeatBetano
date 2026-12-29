(() => {
  "use strict";
  if (new URLSearchParams(location.search).get("sport") !== "soccer") return;
  const root=document.getElementById("soccer-tracking-689");
  if(!root)return;
  const day=document.getElementById("daily-date");
  const el=(tag,v)=>{const n=document.createElement(tag);if(v!==undefined)n.textContent=String(v);return n;};
  const num=v=>Number.isFinite(v)?v.toFixed(4):"—";
  const pct=v=>Number.isFinite(v)?(100*v).toFixed(1)+"%":"—";
  const p=v=>Array.isArray(v)?v.map(pct).join(" / "):"No disponible";
  const labels={"eng.1":"Premier League","eng.2":"Championship","esp.1":"La Liga","ger.1":"Bundesliga","ita.1":"Serie A",
    "fra.1":"Ligue 1","por.1":"Primeira Liga","ned.1":"Eredivisie"};
  const modelNames={official_base:"BASE oficial",poisson_reference:"Poisson referencia",experimental:"Experimental 689",legacy_687:"Experimental 687"};
  const states={settled:"Liquidado",pending:"Pendiente",conflict:"Conflicto",excluded_nonstandard:"Excluido: formato no estándar"};
  function table(headers,rows){
    const wrap=el("div");wrap.style.overflowX="auto";
    const t=el("table"),head=el("thead"),tr=el("tr"),body=el("tbody");t.className="nba-postmortem-table";
    headers.forEach(h=>tr.append(el("th",h)));head.append(tr);t.append(head);
    rows.forEach(row=>{const r=el("tr");row.forEach(v=>r.append(el("td",v)));body.append(r);});t.append(body);wrap.append(t);return wrap;
  }
  fetch("./data/soccer-tracking-689.json",{cache:"no-store"}).then(r=>{if(!r.ok)throw Error("sin datos");return r.json();}).catch(()=>null).then(r=>{
    root.hidden=false;root.replaceChildren(el("h2","Fútbol · Seguimiento experimental 689 · Identidad unificada"));
    if(r?.kind!=="soccer_prospective_689_v1"){root.append(el("p","Aún no hay captura prospectiva publicada."));return;}
    root.append(el("p","BASE oficial solo Premier League. Poisson referencia y Experimental 689 (identidades unificadas + temperatura) en ocho ligas; contraste con 687 cuando ambos fueron archivados antes del inicio. Transferencia entre divisiones deshabilitada. 1 / X / 2 en tiempo reglamentario. Histórico fijo hasta 2025/26; sin ajuste de alineaciones, forma 2026/27 ni cuotas. Sin promoción automática."));
    root.append(table(["Liga","Capturados","Liquidados","Pendientes","N pareado referencia","N pareado BASE oficial"],
      Object.entries(r.by_league).map(([slug,s])=>[labels[slug]||slug,s.games,s.settlements.settled||0,s.settlements.pending||0,s.paired.poisson_reference.n,s.paired.official_base.n])));
    root.append(el("h3","Métricas prospectivas acumuladas"),table(["Modelo","N","Brier suma","Log loss","Acierto"],
      Object.entries(r.global.metrics).map(([k,s])=>[modelNames[k],s.games,num(s.brier_sum),num(s.log_loss),pct(s.accuracy)])));
    root.append(el("h3","Comparación sobre los mismos partidos"),table(["Referencia","N común","Brier referencia","Brier experimental","Δ Brier","Δ Log loss"],
      Object.entries(r.global.paired).map(([k,s])=>[modelNames[k],s.n,num(s.baseline.brier_sum),num(s.experimental.brier_sum),num(s.delta_brier),num(s.delta_log_loss)])));
    const reliability=el("details");reliability.append(el("summary","Fiabilidad 1 / X / 2 (muestra pareada)"));
    for(const [k,s] of Object.entries(r.global.paired)){
      for(const [name,m] of [[modelNames[k],s.baseline],["Experimental",s.experimental]]){
        reliability.append(el("h4",name+" · "+modelNames[k]),table(["Resultado","Intervalo","N","Probabilidad media","Frecuencia observada"],
          m.reliability.filter(b=>b.n).map(b=>[b.class,pct(b.lo)+"–"+pct(b.hi),b.n,pct(b.mean_probability),pct(b.observed_rate)])));
      }
    }
    root.append(reliability,el("h3","Pronósticos congelados y post mortem por fecha Chile"));
    const box=el("div");root.append(box);
    function render(){
      const date=day?.value||"",rows=r.games.filter(g=>g.chile_date===date);
      box.replaceChildren(el("p",date+" · "+rows.length+" capturas únicas"));
      if(rows.length)box.append(table(["Liga / partido","BASE 1/X/2","Referencia 1/X/2","Experimental 689 1/X/2","Experimental 687 1/X/2","Resultado"],
        rows.map(g=>[(labels[g.competition_id]||g.competition_id)+" · "+g.participants.join(" – "),p(g.probabilities.official_base),p(g.probabilities.poisson_reference),p(g.probabilities.experimental),p(g.probabilities.legacy_687),
          g.settlement_status==="settled"?g.result.hg+"–"+g.result.ag:(states[g.settlement_status]||g.settlement_status)])));
      else box.append(el("p","Sin capturas elegibles para esta fecha."));
      if(r.by_day[date])box.append(table(["Referencia","N","Δ Brier","Δ Log loss"],Object.entries(r.by_day[date].paired).map(([k,s])=>[modelNames[k],s.n,num(s.delta_brier),num(s.delta_log_loss)])));
    }
    render();day?.addEventListener("change",render);document.addEventListener("pulso:date-change",render);
    if(r.unavailable?.length)root.append(el("h3","Cobertura pendiente en la última ejecución"),table(["Liga","Partido","Motivo"],r.unavailable.map(g=>[labels[g.competition_id]||g.competition_id,g.participants.join(" – "),g.reason])));
    root.append(el("p","Captura inicial congelada; sin reconstrucción de pronósticos pasados. Menor Brier/log loss es mejor; Δ = experimental − referencia. Actualización: "+r.as_of_utc+" · Errores de archivo: "+r.errors.length));
  });
})();
