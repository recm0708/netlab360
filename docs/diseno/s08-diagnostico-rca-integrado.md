# Diagnóstico operacional y correlación de evidencias

## Alcance

Integramos las observaciones topológicas, la telemetría,
las lecturas FRR y la inferencia exploratoria en un contrato
común de diagnóstico operacional. Reutilizamos el motor RCA
existente y conservamos sus identidades y resultados históricos.

El contrato permite distinguir observaciones, inferencias,
hipótesis e incidentes candidatos. No confirma automáticamente
causas raíz ni concede autorización para intervenir la red.

## Fuentes y procedencia

| Fuente | Alcance |
|---|---|
| NOC | Topología, estados administrativos y servicios |
| Prometheus | Telemetría y estado de adquisición |
| FRR | Adyacencias OSPF y selecciones FIB |
| Inferencia interna | Dos rutas ICMP desde HQ |

Conservamos el inventario de 58 señales y 18 contextos.
La procedencia efectiva de la inferencia corresponde al snapshot
interno protegido. Las identidades históricas del contrato
de eventos permanecen sin modificaciones.

## Contrato de integración

El esquema `NETLAB360_S08_RCA_SNAPSHOT_V1` contiene la ventana
de adquisición, la procedencia, las observaciones normalizadas,
los contextos, las correlaciones, las hipótesis y los incidentes
candidatos.

La serialización se limita a 1 MiB. Rechazamos claves JSON
duplicadas, valores no finitos y proyecciones incompatibles
con los resultados recalculados.

No publicamos las respuestas originales completas de las fuentes.
La procedencia inferencial se contrasta con las dos observaciones
normalizadas durante la construcción del snapshot.

Un incidente candidato requiere referencias utilizables según
el clasificador de evidencias. Los candidatos excluidos se
conservan identificados para revisión técnica.

## Vigencia e incertidumbre

La correlación conserva un máximo de 10 segundos entre
observaciones relacionadas. La ventana de adquisición admite
hasta 30 segundos de duración y 60 segundos de amplitud.

La vigencia individual conserva los límites originales:
30 segundos para inferencia y 60 segundos para las demás
observaciones.

Diferenciamos una ventana reciente de un resultado histórico,
una ventana futura o una abstención temporal. Una ventana
reciente no representa una medición simultánea ni acredita
disponibilidad global de la red.

Los pares correlacionados no constituyen mediciones
estadísticamente independientes. El orden de las hipótesis
es ordinal, no una probabilidad de causalidad ni una prioridad
automática de intervención.

## Seguridad y aceptación

El contrato es independiente del servicio HTTP, no ejecuta
consultas de adquisición y no modifica bases históricas.
La publicación protegida y la presentación autenticada
requieren validaciones posteriores.

La verificación del contenido no sustituye el control de
propiedad, permisos y procedencia del archivo publicado.

Implementación: [contrato RCA](../../scripts/s08/contrato_rca.py).
Pruebas: [contrato de integración](../../tests/test_s08_rca_contract.py).

## Proveedor operacional protegido

Separamos la lectura privilegiada de FRR del cálculo de
evidencias, correlaciones e hipótesis. El supervisor comprueba
la identidad de los routers y consulta exclusivamente las
adyacencias OSPF y selecciones FIB previstas.

El registro protegido de identidad de los routers se instala bajo control de root.
No se utiliza el directorio personal del operador como fuente
de identidad de un servicio privilegiado.

El proceso de cálculo recibe las observaciones FRR y el snapshot
de inferencia mediante un canal local acotado. Consulta NOC y
Prometheus mediante los adaptadores existentes. No requiere
privilegios administrativos, acceso Docker ni autorización
para ejecutar pruebas activas.

Compartimos el bloqueo de exclusión con el broker y el proveedor
de inferencia. Ante ocupación, omitimos el ciclo sin iniciar
consultas concurrentes protegidas. La ventana anterior conserva
su fecha y se evalúa nuevamente al consultarla.

La publicación utiliza un archivo temporal con permisos
restrictivos y sustitución atómica dentro del directorio protegido.
Recalculamos las proyecciones y contrastamos las observaciones
FRR e inferenciales antes de publicar.

La cadencia inicial propuesta es de 15 segundos, con un límite
de ejecución del servicio de 35 segundos. Validaremos el
comportamiento temporal y la coexistencia operacional antes
de acreditar disponibilidad periódica.

La instalación, las identidades de ejecución, los controles
del sistema de archivos y la recuperación autónoma requieren
aceptación en el entorno operacional.

Implementación: [proveedor RCA](../../scripts/s08/proveedor_rca.py)
y [supervisor de publicación](../../scripts/s08/publicar_rca.py).
Pruebas: [proveedor protegido](../../tests/test_s08_rca_provider.py).

## Separación del código y el registro privado de identidad

Instalamos el código con propiedad administrativa y permisos
de lectura y recorrido para el trabajador no privilegiado.
El registro de identidad permanece en un subdirectorio
privado de root, sin acceso para el trabajador ni para el
servicio web.

La unidad limita los archivos producidos a 2 MiB; el contrato
de publicación conserva su límite independiente de 1 MiB.

## Consulta HTTP autenticada

Exponemos el diagnóstico operacional mediante `GET /api/v1/rca`.
La consulta admite sesiones de visualización y operación, sin
conceder autoridad para intervenir la infraestructura.

El lector utiliza una ruta fija, verifica propietario, grupo,
permisos, tipo y tamaño del archivo. Rechaza enlaces simbólicos
y vuelve a validar el contrato de correlación publicado.

Importamos los módulos compartidos mediante un espacio de
nombres propio, conservando la ejecución directa de las
herramientas originales y evitando cambios en las rutas
globales de importación.

Separamos el resultado de la ventana original de su vigencia
al momento de consultar. Una ventana histórica conserva
sus observaciones para revisión, pero no aporta un diagnóstico
actual. Los resultados futuros no se exponen como observaciones
utilizables.

La consulta no admite parámetros, comandos, rutas alternativas
ni solicitudes para iniciar nuevas adquisiciones. La ausencia
de datos no se interpreta como fallo de infraestructura.

Mantenemos independientes las consultas de inferencia
exploratoria, asesoramiento histórico y diagnóstico operacional
integrado.

Implementación: [lector RCA](../../servicios/consola-s08/api/rca_reader.py)
y [ruta autenticada](../../servicios/consola-s08/api/rca_http.py).
Pruebas: [contrato HTTP](../../tests/test_s08_rca_api.py).

### Compatibilidad de importaciones

Verificamos la reutilización del contrato RCA mediante un
intérprete independiente, sin directorios compartidos en
las rutas globales de importación ni módulos absolutos
precargados por las pruebas.

Contrastamos la operación de referencia, la ausencia de
inferencia y una indicación inferencial de degradación
no confirmada. Conservamos los resultados originales y
la compatibilidad con la ejecución directa de las
herramientas compartidas.

## Presentación del diagnóstico operacional

Conservamos separadas la inferencia exploratoria de las rutas
HQ y la correlación operacional de las cuatro fuentes.
La presentación del diagnóstico no convierte inferencias
ni correlaciones en causas raíz confirmadas.

Mostramos la cobertura de observaciones, los contextos,
los pares correlacionados, las hipótesis, los incidentes
candidatos y las brechas de cobertura.

Las hipótesis conservan referencias a sus evidencias
principales, favorables, contrarias y desconocidas,
junto con su alcance y sus limitaciones.

La presentación distingue la vigencia original del corte
de la elegibilidad al momento de consultar. Aplicamos el
tiempo monotónico transcurrido para evitar que una consulta
conservada permanezca indefinidamente como diagnóstico actual.

Utilizamos componentes de texto y tablas de solo lectura,
sin interpretar contenido HTML recibido ni ejecutar acciones.
Los estilos reutilizan las variables de los temas existentes.

Implementación: [modelo visual RCA](../../servicios/consola-s08/ui/static/rca.js).
Pruebas: [presentación RCA](../../tests/test_s08_rca_visual.py).

### Integración con la consola autenticada

Integramos el panel operacional en la vista de diagnóstico
inteligente, conservando las tarjetas de inferencia exploratoria.

Reutilizamos el control global de actualización y limitamos
la lectura al endpoint autenticado. La caducidad visual
continúa evaluándose aunque desactivemos la actualización
automática.

Invalidamos respuestas pendientes al retirar o cambiar
la identidad de sesión. Si una consulta está ocupada,
conservamos el resultado anterior sin prolongar su vigencia.

Preservamos las secciones desplegadas durante el repintado.
La consulta utiliza el transporte HTTP existente, con un
límite de respuesta acotado y sin almacenar resultados
privados en el navegador.

### Legibilidad y trazabilidad de las correlaciones

Utilizamos distribuciones independientes para las tablas de
fuentes, evidencias y pares correlacionados, evitando que
hereden los anchos de las vistas de supervisión WAN y LAN.

Presentamos las evidencias relacionadas en columnas separadas,
con referencias compactas asociadas al corte consultado.
Conservamos los UUID completos en la tabla de evidencias y
los códigos originales de clasificación como información
complementaria de la presentación.

Mantenemos el desplazamiento dentro de las tablas cuando
el espacio disponible es reducido. Los estilos reutilizan
las variables de los temas de la consola sin modificar
los contratos ni los resultados del diagnóstico.

### Conservación de la posición de consulta

Reutilizamos la alineación izquierda, el espaciado y las
reglas tipográficas comunes de las tablas de la consola.
Mantenemos distribuciones propias para evitar desbordamientos
de los identificadores y las descripciones. Los intervalos
temporales se alinean a la derecha, sin divisores verticales,
y se presentan con seis posiciones decimales, conservando
el valor original.

Reutilizamos un mecanismo de conservación del desplazamiento
en los repintados sincrónicos de la consola. Recuperamos
la posición del área principal y de las tablas mediante
referencias estables, sin asociar una posición a una espera
de red que pueda coincidir con el desplazamiento del usuario.

Preservamos las restricciones de sesión, los contratos HTTP
y la eliminación de contenido privado al perder la identidad.
Las pruebas de presentación comprueban la restauración de
coordenadas y la independencia de los contextos reconstruidos.
