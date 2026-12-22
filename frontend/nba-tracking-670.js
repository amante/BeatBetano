(() => {
  "use strict";
  const root = document.getElementById("nba-tracking-670");
  if (!root) return;
  const el = (tag, value) => {
    const n = document.createElement(tag);
    if (value !== undefined) n.textContent = String(value);
    return n;
  };
  const pct = p => Number.isFinite(p) ? (p*100).toFixed(1)+"%" : "—";
  const ml = p => Number.isFinite(p) ? pct(p)+" / "+pct(1-p) : "—";
  const num = p => Number.isFinite(p) ? p.toFixed(4) : "—";
  const table = (headers, rows) => {
    const t=el("table");t.className="nba-postmortem-table";
    const head=el("thead"),hr=el("tr"),body=el("tbody");
    headers.forEach(h=>hr.append(el("th",h)));head.append(hr);t.append(head);
    rows.forEach(row=>{const tr=el("tr");row.forEach(v=>tr.append(el("td",v)));body.append(tr);});
    t.append(body);return t;
  };
  const get = url => fetch(url,{cache:"no-store"}).then(r=>{if(!r.ok)throw Error("No data");return r.json();}).catch(()=>null);
  Promise.all([get("./data/nba-tracking-670-latest.json"),get("./data/nba-predictions-latest.json")]).then(([report,pub])=>{
    root.replaceChildren(el("h2","NBA · Seguimiento BASE vs. experimental"));
    const issue=pub?.tracking_issue_670;
    if(issue?.games?.length){
      root.append(el("h3","Última captura pregame"),el("p","Emitida: "+issue.issued_at_utc+" · ML y +20 sintéticos sin calibración. DUAL es solo un filtro de equilibrio."));
      root.append(table(["Partido","BASE ML local/visita","Experimental ML local/visita","Trayectoria ML local/visita","Local +20","Visita +20","DUAL balance"],
        issue.games.map(r=>[r.away_team+" @ "+r.home_team,ml(r.base),ml(r.sporting),ml(r.joint?.home_ml),pct(r.joint?.home_plus20),pct(r.joint?.away_plus20),
          r.joint ? (Math.abs(2*r.joint.home_ml-1)<=.06+1e-12?"Sí (no autorizado)":"No"):"—"])));
    }
    if(!report || report.kind!=="nba_forward_tracking_670_v1"){
      root.append(el("p","Seguimiento acumulado pendiente de la primera liquidación."));
      root.hidden=false;return;
    }
    root.append(el("p",`Cohorte: ${report.cohort_games} partidos únicos · ${report.settled_games} liquidados · ${report.pending_games} pendientes · ${report.verified_plus20_games} trayectorias verificadas.`),
      el("p","Primera emisión pregame por partido. Menor Brier y log loss es mejor; no se ha autorizado promoción."));
    const o=report.overall||{};
    const comparisons=[["Deportivo vs BASE",o.sporting_vs_base],["Deportivo activo vs BASE",o.sporting_active_vs_base],["Trayectoria vs BASE",o.joint_vs_base]];
    root.append(table(["Comparación ML","N común","Brier BASE","Brier candidato","Log loss BASE","Log loss candidato"],
      comparisons.map(([name,c])=>[name,c?.paired_games??0,num(c?.base?.brier),num(c?.candidate?.brier),num(c?.base?.log_loss),num(c?.candidate?.log_loss)])));
    root.append(el("h3","Resultados por fecha (Chile)"));
    root.append(table(["Fecha","N deportivo","Brier BASE","Brier deportivo","N trayectoria","Brier BASE","Brier trayectoria"],
      Object.entries(report.by_chile_date||{}).sort((a,b)=>b[0].localeCompare(a[0])).slice(0,14).map(([d,g])=>[d,g.sporting_vs_base.paired_games,num(g.sporting_vs_base.base.brier),num(g.sporting_vs_base.candidate.brier),g.joint_vs_base.paired_games,num(g.joint_vs_base.base.brier),num(g.joint_vs_base.candidate.brier)])));
    root.append(el("h3","Ventaja de 20 puntos en cualquier momento"));
    const names={home_plus20:"Local +20",away_plus20:"Visita +20",either_plus20:"Cualquiera +20",both_plus20:"Ambos +20",home_ml_and_home_plus20:"Local gana y +20",away_ml_and_away_plus20:"Visita gana y +20"};
    root.append(table(["Evento","N verificado","Brier","Log loss","Frecuencia real","Prob. media"],
      Object.entries(report.plus20||{}).map(([k,m])=>[names[k]||k,m.n,num(m.brier),num(m.log_loss),pct(m.observed_rate),pct(m.mean_forecast)])));
    const details=el("details");details.append(el("summary","Fiabilidad y recalibración cronológica (investigación)"));
    for(const [name,m] of [["BASE",o.base_ml],["Experimental deportivo",o.sporting_vs_base?.candidate],["Trayectoria ML",o.joint_vs_base?.candidate]]){
      details.append(el("h4",name),table(["Intervalo","N","Pronóstico medio","Frecuencia real"],
        (m?.reliability_bins||[]).map(b=>[pct(b.lower)+"–"+pct(b.upper),b.n,pct(b.mean_forecast),pct(b.observed_rate)])));
    }
    details.append(el("p","Recalibración de intercepto en replay: mínimo "+report.calibration_min_training_games+" resultados anteriores observados antes de cada emisión; nunca modifica la predicción publicada."));
    details.append(table(["Modelo","N test","Brier sin recalibrar","Brier recalibrado","Log loss sin recalibrar","Log loss recalibrado"],
      Object.entries(o.calibration_replay||{}).map(([k,m])=>[k,m.raw.n,num(m.raw.brier),num(m.recalibrated.brier),num(m.raw.log_loss),num(m.recalibrated.log_loss)])));
    root.append(details,el("p","Último seguimiento: "+report.as_of_utc+" · Errores de captura: "+(report.capture_errors?.length??0)+" · Veredicto: experimentar."));
    root.hidden=false;
  });
})();
