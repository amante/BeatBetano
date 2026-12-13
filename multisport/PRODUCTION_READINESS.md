# Estado de preparación para predicciones de producción

Fecha de auditoría: 13 de diciembre de 2026, a partir de los archivos de estado en main.

## Qué ya opera

- El workflow Five-sport daily fixtures and results corre dos veces al día y también puede iniciarse manualmente.
- Guarda revisiones inmutables de pronósticos, asocia resultados finales, calcula Brier/log loss y mantiene cohortes prospectivos.
- El archivo reciente de evaluación contiene 1.189 snapshots, 939 resultados asentados y 35 grupos con métricas.
- La recuperación histórica NHL ahora conserva la base verificada y los partidos nuevos; la corrida diaria de Stats tiene su propia ruta persistente autorizada.

Esto demuestra una **operación de publicación**, no que los modelos hayan probado calidad predictiva suficiente.

## Bloqueos medidos

El archivo certification-readiness-latest.json reporta 15 pares deporte/versión evaluados y 0 certificados. Los bloqueos comunes son falta de comparación walk-forward pareada, revisión independiente, madurez del holdout y paquete de evidencia. Hay además versiones con linaje incompleto. La evaluación marca 423 sub-hashes históricos como no verificables por el alcance usado en versiones antiguas.

En forecast_status.json la cobertura es por corrida y no puede extrapolarse a todos los días. Por ejemplo, el estado del 13 de diciembre registra 4 de 4 fixtures NBA con probabilidad base, pero 0 juegos con integración de investigación deportiva completa; fútbol registra una cobertura parcial y el baseline actual solo admite Premier League. Estos avisos deben ser visibles y no ocultarse detrás de una corrida verde.

## Alcance del PR actual

Este PR prepara la puerta de liberación: el registro diferencia el permiso humano de servir una versión de su certificación estadística. Exige referencia de aprobación, responsable, fecha y versión de reversión para marcar una versión como serving. Un modelo servido sin validación independiente queda explícitamente como serving_uncertified. No se habilita automáticamente ninguna versión existente. El PR siguiente conecta el estado al ciclo diario; mientras una versión no esté registrada, la emisión histórica queda etiquetada como legacy_unregistered en sus nuevos snapshots.

## Siguientes entregas

1. Conectar el registro al pipeline multideporte para guardar en cada snapshot la versión, aprobación y certificación; las versiones explícitamente paused/not_served deben bloquear nuevas emisiones.
2. Revisar el inventario de versiones actuales y registrar la versión base que continuará servida por deporte, con aprobación humana y rollback. Mantener los challengers separados; no inferir aprobación ni normalizar IDs ambiguos.
3. Endurecer la verificación de cobertura de fixtures por competición y separar fuente fallida, partido sin predictor, partido iniciado y día sin partidos.
4. Completar los conectores con evidencia prepartido por deporte: disponibilidad, alineación, portero, rol y tiempo de captura. Cada señal debe incluir fuente, certeza y delta antes/después cuando afecte al challenger.
5. Cerrar linaje y evaluación por versión: identidad de código y datos, misma muestra para baseline/challenger, walk-forward, métricas propias del mercado, calibración e incertidumbre.
6. Ampliar fútbol más allá de EPL y construir tenis antes de declarar esos deportes cubiertos por pronósticos.
7. Renderizar en PULSO etiquetas separadas para Base, Experimental, Servido y Certificado; nunca deducir una etiqueta de la otra.
8. Añadir alertas de cobertura, retraso, error de publicación y regresión; ensayar rollback.

## Definición de terminado

**Producción operativa:** una versión aprobada emite, congela, persiste y publica un pronóstico para cada fixture elegible; PULSO informa la cobertura, origen, corte de datos y estado de validación y permite revertir la versión.

**Producción certificada:** además de lo anterior, la versión supera el protocolo independiente fuera de muestra y su evidencia puede reproducirse desde las fuentes y el código archivados.

Una predicción puede estar operativa sin certificación, pero PULSO debe mostrar ambas condiciones con claridad. La ejecución del workflow, los tests y el resultado de una sola jornada no bastan para certificar el modelo.
