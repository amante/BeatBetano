(() => {
  "use strict";
  if (new URLSearchParams(location.search).get("sport") !== "tennis") return;
  const root = document.getElementById("tennis-tracking-682");
  if (!root) return;
  const date = document.getElementById("daily-date");
  const el = (tag, value) => {
    const n = document.createElement(tag);
    if (value !== undefined) n.textContent = String(value);
    return n;
  };
  const pct = p => Number.isFinite(p) ? (100*p).toFixed(1)+"%" : "—";
  const num = p => Number.isFinite(p) ? p.toFixed(4) : "—";
  const ml = p => Number.isFinite(p) ? pct(p)+" / "+pct(1-p) : "—";
  const labels = {base_calibrated:"BASE calibrado",hierarchical:"Jerárquico",tas_only:"TAS aislado",integrated_available:"Experimental parcial"};
  const standings = {settled:"Liquidado",pending:"Pendiente",conflict:"Conflicto",excluded_nonstandard:"Excluido: no estándar",
    not_pregame_at_actual_start:"Excluido: emisión tardía"};
  const coverage = {partial_integrated_core_only:"Núcleo",partial_integrated_tas_available:"Núcleo + TAS",
    outside_frozen_calibration_cohort:"Fuera de cohorte",special_format_excluded:"Formato excluido",
    outside_frozen_version:"Versión diferente",shadow_missing:"Experimental no capturado"};
  function table(headers, rows) {
    const wrap=el("div");wrap.style.overflowX="auto";
    const t=el("table");t.className="nba-postmortem-table";
    const head=el("thead"),hr=el("tr"),body=el("tbody");
    headers.forEach(h=>hr.append(el("th",h)));head.append(hr);t.append(head);
    rows.forEach(row=>{const tr=el("tr");row.forEach(v=>tr.append(el("td",v)));body.append(tr);});
    t.append(body);wrap.append(t);return wrap;
  }
  fetch("./data/tennis-tracking-682.json",{cache:"no-store"})
    .then(r=>{if(!r.ok)throw Error("No data");return r.json();}).catch(()=>null)
    .then(report=>{
      root.replaceChildren(el("h2","Tenis · BASE vs. EXPERIMENTAL"));
      if(report?.kind!=="tennis_prospective_tracking_682_v1"){
        root.append(el("p","Seguimiento pendiente de publicación. No hay resultados prospectivos verificados."));
        return;
      }
      root.append(el("p","Primera emisión pregame posterior al merge del PR 681; ATP y WTA se evalúan por separado. Sin cuotas, sin promoción automática."));
      root.append(el("p","Experimental parcial: BASE calibrado + superficie + TAS cuando está disponible. CTL técnico y modelo completo: no disponibles."));
      if(!report.archive_present)root.append(el("p","Archivo prospectivo no disponible: no interpretar el conteo como cobertura de la temporada."));
      const countRows=[];
      for(const t of ["ATP","WTA"]){
        const a=report.tours[t],c=a.settlement_counts||{};
        countRows.push([t,a.games,a.settled,c.pending??0,a.games-a.settled-(c.pending??0),
          a.paired.integrated_available.n,a.full_integrated_n]);
      }
      root.append(table(["Circuito","Partidos únicos","Liquidados","Pendientes","Excluidos/conflicto","N pareado exp.","N completo"],countRows));
      if(!report.games.length)root.append(el("p","Todavía no hay capturas prospectivas elegibles; las métricas históricas no se incorporan al contador."));
      for(const t of ["ATP","WTA"]){
        const a=report.tours[t];
        root.append(el("h3",t+" · Calidad probabilística"),
          el("p","BASE global: N = "+a.base.n+" · Brier "+num(a.base.brier)+" · Log loss "+num(a.base.log_loss)+" · Acierto "+pct(a.base.accuracy)),
          table(["Variante","N común","Brier BASE","Brier variante","Δ Brier","Log loss BASE","Log loss variante","Δ Log loss","Acierto BASE","Acierto variante"],
            Object.entries(a.paired).map(([k,c])=>[labels[k],c.n,num(c.base.brier),num(c.candidate.brier),num(c.delta_brier),
              num(c.base.log_loss),num(c.candidate.log_loss),num(c.delta_log_loss),pct(c.base.accuracy),pct(c.candidate.accuracy)])));
        const d=el("details");d.append(el("summary",t+" · Fiabilidad por rango de probabilidad (muestra común)"));
        for(const [name,m] of [["BASE",a.paired.integrated_available.base],["Experimental parcial",a.paired.integrated_available.candidate]]){
          d.append(el("h4",name),table(["Intervalo","N","Probabilidad media","Frecuencia observada"],
            m.reliability_bins.map(b=>[pct(b.lower)+"–"+pct(b.upper),b.n,pct(b.mean_forecast),pct(b.observed_rate)])));
        }
        root.append(d);
      }
      root.append(el("h3","Pronósticos archivados y post mortem por fecha (Chile)"));
      const daily=el("div");root.append(daily);
      const renderDay=()=>{
        const day=date?.value || "";
        const rows=report.games.filter(g=>g.chile_date===day);
        daily.replaceChildren(el("p",day+" · "+rows.length+" partidos únicos de la cohorte"));
        if(!rows.length){daily.append(el("p","Sin capturas elegibles para esta fecha."));return;}
        daily.append(table(["Circuito / partido (A / B)","BASE A / B","BASE calibrado","Experimental A / B","Cobertura","Resultado"],
          rows.map(g=>[g.tour+" · "+g.players.join(" / "),ml(g.base),ml(g.probabilities.base_calibrated),
            ml(g.probabilities.integrated_available),coverage[g.shadow_status]||g.shadow_status,
            g.settlement_status==="settled" ? "Ganó "+g.players[g.y===1?0:1] : standings[g.settlement_status]||g.settlement_status])));
        daily.append(table(["Circuito","N pareado","Brier BASE","Brier exp.","Log loss BASE","Log loss exp."],
          ["ATP","WTA"].map(t=>{const c=report.by_chile_date[day][t].paired.integrated_available;
            return [t,c.n,num(c.base.brier),num(c.candidate.brier),num(c.base.log_loss),num(c.candidate.log_loss)];})));
      };
      renderDay();
      document.addEventListener("pulso:date-change",renderDay);
      date?.addEventListener("change",renderDay);
      root.append(el("h3","Últimas fechas con captura"),table(["Fecha Chile","Circuito","N único","N liquidado","N pareado","Δ Brier","Δ Log loss"],
        Object.entries(report.by_chile_date).sort((a,b)=>b[0].localeCompare(a[0])).slice(0,14).flatMap(([day,ts])=>
          ["ATP","WTA"].filter(t=>ts[t].games).map(t=>{const v=ts[t],c=v.paired.integrated_available;
            return [day,t,v.games,v.settled,c.n,num(c.delta_brier),num(c.delta_log_loss)];}))));
      root.append(el("p","Menor Brier y log loss es mejor; Δ = experimental − BASE sobre los mismos partidos. Los empates al 50% cuentan como medio acierto. Con pocas observaciones no se puede certificar calibración."));
      root.append(el("p","Actualización: "+report.as_of_utc+" · Errores de archivo: "+report.errors.length+" · Veredicto: experimentar."));
    });
})();
