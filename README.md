# PULSO — plataforma de pronósticos deportivos

PULSO genera, congela, publica y evalúa pronósticos prepartido para NBA, NFL, NHL y fútbol. El repositorio también contiene investigación de tenis y módulos experimentales específicos por deporte.

## Producción operativa y certificación

La corrida diaria multideporte publica los pronósticos disponibles, conserva sus revisiones y los liquida contra resultados oficiales. **Que un pronóstico se ejecute y se publique no significa que el modelo esté estadísticamente certificado.** PULSO mantiene separadas la autorización para servir una versión y la evidencia de su calidad predictiva.

Los modelos certificados deben cumplir el protocolo temporal, la trazabilidad de datos y la revisión independiente. Los modelos base o challengers que no superen esa puerta se identifican como no certificados; no se presentan como modelos validados. Ningún proceso promueve una versión automáticamente.

## Deportes

- **NBA:** baselines y challengers, con captura de fuentes de disponibilidad y módulos de rotación/emparejamientos en evaluación.
- **NHL:** baseline y escenarios experimentales; captura prepartido, datos históricos y seguimiento prospectivo.
- **NFL:** baseline Elo y estudios de disponibilidad, EPA y roles de jugadores.
- **Fútbol:** predictor Poisson de Premier League; otras ligas requieren un modelo compatible antes de publicar probabilidades.
- **Tenis:** calendario y estructura compartida; predictor y validación específicos aún pendientes.

La cobertura se informa por jornada y deporte. Si un encuentro no tiene un baseline admisible, se registra como pendiente o sin pronóstico; no se rellena con una probabilidad inventada. Las cuotas de apuestas no son entradas del modelo deportivo.

## Flujo diario

El workflow `Five-sport daily fixtures and results` recoge jornadas y resultados, genera las predicciones disponibles, guarda revisiones inmutables, calcula métricas y actualiza los cohortes prospectivos. Los detalles de cobertura y certificación están en:

- [Estado de predicciones y cobertura](frontend/data/forecast_status.json)
- [Evaluación de resultados](frontend/data/forecast-evaluation-latest.json)
- [Preparación para certificación](frontend/data/certification-readiness-latest.json)
- [Política de producción](multisport/PRODUCTION_READINESS.md)

## Desarrollo

El núcleo compartido está en `multisport/`; cada predictor y sus variables permanecen específicos de su deporte. Consulta [el ciclo de vida](multisport/MODEL_LIFECYCLE.md) y [el plan de preparación](multisport/ROADMAP.md).

Las pruebas de contrato no sustituyen la evaluación cronológica con resultados fuera de muestra. No cambies la probabilidad servida por una señal nueva hasta registrar su procedencia, efecto y comparación pareada con el baseline.
