# Auditoría del escenario de bajas: St. Louis–Pittsburgh (2 dic 2026)

## Conclusión

El **72,13% para St. Louis no fue la probabilidad del modelo validado**. Fue un escenario experimental que tomó la probabilidad previa de **58,94%**, incorporó descanso y luego sumó **13,19 puntos porcentuales** mediante el módulo experimental de disponibilidad y reemplazos. El propio registro lo marca como no validado.

St. Louis perdió 2–3 ante Pittsburgh. En este partido, el escenario experimental quedó más lejos del resultado que el pronóstico previo al ajuste de disponibilidad. No se deben usar estos 13,19 puntos como evidencia de que las bajas mejoraron la predicción.

## Reconstrucción de la corrida

Partido: **STL (local) vs PIT (visita)**  
Inicio: 2026-12-03 01:00 UTC (jornada NHL del 2 dic.)  
Corrida: `47001343985`  
Emisión del pronóstico: 2026-12-03 00:13:16 UTC, unos 47 minutos antes del inicio.

| Etapa | Prob. STL | Variación | Qué representa |
|---|---:|---:|---|
| Base antes del ajuste de descanso | 56,01% | — | Punto de anclaje guardado por el módulo de descanso |
| Tras descanso | 58,94% | +2,93 p. p. | STL tenía 3 días de descanso; PIT, 1 |
| Escenario con disponibilidad | 72,13% | +13,19 p. p. | Simulación experimental de minutos y producción histórica |
| Escenario auxiliar de minutos | 83,94% | +11,81 p. p. adicionales sobre 72,13% | Artefacto independiente; figura como auxiliar y **no aplicado** al pronóstico anterior |

Los **83,94% no deben sumarse ni confundirse con el 72,13%**. El archivo de pronóstico congelado registra 72,13% como emisión del modelo `outcome-only-206-rest-lineup-scenario-v1`; el escenario de 83,94% proviene de `minute_adjusted_ml.py` y está marcado como no usado.

## Cómo produjo el escenario de disponibilidad el cambio

El archivo congelado de aportes por jugador calculó estos cambios de goles esperados históricos por equipo:

| Equipo | Minutos históricos retirados | Goles históricos retirados | Goles históricos de los entrantes | Cambio de goles del escenario |
|---|---:|---:|---:|---:|
| STL | 35,60 | 0,05 | 0,86 | **+0,685** |
| PIT | 18,24 | 0,125 | 0,00 | **−0,117** |

Luego el escenario conservó las tasas históricas de goles por minuto, redistribuyó minutos y convirtió las tasas resultantes a una probabilidad Poisson. La combinación favoreció a STL. Esto depende de supuestos fuertes: uso histórico como sustituto de minutos proyectados, producción constante por minuto, redistribución proporcional y goles de ambos equipos independientes.

## Qué se puede afirmar y qué queda sin demostrar

- La separación numérica de descanso y disponibilidad sí se puede reconstruir desde los artefactos inmutables.
- La captura de disponibilidad lista a Pavel Buchnevich como DTD y Dillon Dube como IR para STL; **no demuestra por sí sola que todos los cambios de plantilla usados en el escenario fueran bajas confirmadas**.
- El registro de entradas del partido deja vacías las listas nominales de bajas y reemplazos, aunque el cálculo interno contiene identificadores y grupos de jugadores. Tampoco guarda URL ni hora de captura de RotoWire en las filas de alineación.
- El artefacto de alineación describe sus grupos como cambios observados/descriptivos, no como minutos efectivos para ese partido. La fuente congelada no contiene una verificación independiente de los minutos que se reasignaron.
- Por ello no es posible atribuir con seguridad los 0,685 goles adicionales de STL a una baja o reemplazo específico usando solo los registros publicados.

## Resultado contra el marcador final

El resultado fue **STL 2–3 PIT**. Para la victoria de STL, el pronóstico de 58,94% asignaba 41,06% a Pittsburgh; el escenario de 72,13% reducía Pittsburgh a 27,87%. Como Pittsburgh ganó, el escenario experimental fue peor para este caso aislado. Esto no basta para evaluar el módulo de forma general, pero sí demuestra que el 72,13% no debe presentarse como una probabilidad certificada.

## Cambios que se desprenden de esta auditoría

1. Mantener el porcentaje validado/base separado del escenario experimental en el archivo y en PULSO.
2. Bloquear la publicación del ajuste de disponibilidad cuando falten identidades nominales, fuente y hora de captura, o el motivo de entrada/salida del jugador.
3. Mostrar, por equipo y jugador, baja observada, reemplazo, minutos de referencia, tasa histórica usada y diferencia de goles esperados.
4. Conservar escenarios experimentales para evaluación, pero no promoverlos al porcentaje principal hasta comprobarlos en predicciones congeladas fuera de muestra.
5. Registrar esta corrida y el marcador en la evaluación retrospectiva; no modificar coeficientes a partir de un solo juego.

## Fuentes del repositorio

- [Pronóstico ML congelado de STL–PIT](../../frontend/data/nhl-forecasts/run-47001343985/2026020446-ml.json)
- [Inventario pregame congelado de la corrida](../../frontend/data/nhl-pregame-inputs/run-47001343985.json)
- [Alineaciones y grupos congelados](../../nhl/learning/lineups/run-47001343985.json)
- [Post mortem oficial de la jornada](../../frontend/data/nhl-postmortems/2026-12-02.json)
- [Cálculo de exposición de bajas/reemplazos](../../nhl/absence_exposure.py)
- [Conversión Poisson del escenario de minutos](../../nhl/minute_adjusted_ml.py)

**Alcance:** auditoría de trazabilidad de un solo partido. No recalibra ni modifica el modelo, y no certifica el módulo.
