# Tenis: predictor base

La primera versión es un **Elo general por jugador**, con ATP y WTA separados.
Usa exclusivamente resultados finales del archivo prospectivo ESPN y excluye
los partidos iniciados en la fecha UTC de la corrida para conservar un corte
conservador. El modelo no usa cuotas.

Solo emite un candidato cuando ambos jugadores tienen al menos cinco partidos
previos capturados. Si faltan IDs estables o historial, deja el evento sin
probabilidad; no rellena 50/50. Los candidatos usan Elo inicial 1500 y K=24.
Es una referencia experimental, todavía no calibrada ni certificada.

## Siguientes módulos

1. Elo específico por superficie.
2. Ranking/seed como señal separada y evaluada.
3. Servicio/retorno y forma reciente, solo con estadísticas prepartido.
4. Descanso, carga de partidos y retiros/estado físico.
5. Formato y ronda del torneo.
6. Evaluación walk-forward por tour, superficie y temporada antes de conectar
   cualquier módulo adicional al porcentaje principal.
