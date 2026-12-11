# Tenis: predictor base

La primera versión es un **Elo general por jugador**, con ATP y WTA separados.
Usa resultados finales del archivo de historia ESPN únicamente cuando el inicio
del partido es anterior al corte exacto de la corrida. El modelo no usa cuotas.

Solo emite un candidato cuando ambos jugadores tienen al menos cinco partidos
previos capturados. Si faltan IDs estables o historial, deja el evento sin
probabilidad; no rellena 50/50. Los candidatos usan Elo inicial 1500 y K=24.
Es una referencia experimental, todavía no calibrada ni certificada.

## Historial

El archivo diario empieza a capturar tenis desde su despliegue y por sí solo no
incluye temporadas anteriores. Para inicializar el Elo, el workflow manual
`Tennis historical results backfill` incorpora resultados ATP/WTA finalizados
desde los marcadores públicos de ESPN. El backfill requiere un rango de fechas
explícito, se limita a tres años y valida identidades y conflictos antes de
escribir la historia compartida. Solo resultados terminados con IDs ESPN y
ganador explícito se incorporan.

## Siguientes módulos

1. Elo específico por superficie (primero hay que incorporar la superficie a
   las filas de partidos con una fuente verificable).
2. Ranking/seed como señal separada y evaluada.
3. Servicio/retorno y forma reciente, solo con estadísticas prepartido.
4. Descanso, carga de partidos y retiros/estado físico.
5. Formato y ronda del torneo.
6. Evaluación walk-forward por tour, superficie y temporada antes de conectar
   cualquier módulo adicional al porcentaje principal.
