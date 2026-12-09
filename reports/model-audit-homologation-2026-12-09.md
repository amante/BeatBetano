# Auditoría del código de modelos y plan de homologación (2026-12-09)

## Alcance y criterio

Revisión de las rutas de pronóstico, módulos deportivos, publicación PULSO, contratos transversales, validación temporal y metadatos de módulos para NBA, NHL y NFL. También se revisó el inventario de fútbol y tenis para distinguir implementaciones reales de placeholders.

Un módulo se considera:

- **Capturado** si hay evidencia asociada con fuente y hora.
- **Conectado** si su evidencia llega al resultado del partido en la emisión.
- **Aplicado** si entra a la fórmula y produce una diferencia en el candidato de esa emisión.
- **Validado** si mejoró en evaluación cronológica fuera de muestra contra el baseline predefinido y superó las puertas del deporte/mercado.
- **Certificado** solo si existe revisión independiente y el umbral de liberación se cumple.

Estas etiquetas no son intercambiables. “Aplicado” no equivale a “validado”.

## Hallazgos ejecutivos

1. Hay una base transversal útil en `multisport/`: contrato estructural, adaptadores por deporte, snapshots inmutables por partido, linaje, registro de modelos y herramientas walk-forward. Debemos ampliarla; no crear tres sistemas paralelos.
2. La principal brecha es una **semántica inconsistente entre capacidad, evidencia, aplicación y validación**. El catálogo global declara estados estáticos; las emisiones muestran estados por partido; y algunos módulos se aplican solo bajo condiciones.
3. El contrato compartido genera `selection_status: "PASS"` para cada forecast aun cuando también declara `calibration_certified: false`. El frontend valida ese valor. Aunque no certifica calibración técnicamente, “PASS” puede leerse como aprobado y debe sustituirse por estados explícitos y no ambiguos.
4. NBA, NHL y NFL aún no comparten una tabla normalizada por partido que permita responder con el mismo formato: qué se observó, qué se usó, cuánto movió la probabilidad, qué quedó bloqueado y qué evidencia sustenta ese efecto.
5. Ninguno de los tres modelos debe describirse como certificado actualmente. Los resultados visibles son baselines o candidatos experimentales y deben mantener esa distinción.

## Estado por deporte

### NBA

**Implementación encontrada**
- Baseline Elo y challenger, con probabilidades Elo/challenger/híbrida.
- Evidencia de RotoWire y reporte oficial de lesiones; reconciliación de identidades y estados.
- Escenarios de disponibilidad, reemplazos y minutos; matchups por posición; descanso/viaje; proyecciones de estadísticas individuales.
- PULSO distingue baseline, escenarios de lesiones/matchup/viaje y proyecciones de jugador.

**Brecha observada**
- `nba/pregame_module_bundle.py` declara que los módulos de apoyo no alteran las probabilidades de la emisión reemitida.
- `nba/pulso_publication.py` puede publicar aparte candidatos experimentales de disponibilidad, matchup y viaje. No son el mismo porcentaje ni el mismo estado del modelo.
- `frontend/data/model-modules.json` usa `affects_prediction` como una afirmación estática, aunque la aplicación depende de partido, cobertura y ruta del publicador. El inventario también tiene fecha de auditoría 2026-11-19.

**Conclusión**
Separar claramente: base publicada, candidato experimental ajustado y evidencia descriptiva. Cada módulo debe declarar estado y delta por partido; el catálogo no debe afirmar que el porcentaje cambió en todos los juegos.

### NHL

**Implementación encontrada**
- Baseline experimental de resultado histórico, con ajuste de descanso cuando el calendario previo queda confirmado.
- Captura prioritaria RotoWire, reconciliación de arqueros, lineups/disponibilidad, historial de skaters y goalies, unidades PP/PK, contexto de calendario, mercado de cinco resultados y ledger/postmortem.
- Motor integrado de goles y escenarios de unidades/arqueros separado del baseline de PULSO.

**Evidencia operativa reciente**
- Corrida #326 del 2026-12-09: 3 partidos en la jornada, ejecución y publicación correctas.
- El feed se etiqueta como experimental/no oficial/no calibrado.
- Descanso cambió el ML en esa corrida. Disponibilidad quedó no disponible; arqueros no confirmados para condicionar el porcentaje. La evidencia capturada de unidades y arqueros no implica que esos factores hayan entrado al cálculo.
- El módulo de estilo/emparejamiento del rival sigue desconectado en el inventario.

**Conclusión**
No promocionar el motor integrado de goles ni la evidencia de RotoWire al baseline por mera disponibilidad. Registrar el delta real por mercado y partido, y cerrar la reconciliación entre titular/arqueros, unidades, minutos y fórmula.

### NFL

**Implementación encontrada**
- Elo histórico candidato basado en resultados previos, con selección de partidos futuros desde ESPN.
- Inventario pregame por partido distingue lesiones suplementarias de inactivos oficiales.
- Hay experimentos de EPA, disponibilidad y simulación conjunta BetBuilder.

**Brecha observada**
- La emisión declara nulos el baseline oficial, challenger y probabilidad final certificada; solo publica el candidato Elo.
- Lesiones suplementarias no equivalen a inactivos confirmados y no modifican el porcentaje. Titulares, snaps, línea ofensiva, matchups, cobertura y clima siguen incompletos o desconectados.
- BetBuilder es una simulación experimental, sin parámetros históricos calibrados ni resultados que certifiquen probabilidades conjuntas.

**Conclusión**
Mantener NFL como candidato Elo hasta tener estado oficial de participantes, variables fechadas y comparación cronológica aprobada. No homologar coeficientes o definiciones de mercado de NBA/NHL.

### Otros deportes

El catálogo incluye fútbol y tenis, pero esta revisión no encontró un flujo de predicción integrado comparable a los tres deportes anteriores. Tratarlos como inventario/roadmap hasta demostrar pipeline, emisión y evaluación reales.

## Homologaciones recomendadas

Homologar el **ciclo de evidencia y validación**, no las variables deportivas:

1. **Contrato común de efecto por módulo y por partido:** identificador, estado, proveedor/URL, hora observada, cobertura, si entró a la fórmula, mercado afectado, probabilidad antes/después, delta en puntos porcentuales, versión del modelo y estado de validación.
2. **Estados controlados comunes:** `missing`, `captured_not_used`, `blocked`, `applied_experimental`, `validated`, `certified`, `not_applicable`. No usar “conectado” como sinónimo de “aplicado”.
3. **Jerarquía de resultados común:** baseline, candidato/challenger y certificado. Cada UI debe nombrar explícitamente cuál muestra como porcentaje principal y cuáles son escenarios laterales.
4. **Snapshot prospectivo y linaje:** preservar jornada/fixture, hora de corte, identidad del partido, fuentes/hash, historial de revisiones y resultado oficial. Evitar reescribir emisiones pasadas.
5. **Evaluación común, métricas deportivas específicas:** Brier, log loss, calibración/reliability, cobertura y ablación por temporada, pero siempre por deporte, mercado y cohortes; no mezclar unidades o targets.
6. **Fuentes compartidas solo donde tenga sentido:** RotoWire para observaciones pregame NBA/NHL; marcador oficial de cada liga para fixture/resultado; ESPN/NFL para calendario y disponibilidad como fuente auxiliar. Mantener fallback, fuente y desacuerdo explícitos.
7. **Mantener específicos por deporte:** métricas, features, targets, tasas, reglas de prórroga, lineup roles, snaps, minutos, goles, puntos y parámetros. Nunca copiar coeficientes entre deportes.

## Secuencia de PRs propuesta

| Orden | PR | Alcance | Criterio de aceptación |
|---|---|---|---|
| 1 | Contrato de estado de pronóstico | Reemplazar el ambiguo `selection_status: PASS` por estado neutral/no certificado en snapshots y frontend compartidos. | Ningún candidato aparece como aprobado; calibration/certification permanece explícita. |
| 2 | Registro común de efecto por partido | Añadir esquema y normalizador de efectos; adaptarlo primero a NBA, NHL y NFL sin cambiar las fórmulas. | Para cada mercado se ve estado, evidencia, uso, delta o razón de no aplicación. |
| 3 | Catálogo de módulos basado en capacidad y ejecución | Separar capacidad estática del módulo de su efecto observado en la última emisión; refrescar auditoría automáticamente desde resultados. | El tablero no dice “afecta porcentajes” si no distingue potencial de cambio observado. |
| 4 | Ledger prospectivo y postmortem común | Conectar snapshots, resultados oficiales, revisiones y métricas por deporte/mercado. | Aciertos/fallos y métricas reproducibles desde emisiones congeladas; no desde reconstrucciones posteriores. |
| 5 | Calidad de cobertura y fuentes | Contrato común de stale/missing/conflict/identity/timing y auditoría de fuentes; prioridad RotoWire en NBA/NHL. | Fuente y hora por campo, faltantes visibles y sin sustituciones silenciosas. |
| 6 | Challenger por deporte | Conectar de a un módulo, ejecutar ablaciones y holdout cronológico independiente. | Ningún ajuste llega al porcentaje principal hasta superar umbrales predeclarados; revisión separada para cada deporte. |

## Orden de trabajo y riesgos

- Empezar por el estado neutral del forecast y el registro de efectos. Esto reduce el riesgo de comunicar evidencia como si fuera un ajuste probado.
- No cambiar coeficientes durante la homologación del registro.
- No recalcular porcentajes históricos usando información posterior al partido.
- Mantener todas las diferencias deportivas a nivel de adapters/features y sus mercados.
- Los workflows deben continuar publicando candidatos experimentales si eso corresponde, pero con labels verdaderos y trazabilidad.

## Archivos revisados

- `multisport/contract.py`, `sport_adapters.py`, `forecast_revisions.py`, `daily_forecasts.py`, `model_registry.py`, `walk_forward.py`.
- `nba/pregame_module_bundle.py`, `nba/pulso_publication.py`, `nba/integrated_model.py`, `nba/README.md`.
- `nhl/pregame_input_inventory.py`, `nhl/pulso_research_presentation_275.py`, `nhl/JOINT_MODEL.md`, `nhl/PULSO_V8_V9_INTEGRATION.md`, flujo `pulso-nhl-prospective.yml` y resultado de la corrida #326.
- `nfl/nfl_hoy.py`, `nfl/pregame_inventory.py`, `nfl/betbuilder_joint.py`, `nfl/README.md`.
- `frontend/data/model-modules.json` y `frontend/module-lifecycle.js`.

Este PR documenta el diagnóstico y los criterios de los cambios siguientes. No modifica predicciones, parámetros ni los estados de módulos publicados.
