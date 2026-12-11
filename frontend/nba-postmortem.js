(() => {
  "use strict";

  const root = document.getElementById("nba-postmortem");
  if (!root) return;

  const create = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  };
  const pct = value => Number.isFinite(value) ? `${(value * 100).toFixed(1)}%` : "—";
  const number = value => Number.isFinite(value) ? value.toFixed(4) : "—";
  const signed = (value, digits = 2) => Number.isFinite(value)
    ? `${value > 0 ? "+" : ""}${value.toFixed(digits)}`
    : "—";
  const statusLabels = {
    matched: "Trazas verificadas",
    partial: "Trazas parciales",
    missing: "Sin traza de predicción",
    snapshot_mismatch: "La huella de la captura no coincide",
    slate_mismatch: "La lista de partidos no coincide",
    forecast_mismatch: "El pronóstico publicado no coincide",
    invalid_publication: "Formato de traza no reconocido"
  };
  const statusText = value => statusLabels[value] || "Estado de traza no informado";

  function renderModuleTable(container, modules) {
    const table = create("table", "nba-postmortem-table");
    const head = create("thead");
    const headRow = create("tr");
    ["Módulo", "Captura", "Evidencia", "Entró al candidato", "Validación", "Fuente"].forEach(label => {
      headRow.append(create("th", "", label));
    });
    head.append(headRow);
    const body = create("tbody");
    modules.forEach(module => {
      const row = create("tr");
      const values = [
        module.module_id,
        module.capture_status || "Sin estado",
        module.evidence_present === true ? "Sí" : module.evidence_present === false ? "No" : "Sin dato",
        module.entered_research_candidate === true ? "Sí" : module.entered_research_candidate === false ? "No" : "Sin dato",
        module.validation_state || "Sin validar",
        module.source || "Sin fuente"
      ];
      values.forEach((value, index) => row.append(create(index === 0 ? "th" : "td", "", value)));
      body.append(row);
    });
    table.append(head, body);
    container.append(table);
  }

  function renderGame(game, index, traceStatus) {
    const diagnostic = game.input_diagnostic || {};
    const prediction = document.createElement("details");
    prediction.className = "nba-postmortem-game";
    const summary = document.createElement("summary");
    const home = game.home_team || game.home_name || `Local ${index + 1}`;
    const away = game.away_team || game.away_name || "Visitante";
    const score = game.final_score;
    const scoreText = score && Number.isFinite(score.home_points) && Number.isFinite(score.away_points)
      ? `${score.home_points}–${score.away_points}`
      : (game.outcome_home === true ? "Ganó local" : game.outcome_home === false ? "Ganó visita" : "Resultado pendiente");
    summary.append(create("span", "nba-postmortem-matchup", `${away} @ ${home}`));
    summary.append(create("span", "nba-postmortem-score", scoreText));
    prediction.append(summary);

    const body = create("div", "nba-postmortem-game-body");
    const metrics = create("dl", "nba-postmortem-metrics");
    const addMetric = (label, value) => {
      metrics.append(create("dt", "", label), create("dd", "", value));
    };
    addMetric("Probabilidad oficial, local", pct(diagnostic.official_home_probability));
    addMetric("Probabilidad experimental, local", pct(diagnostic.research_candidate_home_probability));
    addMetric("Cambio experimental vs. oficial", Number.isFinite(diagnostic.research_candidate_delta_from_official_percentage_points)
      ? `${signed(diagnostic.research_candidate_delta_from_official_percentage_points)} p.p.`
      : "—");
    addMetric("Brier oficial", number(diagnostic.official_brier ?? game.hybrid_brier));
    addMetric("Brier experimental", number(diagnostic.candidate_brier));
    addMetric("Brier experimental − oficial", signed(diagnostic.candidate_minus_official_brier, 4));
    addMetric("Lado acertado · oficial / experimental", diagnostic.base_side_correct === undefined
      ? "—"
      : `${diagnostic.base_side_correct ? "Sí" : "No"} / ${diagnostic.candidate_side_correct ? "Sí" : "No"}`);
    body.append(metrics);

    const modules = Array.isArray(diagnostic.modules) ? diagnostic.modules : [];
    const stages = Array.isArray(diagnostic.stages) ? diagnostic.stages : [];
    const missing = Array.isArray(diagnostic.missing_or_unverified_modules) ? diagnostic.missing_or_unverified_modules : [];
    const traceMeta = create("p", "nba-postmortem-trace-meta",
      `${statusText(diagnostic.trace_status || traceStatus)} · corrida fuente ${diagnostic.trace_run_id || "no identificada"}`);
    body.append(traceMeta);
    if (modules.length) {
      const heading = create("h4", "", "Entradas capturadas");
      body.append(heading);
      renderModuleTable(body, modules);
    } else {
      body.append(create("p", "nba-postmortem-muted", "No hay entradas de módulos emparejadas para este partido."));
    }
    if (stages.length) {
      const stageList = create("ul", "nba-postmortem-stages");
      stages.forEach(stage => {
        const label = stage.label || stage.stage || stage.module_id || "Etapa";
        const delta = stage.delta_percentage_points ?? stage.delta_from_previous_percentage_points;
        stageList.append(create("li", "", `${label}: ${Number.isFinite(delta) ? `${signed(delta)} p.p.` : "sin cambio cuantificado"}`));
      });
      body.append(create("h4", "", "Cambios secuenciales del candidato"), stageList);
    }
    if (missing.length) {
      body.append(create("p", "nba-postmortem-missing", `Sin evidencia confirmada: ${missing.join(", ")}`));
    }
    prediction.append(body);
    return prediction;
  }

  function render(report) {
    root.replaceChildren();
    const diagnostics = report.input_diagnostics || {};
    root.append(create("p", "eyebrow", "AUDITORÍA PREGAME · NBA"));
    root.append(create("h2", "", "Qué datos entraron en cada pronóstico"));
    root.append(create("p", "nba-postmortem-intro",
      "Cada resultado se vincula con la captura congelada antes del partido. La base oficial y el candidato experimental se muestran por separado."));
    const summary = create("div", "nba-postmortem-summary");
    const info = [
      ["Partidos evaluados", `${report.settled_games ?? 0} / ${report.total_predictions ?? 0}`],
      ["Trazas emparejadas", `${diagnostics.settled_games_with_trace ?? 0} / ${report.settled_games ?? 0}`],
      ["Estado de trazas", statusText(diagnostics.trace_status)],
      ["Corrida pregame", diagnostics.trace_run_id || "No disponible"]
    ];
    info.forEach(([label, value]) => {
      const card = create("div", "nba-postmortem-summary-card");
      card.append(create("span", "", label), create("strong", "", value));
      summary.append(card);
    });
    root.append(summary);

    const comparison = diagnostics.candidate_comparison || {};
    const brier = create("div", "nba-postmortem-comparison");
    brier.append(create("h3", "", "Base oficial vs. candidato experimental"));
    const table = create("table", "nba-postmortem-table");
    const tbody = create("tbody");
    [
      ["Partidos comparables", comparison.paired_games ?? 0],
      ["Brier de la base oficial", number(comparison.official_hybrid_brier)],
      ["Brier del candidato experimental", number(comparison.research_candidate_brier)],
      ["Diferencia candidato − base", signed(comparison.candidate_minus_official_brier, 4)]
    ].forEach(([label, value]) => {
      const row = create("tr");
      row.append(create("th", "", label), create("td", "", value));
      tbody.append(row);
    });
    table.append(tbody);
    brier.append(table);
    brier.append(create("p", "nba-postmortem-caveat",
      "Un Brier menor describe mejor resultado en esta muestra, pero no prueba una mejora reproducible. La corrida experimental no reemplaza la predicción oficial ni la modifica."));
    root.append(brier);

    const moduleSummary = Array.isArray(diagnostics.modules) ? diagnostics.modules : [];
    if (moduleSummary.length) {
      root.append(create("h3", "", "Cobertura de módulos en la jornada"));
      renderModuleTable(root, moduleSummary.map(row => ({
        module_id: row.module_id,
        capture_status: `${row.games_with_record} registros · ${Object.entries(row.capture_status_counts || {}).map(([key, count]) => `${key}: ${count}`).join(", ")}`,
        evidence_present: row.evidence_present,
        entered_research_candidate: row.entered_research_candidate,
        validation_state: `${row.validated} validados`,
        source: "Ver detalle por partido"
      })));
      root.append(create("p", "nba-postmortem-muted",
        "La cantidad de veces que un módulo aparece en la corrida no significa que haya mejorado el pronóstico."));
    }

    const games = Array.isArray(report.games) ? report.games : [];
    root.append(create("h3", "", "Resultado y entradas por partido"));
    if (!games.length) {
      root.append(create("p", "nba-postmortem-muted", "Todavía no hay partidos liquidados para mostrar."));
    } else {
      const list = create("div", "nba-postmortem-games");
      games.forEach((game, index) => list.append(renderGame(game, index, diagnostics.trace_status)));
      root.append(list);
    }
    root.append(create("p", "nba-postmortem-footnote",
      `Captura registrada: ${report.as_of_utc || report.as_of || "fecha no disponible"}. Diagnóstico retrospectivo; no es una recomendación de apuesta ni una certificación de calibración.`));
    root.hidden = false;
  }

  fetch("./data/nba-postmortem-latest.json", { cache: "no-store" })
    .then(response => {
      if (!response.ok) throw new Error("No hay un post mortem publicado.");
      return response.json();
    })
    .then(render)
    .catch(() => {
      root.hidden = false;
      root.replaceChildren(
        create("p", "eyebrow", "AUDITORÍA PREGAME · NBA"),
        create("h2", "", "Trazabilidad del modelo"),
        create("p", "nba-postmortem-muted", "El post mortem NBA aparecerá aquí cuando termine la primera liquidación publicada.")
      );
    });
})();
