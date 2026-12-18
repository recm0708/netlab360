# Aprobación y restauración de intervenciones desde la consola

## Alcance de aceptación

La operación ordinaria de todo escenario disponible en el catálogo supervisado
debe completarse en la consola web. Conservamos preparación, autorización
explícita, seguimiento del recurso, restauración y comprobación terminal. La
terminal queda para instalación, mantenimiento, diagnóstico y recuperación
excepcional. Diferenciamos las operaciones administrativas sobre la VM, que
requieren salvaguardas externas, de los escenarios de laboratorio.

MASTER puede aprobar después de introducir sus credenciales actuales y un TOTP
nuevo. OPERATOR puede solicitar; no adquiere facultades de aprobación. El
solicitante y el aprobador deben conservar sesiones efectivas durante el consumo
y antes de aplicar el estímulo. Los demás perfiles mantienen su alcance declarado
de lectura. No se amplía el catálogo de acciones ni se acepta un comando o
recurso arbitrario.

## Núcleo candidato G9I

Añadimos rfc_web_approval y rfc_web_identity como componentes separados, aún sin
registrar rutas HTTP ni sockets. Reutilizamos el consumo atómico, digest,
caducidad, exclusión con renombrado y ejecución administrativa, enlace de
registros, comprobación real de restauración y tratamiento de incertidumbre.
La decisión de reautorización se registra con identidad, identificador y digest
sin guardar factores o tokens. La sesión de MASTER se comprueba nuevamente sin
consumir factores. El broker de propuestas continúa sin autoridad de ejecución.

Verificamos el componente con base SQLite y controlador sintéticos, incluyendo
contraseña y TOTP reales de una cuenta de prueba, revocación, repetición,
caducidad, manipulación, cancelación y resultados no verificados. Las pruebas
no intervienen recursos de red.

## Integración y aceptación pendientes

Implementaremos un canal separado y acotado hacia el controlador protegido,
comprobación de identidad Unix y fuente instalada, verificación de los factores
sin privilegios y revalidación del solicitante. La vía HTTP exigirá permisos y
CSRF; no expondrá secretos ni comandos. El trabajador de ejecución no dependerá
de que la pestaña permanezca abierta. La interfaz mostrará estados acreditados,
evitará doble envío y consultará el estado ante pérdida de transporte, sin
repetir una ejecución incierta.

El despliegue deberá conservar la revisión protegida recuperable, la exclusión
con el CLI, el watchdog, la gestión ens33 y el arranque autónomo. Verificaremos
CI, roles, denegaciones y cada escenario por separado desde la interfaz, con
línea base y retorno reales. El mensaje de restauración verificada solo se
publicará por el resultado terminal confirmado; no basta un HTTP 200.

Seguimiento: #295, #211, #242, #294 y #302.


## Candidato G10-D: activación aislada y cola de aprobación

Definimos dos sockets Unix de activación: el de identidad pertenece a root
y el de ejecución es accesible solo al grupo de la API. El trabajador de
identidad conserva el UID de la consola y verifica los factores sin
privilegios. El ejecutor root vuelve a comprobar el controlador fijado,
la identidad de su interlocutor y la exclusión administrativa. No se
introduce un ejecutor de comandos arbitrarios.

La lista fija de acciones web se contrasta con los 42 alcances del catálogo
y del controlador administrativo. Este contraste prueba cobertura de código,
no ejecución en el laboratorio. Incorporamos una cola de propuestas vigentes
para MASTER, separada del alcance histórico de auditoría y del resumen de
SUPPORT. OPERATOR conserva sus solicitudes propias. Una propuesta ajena se
puede autorizar con MFA pero no cancelar desde la sesión de MASTER.

La activación permanece explícita y deshabilitada por defecto. El despliegue
requiere instalar las unidades y fuentes protegidas, incorporar su custodia
al catálogo de recuperación, comprobar la disponibilidad de ambos sockets
y activar NETLAB360_S08_WEB_APPROVAL solamente tras la regresión y CI.
No declaramos aceptación operacional hasta observar los ciclos desde el
navegador. El efecto sobre tráfico, topología, avisos y sonido requiere
evidencias independientes por alcance.

## Flujo directo y medición de ejecución

Incorporamos al candidato un flujo directo de autorización para MASTER.
La selección abre el diálogo sin registrar una solicitud y conserva el
plazo de vigencia de 120 segundos hasta la confirmación explícita.
Al confirmar, vinculamos la aprobación a la solicitud devuelta por el
servidor. No repetimos automáticamente una creación o ejecución incierta.
OPERATOR conserva el flujo separado de solicitud.

Diferenciamos la vigencia de la autorización del tiempo de ejecución.
Obtenemos la duración del diario administrativo protegido, verificando
la vinculación de la solicitud, la acción, el digest y los eventos del
mismo arranque. La medición comprende el consumo administrativo, la
ejecución, la restauración y la comprobación terminal; no representa
necesariamente el tiempo de interrupción del tráfico.

Durante una intervención consultamos la medición mediante rutas de
lectura autorizadas. Si falta evidencia válida, mostramos un valor no
disponible. Conservamos el acceso diferenciado de los perfiles y no
exponemos el diario administrativo ni ampliamos permisos de ejecución.

La regresión aislada no sustituye la aceptación operacional en
navegador, las mediciones independientes de tráfico ni las pruebas
individuales de los escenarios del catálogo.

## Presentación persistente y fechas civiles

Añadimos una tabla auxiliar `request_presentation` en la base supervisada, inicializada bajo la transacción y el bloqueo de custodia existentes. Asignamos una secuencia global persistente por solicitud, incluida la numeración retrospectiva en orden de inserción, sin reconstruir fechas que el registro histórico no conserva. La referencia visible combina la secuencia y el sufijo del identificador; el identificador completo sigue disponible y es la única clave utilizada por la autorización. La secuencia puede mostrar huecos correspondientes a otras solicitudes; no permite consultarlas ni concede permisos adicionales.

Registramos la fecha civil UTC al consumir la autorización (`CLAIMED`) y al registrar un resultado administrativo terminal; en caso de conciliación tardía refleja el momento de registro, no el instante original de restauración. Las solicitudes pendientes, canceladas o expiradas antes de consumo no reciben fechas de ejecución inventadas. Proyectamos inicio únicamente en solicitudes propias y cola autorizada, finalización en trazabilidad completa y ningún identificador ni fecha en el resumen SUPPORT. La interfaz presenta las fechas en la zona America/Panama con hora de 12 horas. Conservamos el tiempo monotónico de ejecución, la vigencia y los digests sin cambios; ante una fecha ausente o un retroceso del reloj no inferimos valores.

La ampliación conserva `application_id`, `user_version`, las tablas originales y sus registros. Antes de activarla exigimos quiescencia, respaldo SQLite coherente y verificación del contenido original; durante la reversión el código anterior puede ignorar la tabla auxiliar sin reemplazar los registros administrativos. No equiparamos una fecha civil registrada a medición de indisponibilidad.
