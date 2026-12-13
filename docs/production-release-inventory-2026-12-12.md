# Inventario de versiones servidas y decisiones pendientes

Fecha de revisión: 2026-12-12 (Chile). Evidencia consultada: el artefacto publicado `frontend/data/daily.json`, `frontend/data/forecast_status.json`, la evaluación sellada `frontend/data/forecast-evaluation-latest.json` y las rutas actuales de los modelos.

## Hallazgo

El registro `multisport/forecast_release_registry.json` está vacío. Tras el PR #608, una salida sin registro se etiqueta `legacy_unregistered`; esto conserva la migración, pero no significa que el modelo esté aprobado ni certificado.

No hay una versión base única y explícita para cada deporte. La evaluación más reciente contiene 1.189 snapshots y 35 grupos modelo/deporte/etapa. Hay grupos NBA con huella de código ausente y tamaños pequeños (por ejemplo, dos partidos en NBA base pregame); esos datos no sustentan certificación independiente.

| Deporte | Identidad observada | Evidencia / condición | Decisión para el registro |
| --- | --- | --- | --- |
| NBA | `nba-existing-baselines`, `nba-existing-baselines-hybrid-challenger` y `nba-existing-baselines-hybrid-strong_favorite` | La evaluación histórica separa baseline y challengers. La ejecución NBA vigente prioriza `hybrid_p_home` en el adaptador; por eso el snapshot más reciente sale como `nba-existing-baselines-hybrid-challenger`, no como base. | No registrar el híbrido como base. Primero exponer y etiquetar base y challenger por separado, preservando las probabilidades vigentes hasta aprobar un cambio. |
| NHL | `nhl-prior-day-standings` | La captura más reciente que se inspeccionó usa standings del día anterior. El modelo se describe como exploratorio y no calibrado; RotoWire y otras señales no equivalen a evidencia de validación. | Puede documentarse como baseline actual no certificado, pero hace falta una decisión de servicio y lineage verificable para asociarlo al registro. |
| NFL | `nfl-historical-elo` | El código genera `historical_elo_candidate`; marca `official_baseline` y `final_probability` como nulos y enumera insumos ausentes. El histórico contiene predicciones candidatas, no un modelo oficial validado. | No declarar producción. Resolver primero cuál probabilidad se publica como base y conservar Elo como candidato hasta validarlo. |
| Fútbol | `soccer-epl-poisson-expanding-v1` (flujo diario actual) y versiones Poisson históricas | El modelo diario está restringido a Premier League y aumenta su histórico con resultados previos a la jornada. En la fecha revisada, el partido fuera de EPL quedó sin probabilidad. | Registrar únicamente el alcance EPL cuando la fila tenga sus hashes/cortes exactos; no extender la autorización a otras ligas. |
| Tenis | `tennis-player-elo-overall-v1` | Elo ATP/WTA se genera de forma condicional y se declara candidato no validado; exige al menos cinco partidos previos por jugador. | Mantener como candidato hasta evaluar por tour y cumplir la cobertura mínima; no tratar ausencia de una predicción como cero. |

## Criterio para completar el registro

1. Cada fila debe identificar el modelo exacto que produce el campo publicado, no solo el deporte o el workflow.
2. La huella del entrenamiento y el corte temporal deben venir de la misma salida pregame. En modelos que se actualizan diariamente, la versión registrada debe declarar una política de datos dinámica y cada snapshot debe conservar su hash/corte; no se debe inventar un dataset fijo.
3. El campo `serving_state` expresa autorización para publicar; `validation_state` expresa evidencia estadística. Una autorización no convierte un candidato en validado.
4. Los challengers y escenarios experimentales deben tener identidad separada y no ocupar el registro de Base.
5. No promover por una corrida o una derrota aislada. La certificación requiere cohortes cronológicas fuera de muestra, cobertura suficiente, calibración y comparación con el baseline.

## Próximos cambios de implementación

- Separar en el emisor NBA la probabilidad base de los híbridos antes de registrar cuál sirve PULSO.
- Completar el contrato NFL para que el pronóstico que se publica tenga campo y rol explícitos; si solo hay candidato, la UI debe decirlo.
- Incorporar un chequeo de registro que compare cada versión realmente emitida con la identidad aprobada y reporte las no registradas sin renombrarlas.
- Después de esas correcciones, añadir al registro las versiones base con hashes/cortes obtenidos de capturas reales y decisión manual de servicio. Mantener `validation_state` sin certificar hasta que la evidencia lo permita.
