# Integración de incidentes, AIOps e Intent Assurance

## Alcance operacional

Reutilizamos las capacidades de diagnóstico, recomendaciones y
evaluación de intención desarrolladas en el laboratorio.
Distinguimos las observaciones, hipótesis e incidentes candidatos
de los incidentes confirmados y las autorizaciones de cambio.

## Evaluación de intención

Contrastamos los costos explícitos de las ocho interfaces WAN
con el perfil deseado del SoT candidato. Evaluamos de manera
independiente la configuración, preferencia de rutas, adyacencias
OSPF y disponibilidad HTTP observada.

No presentamos la selección de rutas como una medición de
disponibilidad extremo a extremo. Una desviación de configuración
no implica necesariamente una interrupción del servicio.

## Adquisición protegida

Reutilizamos el supervisor RCA y las identidades verificadas de
los tres routers. Restringimos las consultas a operaciones
explícitas de lectura y conservamos únicamente los campos de
costos requeridos por la auditoría.

El estado deseado se obtiene de una copia protegida del SoT.
La configuración completa de los routers permanece fuera de
los resultados publicados.

## Contrato y vigencia

Vinculamos la auditoría con un corte RCA validado y exigimos
alineación temporal. Recalculamos el resultado antes de aceptarlo
y distinguimos las observaciones vigentes de las históricas.

Conservamos el contrato RCA existente y utilizamos un contrato
independiente para la evaluación de intención. Ninguno de los
resultados constituye una autorización de ejecución o cambio.

## Integración periódica prevista

Coordinamos la adquisición mediante el bloqueo existente del
broker, sin introducir un temporizador adicional. La publicación
de intención es independiente de la publicación RCA, de manera
que un fallo de auditoría no invalide un diagnóstico correcto.

### Integración del supervisor

Publicamos primero el resultado RCA y posteriormente la
evaluación de intención dentro del mismo ciclo protegido.
Utilizamos archivos independientes y sustitución atómica
para evitar publicaciones parciales.

Acotamos el presupuesto temporal de la auditoría y
rechazamos los resultados vencidos antes de publicarlos.
Cuando la adquisición complementaria falla, conservamos
el diagnóstico RCA y el último resultado válido de intención.

La presentación conjunta deberá verificar la correspondencia
entre los cortes, evitando combinar resultados de distintas
adquisiciones como si fueran una evaluación simultánea.

La integración del supervisor se valida antes del despliegue
operacional y no introduce un temporizador adicional.

## Consulta asesora integrada

Exponemos una consulta autenticada de solo lectura mediante
el endpoint GET de AIOps. Reutilizamos la resolución de sesión,
la exclusión de consultas concurrentes y la revalidación de
identidad antes de devolver los resultados.

Contrastamos el contenido completo del corte RCA con la
evaluación de intención. Cuando los cortes no coinciden,
conservamos el diagnóstico disponible sin presentar costos
de otro ciclo como parte de una evaluación simultánea.

Recalculamos las recomendaciones a partir de las hipótesis
y conservamos los identificadores de evidencia. Las guías
de actuación permanecen declarativas y sus referencias
proceden del corpus documental propio.

## Presentación operacional

Integramos la consulta asesora en la subpágina de incidentes.
Distinguimos candidatos, hipótesis, brechas de cobertura y
recomendaciones de los incidentes confirmados.

Reutilizamos el formato de tablas, las variables temáticas
y el mecanismo de conservación de desplazamiento de la
consola. No incorporamos temporizadores adicionales.

La caducidad visual utiliza límites conservadores de vigencia.
Los resultados históricos pueden consultarse con su condición
explícita, sin presentarlos como estado actual ni conceder
autorización de intervención.

## Continuidad visual de las consultas operacionales

Actualizamos los componentes de presentación mediante
reconciliación incremental de sus nodos. Conservamos las
estructuras, posiciones y desplegables cuando la identidad
de sus elementos no cambia.

Evitamos reconstrucciones generales durante las consultas
periódicas. Las vistas actualizan sus observaciones, estados
y fechas de adquisición sin navegar nuevamente al documento.

Las gráficas y los controles interactivos conservan sus
controladores específicos. No aplicamos indiscriminadamente
la reconciliación de presentación a controles que poseen
manejadores propios de ejecución o exportación.

Cuando una evaluación de intención no corresponde al corte
RCA disponible, mantenemos la estructura de las cinco
dimensiones y ocho interfaces WAN, indicando ausencia de
datos en lugar de conservar valores ajenos al corte.

Distinguimos los estados históricos de los vigentes.
La continuidad visual no altera las políticas de caducidad
ni la eliminación de información al finalizar una sesión.

Presentamos las referencias documentales mediante títulos
descriptivos y extractos consultables. Conservamos sus
identificadores, procedencia y contenido original sin
interpretar los datos documentales como código ejecutable.

Aplicamos este criterio de presentación a las nuevas vistas
operacionales y exigimos pruebas de continuidad antes de
aceptar sus actualizaciones automáticas.

### Representación de los extractos

Conservamos los saltos de línea del corpus para representar
párrafos, encabezados y tablas documentales. Validamos la
estructura del extracto de disponibilidad HTTP utilizando
el contenido original del índice, sin modificar su procedencia.

El formato en línea y los bloques YAML se presentan como
contenido de lectura, sin interpretar HTML ejecutable.
