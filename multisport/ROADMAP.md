# Ruta para predicciones de producción PULSO

PULSO ya tiene una corrida multideporte programada, archivo inmutable de pronósticos, liquidación contra resultados, cohortes prospectivos y reportes de preparación para certificación. La tarea pendiente es cerrar la puerta de publicación, completar la cobertura real por deporte y demostrar calidad fuera de muestra; no volver a construir esos componentes desde cero.

## Dos decisiones separadas

1. **Servicio:** qué versión fue autorizada manualmente para emitir el pronóstico operativo de un deporte.
2. **Validación predictiva:** qué versión superó la evaluación temporal, trazabilidad y revisión independiente.

Una versión servida puede seguir sin certificar; PULSO debe mostrarlo claramente. Una versión certificada no se activa sola. La cuota de apuestas no puede alimentar ni inicializar la probabilidad deportiva.

## Secuencia de PRs

1. **Contrato de servicio y certificación (PR actual):** registrar estado de servicio aparte de estado de validación; exigir aprobación humana con referencia de decisión y plan de reversión para servir una versión. No promover automáticamente.
2. **Aplicar el registro al ciclo diario:** cada deporte identifica versión base/challenger, consulta su autorización, publica solo la salida configurada y guarda en cada emisión el estado de certificación. Sin registro o error de versión, informar el bloqueo.
3. **Cobertura de calendario y publicación:** verificar por liga que todos los partidos elegibles del calendario estén representados; separar sin partido, fuente caída, fixture no enlazado y predictor faltante. PULSO nunca debe decir jornada completa si faltan fixtures o pronósticos.
4. **Cerrar los conectores prioritarios:** NBA y NHL primero, con fuentes, captura prepartido, frescura, resolución de identidad, estados y efecto registrado por módulo. Después NFL. En todas, la falta de una variable no inventa ajustes.
5. **Completar cobertura de modelos:** definir y evaluar por separado las competiciones de fútbol que hoy carecen de predictor; construir predictor y validación de tenis antes de presentarlo como deporte con pronósticos.
6. **Evaluar y certificar por versión:** comparar base y challenger sobre los mismos encuentros y cortes temporales, con Brier, log loss, calibración, cobertura, incertidumbre pareada y ablations. La certificación exige un holdout maduro, linaje completo y revisión independiente; no basta con una corrida exitosa ni con acertar una jornada.
7. **Mostrar la procedencia en PULSO:** etiqueta inequívoca Base/Experimental, estado Servido/Certificado, hora de corte, cobertura, fuentes faltantes y cambios frente a la emisión anterior. Mantener el diseño legible y enlazar al historial de cada partido.
8. **Operación y reversión:** alertas por workflow fallido, retraso, baja cobertura, publicación ausente o regresión de calibración. Probar rollback a la última versión previamente autorizada y mantener el archivo append-only.

## Estado de partida medido

El reporte actual de preparación para certificación (frontend/data/certification-readiness-latest.json, generado el 13 de diciembre de 2026) contiene 15 combinaciones de deporte/versión evaluadas y ninguna certificada. Los bloqueos comunes incluyen comparación walk-forward pareada, revisión independiente, holdout prospectivo incompleto y falta del paquete de evidencia. Algunos grupos tienen además linaje incompleto.

La evaluación reciente (frontend/data/forecast-evaluation-latest.json) procesó 1.189 snapshots, 939 resultados asentados y 35 grupos con métricas. También advierte que 423 sub-hashes antiguos no se pueden verificar independientemente. Es suficiente para demostrar que existe operación y aprendizaje en marcha; aún no basta para afirmar que las versiones están certificadas.

El estado diario es dinámico, por lo que la fuente de verdad son los JSON enlazados y no cifras copiadas permanentemente a esta hoja de ruta.

## Criterios de salida por deporte

Un deporte llega a **producción operativa** cuando puede emitir, congelar, persistir y servir una probabilidad para cada fixture elegible, reportar cobertura exacta y revertir a una versión aprobada. Debe etiquetar la validación vigente sin ocultar que puede estar pendiente.

Un modelo llega a **producción certificada** solo después de superar el protocolo independiente registrado por versión. Si el deporte carece de predictor o la jornada no está cubierta, PULSO lo declara; no fabrica porcentajes.

## Orden de inicio

Implementar PR 1 y PR 2 antes de ajustar parámetros. Luego cerrar cobertura y trazabilidad de NBA/NHL con sus fuentes actuales, seguido por NFL. La maduración de cohorts ocurre en paralelo. Fútbol fuera de EPL y tenis requieren trabajo de modelo propio antes de declararse cubiertos.
