# Adopción inmediata — paquete A

Implementación de controles del radar del 4 de diciembre de 2026. El paquete B
permanece experimental: este cambio no altera estimadores ni certifica resultados.

`multisport.sport_adapters.adapt` ejecuta `quality_gate.assess` para cada evento.
`daily_forecasts.publish` incluye el diagnóstico en su resumen y en el snapshot
sellado. No se modifican snapshots anteriores ni se reconstruyen pronósticos.
Una contradicción impide una nueva publicación de ese proveedor; el pipeline
diario ya aísla fallos por deporte y conserva el archivo anterior. La ausencia
de evidencia permite archivar investigación con estado `incomplete`; no permite
aprobar una probabilidad final. El contrato recalcula el gate para cada final,
sin confiar en un `quality_gate` suministrado por el llamador.

## Contrato de entrada

La fuente declara `odds_used: false` o `odds_used_in_sport_model: false` y
`expected_event_ids`, lista completa del calendario independiente para ese
mismo corte y ámbito. Los IDs deben coincidir con los IDs del proveedor del
pronóstico: no comparar ESPN con NHL sin resolver antes sus identidades.
Si la fuente no aporta calendario independiente, la cobertura queda desconocida.

Cada evento puede aportar `quality_evidence`:

| Campo | Contenido y control |
|---|---|
| `required_inputs` | Objeto `{input_id: max_age_seconds}`. Política explícita por entrada; sin umbral universal inventado. |
| `observations` | Lista con `input_id`, `observed_at_utc`, `available_at_utc`, `source_ref`, `content_sha256`. Sin duplicados, fechas posteriores al corte ni evidencia vencida. |
| `score_distribution` | Lista `{home_score, away_score, probability}` con estados únicos y masa total 1. |
| `markets` | Objeto `{nombre: {kind, line?, probability?}}`; cada mercado se calcula desde la misma distribución y se contrasta con el valor declarado. |
| `scenario_probabilities` | Al menos dos probabilidades de escenarios deportivos del mismo mercado. Se reportan mínimo, máximo y amplitud en puntos porcentuales, sin inventar pesos. |
| `teams` (NBA) | Dos equipos identificados, `players: [{player_id, minutes}]`, `possessions`, `ppp`, `points`. Cada rotación suma 240 minutos reglamentarios, cada jugador tiene 0–48, puntos = posesiones × PPP con tolerancia de redondeo. |
| `combined_possessions` (NBA) | Suma de posesiones de ambos equipos. No exige igualdad artificial entre equipos. |
| `teams` (NFL) | Dos equipos identificados, `pass_attempts`, `completions`, `players: [{player_id, targets, receptions}]`. Recepciones ≤ targets, suma de targets ≤ intentos, suma de recepciones ≤ completos ≤ intentos. |

`available_at_utc` indica cuándo estaba disponible la información subyacente,
no la fecha de una descarga posterior. La frescura utiliza la fecha más antigua
entre disponibilidad y observación. Los hashes y referencias son verificaciones
estructurales de lo declarado; no autentican proveedores externos.

Tipos de mercado: `home_win`, `draw`, `away_win`, `home_or_draw`, `away_or_draw`,
`over`, `under`, `home_cover`. Convención spread: local + línea > visitante.
Empates con una línea se reportan como `push_probability`; no se normalizan
silenciosamente como victoria. ML archivado y probabilidades finales también
deben coincidir con esa distribución. La definición temporal (reglamentario o
incluye prórroga) es responsabilidad del modelo fuente y debe mantenerse común.

## Confiabilidad y límites

Estados: `contradiction`, `incomplete`, `ready_for_review`. Ninguno acredita
calibración ni autoriza apuestas. El reporte compara oficial y challenger cuando
ambos existen; si faltan, conserva `null`. No etiqueta un Elo exploratorio como
modelo oficial. No usa cuotas como entrada ni sustituye faltantes por ceros.

Las fuentes actuales que todavía no emiten este contrato mostrarán los faltantes
reales. El gate no inventa capturas, escenarios, distribuciones ni quintetos.
Los controles no prueban precisión: siguen siendo necesarios los protocolos
existentes de walk-forward, Brier/log loss, calibración y validación independiente.

Paquete B posterior: regularización jerárquica NHL/defensa-arquero,
sobredispersión fútbol, vidas medias CTL/TAS, escenarios NBA/DUAL (≤6 pp)/+20
por trayectoria e interacciones NFL/sensibilidad de correlaciones. Requiere
implementación y evaluación separada, sin promoción automática.

Verificación local: `python -m unittest discover -s multisport/tests -v`.
