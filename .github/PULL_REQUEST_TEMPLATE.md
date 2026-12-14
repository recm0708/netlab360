# Revisión de cambios

## Alcance

Describimos el propósito, los componentes modificados, las issues relacionadas y las exclusiones.

## Tareas de implementación

- [ ] Implementar el alcance declarado.
- [ ] Revisar el diff y mantener los contratos y recursos ajenos al alcance.

## Verificación y aceptación

- [ ] Ejecutar las pruebas automatizadas aplicables.
- [ ] Confirmar CI satisfactoria sobre la última revisión, o justificar con evidencia que no aplica.
- [ ] Validar localmente los cambios operacionales o visuales cuando corresponda.
- [ ] Revisar la redacción del equipo, el alcance documental y los enlaces de todos los archivos nuevos o modificados.
- [ ] Revisar el inventario de comentarios y documentar los bloques funcionales e instrucciones complejas de cada fuente modificada; justificar las excepciones por formato o integridad conforme a [CONTRIBUTING](./CONTRIBUTING.md).
- [ ] Verificar que no se incluyen credenciales, claves privadas ni estados personales.
- [ ] Registrar resultados, limitaciones y evidencia de aceptación.

## Metadatos

- [ ] Asignar al menos una etiqueta pertinente y un responsable (assignee); ambos son obligatorios.
- [ ] Asignar milestone si el alcance pertenece a un hito inequívoco; justificar su ausencia para cambios transversales.

## Observaciones

Adaptamos las tareas al alcance antes de la aceptación; las verificaciones no aplicables se explican en lugar de afirmar que se ejecutaron. No fusionamos un PR con casillas pendientes, CI exigible fallida o evidencia insuficiente. Si una nueva revisión modifica un criterio aprobado, volvemos a validarlo. Las tareas del PR no sustituyen los criterios de sus issues. Cada issue requiere etiquetas pertinentes, responsable, milestone y Type nativo cuando GitHub lo permita; las etiquetas tipo:* identifican el dominio técnico, no sustituyen el campo nativo. Una CI histórica fallida se documenta con su resolución y no se presenta como aprobada.

Para crear por CLI o API, utilizar esta misma estructura con criterios concretos y metadatos reales. Un PR transversal con prefijo de fase sin hito debe justificarlo en una línea con el formato Hito transversal: sin milestone. Justificación: seguida del motivo concreto.
