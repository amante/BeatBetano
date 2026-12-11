# Paquete B — challengers 2026–27.1

Candidatos experimentales del radar del 4 de diciembre. Se ejecutan únicamente
por petición explícita al runner de investigación. El pipeline diario, los
modelos oficiales, el registro de promociones y los snapshots anteriores no se
modifican. Las pruebas sintéticas verifican implementación, no precisión.

| Deporte | Candidato | Referencia interna / control |
|---|---|---|
| NHL | Proceso Poisson con regularización hacia la media de liga de ataque, defensa de equipo y residual de arquero. Penalizaciones positivas explícitas. | Reajuste independiente del modelo de equipos sin residual de arquero. |
| Fútbol | Conteos NB2: Var(G) = μ + μ²/k. Medias del Poisson existente; k se selecciona por verosimilitud exclusivamente en entrenamiento anterior. | Poisson con las mismas medias de goles. |
| Tenis | CTL por superficie, calidad del oponente y peso del nivel del torneo; TAS separado del torneo actual, con vidas medias distintas y ajuste acotado. | CTL sin TAS; no ranking/nombre/listas de exclusión. |
| NBA | Mezcla ponderada de escenarios de minutos con trayectorias y primera llegada a +20, usando el simulador existente, con prórrogas. DUAL si diferencia local/visita ≤6 pp. | Trayectoria de la rotación de referencia, con la misma semilla. DUAL es un filtro, no dos apuestas autorizadas. |
| NFL | Interacciones regularizadas de bajas de receptores/bloqueadores y defensores rivales sobre tasa de recepción; volúmenes Poisson/NB2 con tempo compartido. Cartillas de hasta 13 piernas evaluadas en cada juego conjunto. | Motor conjunto existente, Poisson sin interacciones, Poisson con interacciones y toda la grilla de tempo NB2. |

Estas referencias son **comparaciones internas de investigación**, no el modelo
oficial 2026–27. Si existe un snapshot externo admisible, se compara además con
él sin cambiar su clasificación ni afirmar que es oficial o está certificado.

## Ejecución y contrato común

Desde la raíz del repositorio:

```sh
python -m multisport.experiments.runner --input entradas.json --output experimento.json
python -m multisport.experiments.evaluation --input holdout.json --output evaluacion.json
python -m unittest discover -s multisport/experiments/tests -v
```

Las salidas se crean exclusivamente con modo `x`: no sobrescriben archivos.
Cada reporte incluye SHA-256 de entrada, código y contenido, fecha real de emisión,
parámetros y bloqueos por evento. Un replay se etiqueta
`retrospective_reconstruction`; no se convierte en un pronóstico pregame original.
La evidencia de fuentes es declarada y se verifica estructuralmente; no se
autentican proveedores. La emisión futura se rechaza. La ejecución no descarga
datos ni rellena faltantes: el proveedor debe entregar las entradas deportivas.

Objeto de entrada: `{"events": [...]}`. Cada evento requiere:

| Campo | Contenido |
|---|---|
| `sport`, `event_id` | Deporte soportado e identidad del evento. |
| `manifest` | Contrato existente de `data_lineage`: `prediction_as_of_utc`, `event_start_utc`, `odds_used_in_model: false`, `sources` con referencia, observación y hash. |
| `fixture` | `home`, `away` como IDs estables, `start_utc` coincidente con el manifiesto, más campos específicos. |
| `inputs` | Entradas del deporte según tabla siguiente. |
| `parameters` | Parámetros explícitos; no hay elección basada en resultados de holdout. |
| `baseline_snapshot` (opcional) | Snapshot común íntegro, emitido antes del partido y no posterior al corte experimental, con deporte, participantes, mercado y fecha coincidentes. |

Cada observación histórica debe llevar `event_id`, `side` cuando hay dos filas
por juego, `feature_as_of_utc`, `start_utc`, `settled_at_utc` y
`available_at_utc`. Debe cumplirse:

`feature_as_of < start ≤ settled ≤ available < corte del pronóstico`.

La disponibilidad es la de la evidencia subyacente. Nunca se asigna una fecha
histórica inventada a un archivo descargado después del corte. Los predictores
no reciben el resultado del evento a evaluar. Faltantes o cronologías incoherentes
producen `blocked`, sin probabilidad sustituta.

## Entradas específicas

| Deporte | `inputs` y campos adicionales | `parameters` |
|---|---|---|
| NHL | `history`: filas `attack_team`, `defense_team`, `goalie_id`, `goals` reglamentarios, `minutes` (1–60). Fixture: `home_goalie`, `away_goalie`. Se necesita evidencia de rotación de arqueros. | `team_penalty`, `goalie_penalty`. |
| Fútbol | `history`: filas `home`, `away`, `hg`, `ag`, con fechas y resultados resueltos. Se usa el día calendario y se rechaza entrenamiento del mismo día del objetivo. | `penalty`, `dispersion_grid` (k positivo, finito). |
| Tenis | `history`: `player_id`, `tournament_id`, `tournament_level`, `surface`, `indoor` booleano, `won` 0/1, `opponent_pregame_rating`, `opponent_quality_weight`, `retired`, `physical_issue`. Fixture: IDs de jugadores, torneo, nivel, superficie e indoor. | `ctl_half_life_days`, `tas_half_life_days` (menor que CTL), `elo_scale`, `performance_step`, `tas_cap_rating`, `cross_indoor_weight`, `minimum_ctl_matches` (≥2), `retirement_recovery_matches` (2 o 3), `tournament_level_weights` por nivel. |
| NBA | `baseline` y `scenarios`. Cada configuración: `teams` en orden local/visita con IDs, jugadores/minutos, posesiones/PPP/puntos; `combined_possessions`; `home` y `away` con `ppp`, `turnover_rate`, `transition_bonus`, `non_turnover_blocks` como exige `nba.score_path`. Cada escenario: `name`, `weight`; pesos suman 1. | `samples` (100–100000), `seed`. |
| NFL | `config` y `legs` del motor conjunto existente. Mismo manifiesto y equipos que el evento. `config.availability_features` por equipo: `own_receivers_out`, `own_blockers_out`, `opponent_defenders_out`. `history`: estas características bajo `availability_features`, `baseline_catch_rate` pregame, `targets`, `receptions` observados. | `interaction_penalty`, `dispersion` (k≥1), `shared_tempo_grid` (fracciones distintas en [0,1]), `samples` (100–100000), `seed`. |

Los parámetros deben elegirse mediante entrenamiento/validación cronológica
anterior y congelarse antes del holdout. No se proporcionan valores pretendidamente
óptimos. El conjunto de pruebas contiene ejemplos **sintéticos** de cada contrato.

## Evaluación por liga y temporada

El payload de evaluación añade a cada evento `league`, `season`, `outcome` y
`settled_at_utc`. El resultado debe estar resuelto antes de la ejecución:
`home/draw/away` para fútbol, `home/away` para ML, `hit/miss` para cartillas NFL.
Añade también `evaluation_protocol` con:

- `locked_at_utc`, anterior a todos los cortes de prueba.
- `holdout_seasons`, sin duplicados, preferentemente al menos dos independientes.
- `minimum_games_per_season`, muestra mínima predefinida.
- `parameters_sha256_by_sport`, hash `data_lineage.digest(parameters)` de cada deporte.

El evaluator reajusta los modelos desde los historiales anteriores de cada evento.
Reporta Brier multiclase (suma de errores por categoría), log loss, RPS para 1X2
(orden visitante/empate/local, normalizado por dos) y calibración por categoría.
Separa liga y temporada, declara temporadas faltantes, muestra tamaños de muestra
y compara únicamente variantes presentes en todos los eventos emparejados de cada
grupo. No selecciona el mejor escenario usando el holdout. No calcula significancia
ni autoriza promoción. Un lock declarado no demuestra por sí solo independencia.

## Límites de esta implementación

- NHL: regularización con hiperparámetros fijos, no inferencia bayesiana completa.
  El residual de arquero puede seguir confundido con defensa; no es atribución
  causal. Arqueros nunca observados se contraen al prior cero y se identifican.
  No se modela ventaja local. Los empates reglamentarios usan 50/50 en prórroga.
- Fútbol: NB2 independiente entre equipos; la dependencia de marcadores queda
  pendiente. Se audita masa truncada y se rechaza soporte numérico excesivo.
- Tenis: candidato temporal de rendimiento por resultados/oponentes, no toda la
  especificación oficial CTL/TAS. CTL usa otros torneos y TAS el evento actual.
  El ajuste TAS está acotado. No incluye servicio/resto, carga, público ni
  calibración por formato. Un incidente físico bloquea hasta 2–3 partidos limpios.
- NBA: las rotaciones suman 240 por equipo. PPP y efectos de jugadores deben
  venir de evidencia deportiva; el runner no los inventa a partir de minutos.
  Reutiliza el promedio de posesiones para el trayecto emparejado del simulador.
  El error Monte Carlo ponderado se acota sin asumir independencia entre escenarios.
- NFL: la fracción de tempo compartido controla covarianza de volumen latente;
  no es una correlación observada de props. No se agrega un modelo de marcador/ML.
  Se preservan presupuestos de snaps/targets y yardas QB/receptores del motor.
  Colas de volumen fuera del dominio se rechazan; no se recortan silenciosamente.
  Snapshots ML no se comparan con probabilidad de acierto de una cartilla.

Estado: **implementado y probado con datos sintéticos, no validado empíricamente**.
La adopción requerirá datos admisibles, backtesting independiente, estabilidad,
ablaciones y revisión de calibración. Ningún camino de este paquete promueve
modelos, emite selecciones finales ni escribe al pipeline diario.
