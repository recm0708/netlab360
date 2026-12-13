# Reglas de aceptación y metadatos de GitHub

## Pull requests

Cada PR debe identificar su alcance, issues relacionadas, etiquetas pertinentes y al menos un responsable. La milestone es obligatoria si el alcance pertenece a un hito inequívoco; para trabajo transversal se documenta la ausencia de milestone. Las etiquetas de fase no sustituyen esta decisión.

La fusión requiere una lista de tareas completa, evidencia de las comprobaciones aplicables y CI satisfactoria sobre la revisión final. Las verificaciones omitidas deben justificarse. Un commit nuevo que afecte un criterio obliga a revalidarlo. No cerramos un PR como completado ni lo fusionamos con tareas pendientes o comprobaciones exigibles fallidas. Un PR abandonado se cierra sin afirmar que fue implementado, con motivo explícito.

## Issues

Toda issue debe tener título y alcance, criterios de aceptación, etiquetas, al menos un responsable, milestone y Type nativo. Task representa trabajo acotado o validación; Feature, funcionalidad nueva; Bug, defecto reproducible. Usamos los tipos disponibles en GitHub, no creamos tipos nuevos sin una decisión explícita. Las etiquetas tipo:* clasifican el dominio técnico y no sustituyen Type. El cierre como completada exige todos los criterios aplicables; duplicadas o descartadas conservan su motivo real mientras se revisa su depuración.

## Depuración del seguimiento

Eliminamos una issue duplicada únicamente después de identificar la original, trasladar los criterios o información vigente que falten y corregir las referencias activas. Eliminamos una actividad no planificada solo cuando el equipo confirma que queda definitivamente fuera del alcance; una actividad aplazada se conserva en su hito. Antes de la eliminación definitiva conservamos una copia privada fuera del repositorio y verificamos que no se pierdan tareas vigentes. Las issues completadas y los PR fusionados se conservan. No se reutilizan números ni se elimina documentación técnica propia de los componentes. La eliminación de una issue no equivale a completar sus criterios.

## Conciliación histórica

Conservamos estados, autores, commits, fechas, descripciones y resultados originales. Las tareas reconstruidas acreditan integración, no pruebas no documentadas. Una ejecución fallida no se convierte en satisfactoria por normalizar las tareas. Auditamos el fallo, conservamos su registro y documentamos la comprobación correctiva en una revisión posterior, sin reescribir el historial.

## Aplicación

Consultamos metadatos antes de fusionar o cerrar. La plantilla y la auditoría apoyan este procedimiento; no constituyen por sí solas un bloqueo de protección de ramas. Los resultados ambiguos se resuelven por alcance y evidencia, no por asignaciones masivas arbitrarias.

## Revisión editorial y comentarios

Aplicamos las [convenciones de contribución](../../.github/CONTRIBUTING.md) a todos los cambios, incluidos código, pruebas y configuración. Revisamos comentarios por bloque funcional y la redacción de las decisiones y resultados desde la perspectiva del equipo. La comprobación estructural apoya la revisión del diff; no acredita por sí sola la calidad de los comentarios. Conservamos las excepciones documentadas de formato, integridad y procedencia.

## Guarda automatizada de cierre

El workflow CI · Control de cierre reevalúa las listas de tareas de la descripción de cada solicitud abierta y registra el contexto de commit `netlab360/cierre`. Los ejemplos cercados, comentarios HTML y citas no cuentan como tareas; una descripción sin tareas, una tarea pendiente o vacía, o un borrador no supera el control. El resultado no acredita la ejecución de una prueba: la revisión técnica y la regresión siguen siendo obligatorias. No retiramos criterios sin documentar su traslado o cancelación y conservar el seguimiento abierto.

En un cierre incorrecto, la guarda intenta reabrir una issue o una solicitud no fusionada. Si la fusión ya ocurrió o no puede reabrirse, registra una incidencia de seguimiento sin revertir cambios. La validación se ejecuta con código de la rama principal y no ejecuta contenido del solicitante. La revisión manual contrasta las solicitudes abiertas sin modificar registros históricos en masa. El control es eventual: un cambio de descripción o cierre puede ocurrir antes de que Actions procese el evento. La validación inmediatamente anterior a la fusión sigue siendo necesaria.

Para imponer el bloqueo desde GitHub se requiere una protección efectiva sin excepciones administrativas, con el contexto de cierre y los jobs de regresión integral obligatorios. La regresión integral se ejecuta para todos los PR; los filtros de push se conservan. La protección y sus fuentes se comprobarán en el repositorio real antes de declarar el mecanismo activo. Si la configuración del plan o los permisos no permite imponerla, conservaremos la revisión previa obligatoria y registraremos esa limitación. Las ramas dependientes requieren la versión de la automatización correspondiente; una comprobación del candidato no acredita que sus eventos ya estén habilitados en producción.

## Estructura desde la creación

Los formularios Feature, Task y Bug solicitan alcance, criterios y evidencia prevista. La plantilla de PR conserva la lista de implementación y aceptación. La guarda contrasta tareas presentes, etiquetas temáticas del catálogo, fase, responsable, hito y Type nativo según corresponda; informa carencias en registros abiertos y rechaza cierres incompletos. No exige terminar las tareas para abrir una issue. No asigna etiquetas por palabras clave ni acredita la pertinencia semántica automáticamente. Los formularios orientan la creación en la interfaz; la API y CLI requieren validación adicional. El control es posterior al evento y no impide por sí mismo una creación incorrecta.
