# Consola interactiva

## Descripción

Integramos progresivamente las fuentes operacionales del
laboratorio en una aplicación local, sin sustituir los servicios
aceptados previamente.

## Componentes

| Componente | Función |
|---|---|
| [api/ui_http.py](api/ui_http.py) | Publicación de HTML y recursos visuales fijos |
| [ui/login.html](ui/login.html) | Acceso independiente |
| [ui/index.html](ui/index.html) | Consola autenticada y navegación |
| [api/advisory_reader.py](api/advisory_reader.py) | Resúmenes históricos de la API Unix S07 |
| [Pruebas del asesor](../../tests/test_s08_advisory.py) | Identidad del servidor, vigencia y límites de lectura |
| [api/inference_reader.py](api/inference_reader.py) | Inferencia exploratoria S06 mediante NOC |
| [Pruebas de inferencia](../../tests/test_s08_inference.py) | Abstención, vigencia y acceso HTTP |
| [api/history_reader.py](api/history_reader.py) | Series históricas delimitadas de scrapes reales |
| [api/history_http.py](api/history_http.py) | Consulta histórica autenticada |
| [Pruebas de históricos](../../tests/test_s08_history.py) | Límites, procedencia y autorización |
| [api/prometheus_reader.py](api/prometheus_reader.py) | Métricas de scrapes mediante el adaptador S07 |
| [Pruebas de métricas](../../tests/test_s08_metrics.py) | Reutilización, vigencia y acceso HTTP |
| [api/readers.py](api/readers.py) | Lectura fija de exporter S04 y NOC S05 |
| [api/debug_http.py](api/debug_http.py) | Catálogo y diagnóstico técnico restringido |
| [Pruebas de diagnóstico técnico](../../tests/test_s08_debug.py) | Autorización, límites y proyección |
| [api/source_http.py](api/source_http.py) | Consulta de observaciones autenticada |
| [Pruebas de lectores](../../tests/test_s08_readers.py) | Transporte, vigencia y alcance de fuentes |
| [api/main.py](api/main.py) | Servidor HTTP de arranque y rutas públicas mínimas |
| [api/auth_http.py](api/auth_http.py) | Login, identidad, roles y cierre de sesión HTTP |
| [api/sessions.py](api/sessions.py) | Sesiones opacas, expiración y revocación |
| [Pruebas HTTP de autenticación](../../tests/test_s08_auth.py) | Validación con cuentas sintéticas |
| [api/profiles.py](api/profiles.py) | Persistencia de perfiles y permisos funcionales iniciales |
| [Pruebas de perfiles](../../tests/test_s08_profiles.py) | Migración v3, aislamiento de perfiles y permisos |
| [api/security.py](api/security.py) | Identidades locales, roles y derivación scrypt |
| [Pruebas de identidades](../../tests/test_s08_identity.py) | Migración y verificación de cuentas sintéticas |
| [api/storage.py](api/storage.py) | Inicialización y comprobación de SQLite privado |
| [Pruebas de persistencia](../../tests/test_s08_storage.py) | Migración, permisos y conservación de bases |
| [api/models.py](api/models.py) | Esquemas Pydantic de metadatos públicos |
| [Pruebas de API](../../tests/test_s08_api.py) | Validación HTTP y restricciones de arranque |
| [api/contracts.py](api/contracts.py) | Contrato puro de metadatos de fuentes |
| [Pruebas de contratos](../../tests/test_s08_contracts.py) | Validación offline de vigencia, estado y límites de confianza |

## Alcance

El contrato no ejecuta consultas ni concede privilegios.
Incorporamos un servidor de arranque con dos rutas públicas
de metadatos, sin datos operacionales ni autorización.
Incorporamos una base SQLite privada de inicialización explícita.
Integramos la autenticación HTTP como modo explícito sobre SQLite v2
y v3. La migración v3 explícita añade perfiles opcionales, sin alterar
las cuentas ni sesiones. No habilitamos administración de terceros ni
MFA hasta validar sus controles por separado. Conservamos el esquema v2
para instalaciones anteriores; la restauración requiere la copia previa.
Integramos los lectores de exporter, NOC, Prometheus, inferencia S06 y
asesor S07. Incorporamos la estructura visual y el acceso gráfico; la navegación
de detalle y las acciones se ampliaron con los módulos de pruebas, observabilidad, diagnóstico y solicitudes supervisadas. La disponibilidad de una ruta no garantiza la de su fuente.

## Panel operacional

Integramos /home con las cuatro rutas autenticadas de observaciones.
Mostramos nueve indicadores y una tabla de procedencia, alcance y vigencia
a partir del inventario fijo de 35 registros (30 operacionales, dos
inferencias y tres resúmenes históricos). Las consultas son independientes,
con actualización manual y automática cada 15 segundos mientras la
página es visible y la sesión está vigente, sin renovar la inactividad.
La vigencia caduca también entre consultas; descartamos detalles vencidos.
No interpretamos disponibilidad administrativa como conectividad, ni
inferencias como incidentes confirmados. Conservamos el estado global
desconocido hasta contar con criterios operacionales específicos.
Las capacidades técnicas quedan en un panel desplegable.

## Históricos de observabilidad

Incorporamos la ruta autenticada GET /api/v1/history/{group}/{window}.
Los grupos permitidos son collection, routers, wan y vlan, y las ventanas
son 5m, 15m y 1h. Consultamos únicamente series del exportador registrado
en Prometheus por selectores fijos. Conservamos los timestamps reales de
scrape mediante vectores de rango, no una interpolación de query_range.
Condicionamos métricas dependientes a scrapes y lecturas válidas del mismo
instante; los valores no observables se representan como nulos.
Limitamos a 2000 muestras por serie, 1 MiB de respuesta de origen,
una adquisición concurrente y dos segundos entre solicitudes.
No conservamos datos históricos en almacenamiento web ni sustituimos
la base TSDB. Los grupos describen disponibilidad de scrape, existencia
de contenedores y estado administrativo; no acreditan conectividad.
En /observability representamos muestras con Plotly.js local, bandas por
recurso, zoom, leyendas y fechas en Panamá. No unimos muestras mediante
líneas ni sustituimos nulos por ceros. Centramos la leyenda de recursos y
usamos colores categóricos distintos por tema; la forma, posición y texto
identifican el estado de cada muestra independientemente de su color.
En el tema claro utilizamos superficies azul grisáceas suaves, colores
semánticos y categóricos más profundos y marcadores de siete píxeles.
La paleta oscura mantiene sus tonos originales. Aplicamos los mismos
colores semánticos a acceso, navegación, indicadores y tablas.
El recurso se sirve desde el paquete
científico instalado y requiere sesión. Limitamos los estilos inline
necesarios para Plotly a esta vista; los scripts y conexiones conservan
el origen local y no habilitamos evaluación de código.

## Explorador técnico

Habilitamos /debug para OPERATOR. El catálogo incluye seis rutas GET
existentes y sus consultas delimitadas en /api/v1/debug/probe/{key}.
El servidor comprueba sesión y rol en cada llamada, rechaza parámetros
arbitrarios, reutiliza los lectores y limita concurrencia y frecuencia.
La proyección contiene procedencia, ámbito, transporte, vigencia, estado
y fechas; omite cuerpos originales, detalles libres y secretos.
Las respuestas válidas se pueden copiar o exportar como JSON y CSV,
con neutralización de fórmulas. No se almacenan resultados en el navegador.
Los enlaces a las rutas originales conservan su autorización propia.
El esquema v3 y la gestión administrativa permanecen diferidos mientras
completamos las funciones operacionales.

## Ejecución de desarrollo

Desde `servicios/consola-s08`, con el intérprete del entorno
científico de referencia y sin elevar privilegios:

```bash
"$HOME/netlab360-bootstrap/entornos/netlab360-s06-s08/bin/python" -B -m api.main
```

El proceso escucha exclusivamente en 127.0.0.1:9140.
No se instala una unidad systemd en esta etapa. Se detiene
mediante Ctrl+C. El contrato HTTP de arranque ofrece:

| Ruta GET | Alcance |
|---|---|
| /healthz | Disponibilidad del proceso; infraestructura UNKNOWN |
| /api/v1/capabilities | Funciones disponibles y deshabilitadas |

El modo de arranque no admite escrituras, documentación OpenAPI pública,
consultas de fuentes ni acceso a datos privados.
La ejecución sin autenticación solo corresponde a estos
metadatos de arranque. No constituye una consola autenticada.

## Interfaz gráfica inicial (registro histórico)

En modo autenticado servimos la estructura HTML, CSS y JavaScript
en rutas explícitas del mismo origen. No publicamos el árbol de archivos,
no utilizamos CDN ni abrimos rutas privadas sin sesión.
La raíz redirige a /login o /home según la sesión. Servimos un documento
independiente para el acceso y otro para las quince rutas de consola,
protegidas en el servidor. La marca enlaza a /home; la cabecera reúne
identidad, vencimiento y cierre de sesión. El menú se puede contraer.
Usamos iconos SVG propios de 24 píxeles en ambos modos y barras de desplazamiento
adaptadas al tema. En escritorio separamos el scroll de navegación del
contenido. Recordamos por pestaña únicamente la posición numérica del
menú, su estado contraído y el desplazamiento por ruta autorizada;
no guardamos identidad, credenciales, cookies, CSRF ni respuestas.
Compartimos la apariencia claro, oscuro y automático entre acceso y
consola. Persistimos únicamente el valor permitido de tema en localStorage;
seguimos las preferencias del sistema en modo automático. Recuperamos el
icono de tres líneas y usamos transiciones breves, sin movimiento continuo,
respetando la preferencia de movimiento reducido. Conservamos la marca
tipográfica provisional; el logotipo definitivo queda para la etapa final.
Diferenciamos estados normal, degradado, falla, recuperación y desconocido
mediante colores semánticos por tema y etiquetas textuales. Verificamos
contraste mínimo de 4,5:1 para texto sobre fondos de la paleta y de 3:1
para distinguir el fondo activo del menú. La selección usa un fondo sólido
con icono y texto de contraste; al contraer el menú queda un recuadro de
48 píxeles. El contador de inactividad conserva el color de advertencia.
Las vistas todavía no habilitadas indican su indisponibilidad, sin
simular datos. Reservamos /administration para la gestión de identidad
propia y futura administración de cuentas (#242), y /debug para el
explorador técnico (#243), inicialmente restringido a OPERATOR en
el servidor. No habilitamos escrituras ni un rol ADMIN hasta validar
su política de autorización y persistencia. Las consultas de diagnóstico
técnico no autorizan intervenciones de red. La pantalla de inicio consulta healthz y capabilities.
El formulario utiliza login, resume, activity, continue y logout del mismo
origen, sin guardar credenciales ni tokens en almacenamiento web.
Recuperamos identidad y comprobante CSRF en memoria mediante la cookie
HttpOnly vigente. La recarga no requiere credenciales ni prolonga el plazo.
La UI indica el rol y la expiración, pero no autoriza acciones. Los estados
operacionales no consultados permanecen UNKNOWN. La presentación de datos de cada módulo
y Plotly se integrarán por separado. La política CSP permite solo scripts, estilos
y consultas del mismo origen, sin código inline.

Presentamos NETLAB360 como consola de operaciones: los identificadores
de gestión se conservan únicamente donde sean necesarios para la trazabilidad,
no en textos, etiquetas, tablas o mensajes visibles. Traducimos los
identificadores de procedencia a nombres funcionales de las fuentes.
En el diseño inicial utilizamos MM/DD/AAAA · HH:mm:ss; sustituimos esa presentación por dd/mm/aaaa · hh:mm:ss AM/PM en America/Panama mediante NetlabTime. Conservamos UTC en los contratos internos. La etiqueta Fecha y hora en el panel de identidad representa
el vencimiento de la sesión, indicado mediante una aclaración visible.

Durante el desarrollo, los recursos visuales se leen del disco en cada
solicitud. Aplicamos cambios HTML, CSS y JavaScript mediante avance rápido
de Git y recarga del navegador, sin reiniciar Uvicorn. Los cambios Python
requieren reiniciar únicamente la consola, no los servicios de red.
Validamos el código antes de actualizar la copia activa; al recargar
recuperamos la sesión vigente sin extender su plazo.

## Persistencia local

Desde el mismo directorio y sin root, con el directorio
`~/netlab360-bootstrap/s08` ya preparado:

```bash
"$HOME/netlab360-bootstrap/entornos/netlab360-s06-s08/bin/python" -B -m api.storage init
"$HOME/netlab360-bootstrap/entornos/netlab360-s06-s08/bin/python" -B -m api.storage check
```

La base se conserva en `~/netlab360-bootstrap/s08/estado/consola.sqlite3`,
fuera de Git. Exigimos directorio privado 0700, archivo 0600,
propietario actual y ausencia de enlaces en ambos recursos.
El directorio padre inmediato debe pertenecer al usuario y no
ser escribible por grupo u otros. Se presupone un árbol de runtime
administrado por el mismo usuario; no protege frente a ese usuario
ni frente a root. La migración inicial registra su versión y un evento
de inicialización. Los trabajos permanecen vacíos hasta disponer de
un coordinador autorizado. Una base desconocida o una migración
interrumpida se rechaza sin borrar ni sobrescribir datos.
El comando de comprobación utiliza SQLite en modo solo lectura.
El modo autenticado utiliza esta base para identidades y sesiones; no expone su contenido íntegro.

## Identidades locales

La migración explícita `python -m api.storage migrate` amplía
el esquema v1 a v2 sin reemplazar trabajos ni eventos anteriores.
Añade usuarios y sesiones, inicialmente vacíos. Las cuentas
locales admiten VIEWER y OPERATOR, ninguno autoriza mutaciones.
El alta local mediante `python -m api.security create-user nombre VIEWER`
lee la contraseña sin eco y exige al menos 15 caracteres.
Guardamos únicamente sal aleatoria y verificador scrypt
(N=131072, r=8, p=1), nunca la contraseña. La verificación
rechaza cuentas deshabilitadas y credenciales incorrectas.
## Autenticación HTTP local

El modo de arranque anterior conserva sus dos rutas públicas.
Para habilitar identidades sobre la base v2, iniciamos el servidor con
`NETLAB360_S08_AUTH=1` antes del comando de ejecución.
La aplicación no crea cuentas por HTTP.

| Ruta | Control |
|---|---|
| POST /api/v1/auth/login | Origen local exacto, JSON acotado y credenciales |
| GET /api/v1/auth/me | Cookie de sesión vigente |
| GET /api/v1/auth/operator-check | Sesión con rol OPERATOR |
| POST /api/v1/auth/resume | Cookie vigente, origen exacto y cabecera fija de recuperación |
| POST /api/v1/auth/activity | Origen, cookie y CSRF; antes de la advertencia |
| POST /api/v1/auth/continue | Confirmación explícita, origen, cookie y CSRF |
| POST /api/v1/auth/logout | Origen exacto, sesión y token CSRF |

Emitimos tokens opacos de 256 bits con verificadores almacenados,
una sesión por cuenta y límite absoluto de ocho horas.
El campo expires_at de SQLite v2 representa ahora el límite efectivo:
cinco minutos de inactividad más 60 segundos de advertencia, sin superar
el límite absoluto. Las consultas GET y la recuperación no renuevan plazos.
Solo registramos actividad deliberada del usuario (máximo una renovación
por 15 segundos en el cliente) o confirmación expresa durante el aviso.
El servidor rechaza las sesiones vencidas incluso sin navegador activo.
La cookie es HttpOnly y SameSite Strict; la bandera Secure queda
pendiente de HTTPS, pues el modo de desarrollo utiliza HTTP local
sobre túnel SSH. Derivamos CSRF mediante HMAC con separación de dominio
a partir del token opaco y conservamos únicamente su verificador.
La recuperación exige el origen exacto y una cabecera no simple;
no habilitamos CORS. Las sesiones anteriores con CSRF aleatorio dejan de
ser válidas y deben autenticarse una vez; no modificamos cuentas ni
migramos SQLite. La UI conserva CSRF exclusivamente en memoria. Las escrituras operacionales siguen
deshabilitadas. Limitamos el login a ocho intentos por minuto
por proceso y una derivación scrypt concurrente, sin cola.
Este límite local se reinicia con el proceso y no constituye
protección distribuida. No habilitamos acceso externo.

## Observaciones operacionales

En modo autenticado, GET /api/v1/sources devuelve observaciones
normalizadas del exporter S04 (existencia de routers) y NOC S05
(topología observada, LACP por sede, controlador SDN y HTTP HA).
El estado general permanece UNKNOWN. Conservamos fechas individuales;
los detalles no vigentes se omiten. Las lecturas utilizan destinos
loopback fijos, sin redirecciones ni proxies, con cuerpo máximo de
256 KiB y timeout de socket de tres segundos. Una adquisición concurrente por endpoint (hasta cuatro en el proceso);
los errores de una fuente no reemplazan los datos de otra. No se aceptan parámetros de consulta.
La topología y las vistas WAN/VLAN están integradas mediante proyecciones delimitadas. La presentación científica y asesora de detalle requiere validación posterior. No se expone el grafo bruto.

## Métricas Prometheus

GET /api/v1/metrics requiere sesión vigente y no admite parámetros.
Reutilizamos el [adaptador Prometheus S07](../../scripts/s07/adaptador_prometheus.py)
para la consulta fija de 120 segundos y la proyección de 23 observaciones
con fecha del scrape real. El transporte S08 conserva el límite de
512 KiB de esta fuente, sin proxy ni redirecciones. El endpoint tiene su propio límite de una adquisición concurrente.
El estado administrativo de WAN/VLAN no demuestra forwarding u OSPF.
No exponemos PromQL arbitrario; los históricos se consultan mediante grupos y ventanas autorizados.
La clave JSON schema conserva su nombre mediante un alias Pydantic.

## Diagnóstico exploratorio

GET /api/v1/diagnostics requiere sesión vigente y no admite parámetros.
Reutilizamos el adaptador de inferencia S07 sobre el gateway NOC S05,
sin iniciar el servicio S06 ni ejecutar mediciones. Conservamos dos
rutas HQ_A_S1 y HQ_A_S2, vigencia de 30 segundos, procedencia de
inferencia y ground truth UNKNOWN. Una indicación de degradación
o discrepancia de modelos no equivale a un incidente confirmado.
Si no existe una muestra utilizable se omiten los detalles y se
devuelve UNKNOWN; el resto de fuentes permanece independiente.
No se autoriza el despliegue productivo ni cambios de red.
La consulta asesora S07 permanece independiente de la inferencia.

## Consulta asesora S07

GET /api/v1/advisory requiere sesión vigente y no admite parámetros.
Consultamos exclusivamente incidents, hypotheses y runbooks mediante
el socket Unix protegido existente, verificando propietario root y
credenciales del servidor con SO_PEERCRED. No iniciamos el servicio
ni enviamos escrituras. Un socket ausente se representa como NOT_STARTED.
Proyectamos cantidades de candidatos, hipótesis, recomendaciones,
brechas y runbooks declarativos, no contenido bruto ni comandos.
El snapshot es histórico y nunca autoriza acciones ni acredita salud.
Si supera 60 segundos, omitimos los detalles y conservamos su fecha.
La presentación detallada y el acceso operacional con identidad
dedicada quedan pendientes. No ampliamos permisos del socket.

## Frontera de ejecución

La identidad de desarrollo no constituye la identidad del servicio.
La consola oficial utiliza un UID sin privilegios, sin sudo,
sin grupo Docker y sin acceso al socket mutador S07. No concedemos
el UID del operador histórico a un servicio web para facilitar una
consulta. Cuando la identidad dedicada no pueda consultar S07,
la aplicación conservará UNAVAILABLE/MISSING/UNKNOWN; las consultas y la actuación administrativa permanecen separadas. Validamos el circuito de solicitudes supervisadas sin otorgar autoridad directa al portal.
Los indicadores de capacidades señalan rutas habilitadas, no fuentes
vigentes ni autorización administrativa.

## Validación

Ejecutamos las pruebas HTTP con el contrato de regresión de la consola, separado del entorno científico congelado. El job dedicado de CI utiliza [requirements-pruebas-s08.txt](../../requirements-pruebas-s08.txt), que incorpora [requirements-api-s08.txt](../../requirements-api-s08.txt), y verifica por separado [requirements-identidad.txt](../../requirements-identidad.txt). No instala ni modifica los modelos históricos. HTTPX2 se utiliza en las pruebas de TestClient; HTTPX se conserva para los consumidores compatibles.
La prueba de reconstrucción del entorno completo permanece
pendiente.

## Documentación relacionada

- [Diseño de la consola](../../docs/diseno/s08-consola-interactiva-y-acciones.md).
- [Contrato histórico de eventos S07](../../docs/diseno/s07-contrato-eventos-e-incidentes.md).

## Topología integrada

En /topology consultamos el grafo existente por una ruta autenticada de
solo lectura. Validamos los 18 nodos y 21 enlaces registrados, mantenemos
separadas la existencia, el estado administrativo, la selección FIB y la
observación HTTP. La generación del grafo no sustituye las fechas de
telemetría y HTTP. El inspector permite seleccionar equipos y enlaces
sin alterar la infraestructura. La vista descarta datos al perder sesión
o vigencia; la API no acepta destinos arbitrarios. Conservamos la
interfaz previa hasta completar y validar la equivalencia funcional.

Mantenemos un único diagrama completo en /topology, sin selector de
vista resumida o detallada. Conservamos los 18 nodos y 21 enlaces del contrato NOC,
incluidas las relaciones HTTP. Separamos físicamente el dibujo de las
conexiones de acceso y las relaciones lógicas de servicio. Actualizamos
atributos de los elementos SVG existentes, no su geometría, y mantenemos
la selección durante las consultas. La limitación compartida de frecuencia
provoca reintentos, no el borrado del inventario. Los estados caducados o
no disponibles pasan a desconocidos sin perder el inventario estático;
al perder sesión eliminamos todos los datos. La topología admite pantalla completa nativa.

## Navegación y supervisión por dominio

Aplicamos encuadre por sede, acercamiento, alejamiento, desplazamiento y
restablecimiento sobre el diagrama SVG sin modificar el inventario. El
encuadre se conserva durante las consultas. Retiramos el enlace auxiliar
de salto y los recuadros adicionales de foco, conservando la selección
funcional y una indicación discreta para el teclado.

Las vistas WAN, LAN, HTTP/HA, LACP y SDN reutilizan las observaciones
validadas de la consola, con procedencia y vigencia por recurso. No
atribuimos adyacencias OSPF, cumplimiento ACL, tráfico ni disponibilidad
extremo a extremo a muestras administrativas o de control. Esas
comprobaciones requieren las adquisiciones y pruebas correspondientes.

## Actualización común de la consola

Centralizamos la consulta manual y automática en el menú de sincronización de la cabecera, sin barra superpuesta al contenido. Conservamos el traslado de los controles al espacio de pantalla completa de topología. La preferencia contiene solo un interruptor y uno de
los intervalos 5, 10, 15, 30, 60 o 300 segundos; el valor inicial es cinco
segundos. Consultamos únicamente la vista activa, sin solicitudes
superpuestas ni renovación automática de la sesión. Las muestras
caducan aunque se pause la adquisición. Observabilidad carga las sondas, notificaciones operacionales e históricos
al entrar. El temporizador de sondas tiene preferencia independiente,
intervalo inicial de diez segundos y no actualiza notificaciones ni históricos.
Las selecciones de ámbito, grupo e intervalo disparan sus lecturas delimitadas;
Diagnóstico técnico conserva la consulta explícita. Las páginas aún no implementadas no ejecutan
consultas. Conservamos las protecciones y límites del servidor.

## Presentación compacta y vistas por sede

Aplicamos una escala tipográfica común y alineamos el menú contraído
mediante reservas de desplazamiento simétricas. Los controles de actualización periódica se ubican en el menú de sincronización del encabezado; en diagnóstico técnico la consulta manual se conserva junto a sus selectores, sin temporizador periódico. El historial de
trabajos se carga automáticamente, se sincroniza tras iniciar y cancelar,
y se consulta por sondeo sin repetir ejecuciones. Los resultados anteriores
se expanden junto a su fila y disponen de exportación propia.

La vista de inicio conserva los indicadores globales y permite filtrar
inventario y observaciones por sede. Las vistas WAN, VLAN y LACP admiten
el mismo filtro sin cambiar la adquisición. Integramos la lectura
exploratoria de inferencia HQ con sus métodos, RTT, pérdida, vigencia y
abstención, sin iniciar el servicio de modelos ni confirmar incidentes.

Migramos las alertas activas y una copia explícita de las transiciones
históricas al módulo de Observabilidad. El retiro de las interfaces
independientes exige comprobar equivalencia y recuperación; conservamos
los servicios de adquisición y los registros históricos.

## Alertas e historial migrado

La consulta autenticada GET `/api/v1/alerts` separa alertas vigentes de
Prometheus y las últimas 200 transiciones registradas en el NOC anterior.
La copia identifica fecha y cantidad total en el origen; no equivale a
un registro continuo ni reconstruye eventos no observados. La generamos
como usuario propietario, sin modificar la base original, mediante
`python -B -m api.alerts_reader export --directory RUTA_PRIVADA` desde
el directorio del servicio. La ruta privada se fija al iniciar la API;
no aceptamos rutas de archivos ni destinos desde el navegador. El
historial se filtra por sede y se exporta como CSV. La consulta vacía
confirmada y la fuente no disponible se presentan por separado.

## Documentación interactiva de la API

Integramos Swagger UI en Diagnóstico técnico mediante una pestaña de la
consola y conservamos la entrada `/docs`, que redirige a esa vista. El
marco interno comparte el origen, la sesión y la paleta efectiva de la
aplicación. La especificación `/openapi.json` y los recursos siguen
reservados a sesiones de operador. No solicitamos claves adicionales ni
exponemos la cookie HttpOnly. Conservamos los resultados del explorador
al cambiar de pestaña y retiramos el marco al salir o perder la sesión. La consola documenta las rutas reales;
la ejecución interactiva se restringe a GET y las rutas mantienen sus
controles de sesión, alcance y frecuencia. Las operaciones de sesión se
documentan sin habilitar su ejecución en Swagger. No habilitamos CORS,
servidores externos, validadores remotos ni acciones de red. Conservamos
el explorador técnico y sus exportaciones.

Instalamos los archivos locales de Swagger UI 5.34.1 en el directorio
privado de la instancia con `python -B -m api.swagger_assets install
--directory RUTA_PRIVADA` desde el servicio. La descarga usa el registro
npm oficial y verifica la integridad SHA-512 publicada; no ejecutamos
scripts de npm. Los archivos no forman parte de la base SQLite ni del
repositorio. Si faltan, la documentación interactiva devuelve 503 y el
explorador original sigue disponible. La recuperación y el instalador
integral deben incorporar esta dependencia antes del despliegue final.

La presentación de Swagger utiliza selectores acotados al marco de documentación. Verificamos el contraste de textos, fondos y etiquetas HTTP en ambas paletas; los controles estructurales conservan un estilo neutro distinto de las acciones principales.

### Consultas interactivas verificadas

En el navegador, iniciamos sesión con una cuenta de operador y abrimos `/debug?tab=docs`. Expandimos la operación GET, pulsamos **Try it out** y **Execute**. No introducimos una cookie manualmente.

| Consulta | Resultado comprobado |
|---|---|
| `GET /healthz` | HTTP 200, proceso saludable |
| `GET /api/v1/sources` | HTTP 200, siete observaciones |
| `GET /api/v1/history/vlan/15m` | HTTP 200, nueve series históricas |

Verificamos en el navegador la copia de cURL y JSON, las exportaciones y los controles temáticos. En ese corte aprobamos 204 pruebas específicas. La equivalencia integral continúa pendiente; el despliegue y la observabilidad se ampliaron posteriormente. La interfaz no autoriza directamente mutaciones de red.

### Inventario gráfico complementario

En el mismo SVG añadimos tres clientes LACP de VLAN 120/220/320, sus tres relaciones agregadas de dos miembros, el bridge OVS, Faucet y tres hosts del dominio SDN independiente. Proyectamos 26 nodos y 28 relaciones a partir del grafo original y `/api/v1/sources`, con vigencia independiente. La doble línea LACP representa los dos miembros de inventario, no su estado individual; mostramos los recuentos por extremo. Las conexiones SDN de acceso conservan estado desconocido: la conexión de Faucet y el recuento OpenFlow no acreditan forwarding ni disponibilidad de hosts. No modificamos los contratos HTTP ni las fuentes privilegiadas. Las tablas permiten propagar el desplazamiento vertical al documento al carecer de recorrido interno o llegar a sus extremos.

Uniformamos la separación entre encabezados y equipos, apartamos las etiquetas 802.3ad de los trazos y distinguimos las relaciones HTTP y OpenFlow mediante patrones propios. La leyenda enumera los estados y patrones con los mismos colores de la interfaz. El inspector conserva su posición durante el desplazamiento en pantallas anchas; no se altera la selección, el inventario ni la adquisición.

En pantalla completa ajustamos el SVG al ancho disponible sin limitar su altura ni deformar la geometría; el documento conserva el desplazamiento vertical. El inspector distingue etiquetas en negrita de valores de mayor contraste y conserva los colores del tema, sin alterar el contrato ni la selección.

### Fuente interna de inferencia exploratoria

El lector autenticado de diagnóstico reutiliza el contrato de proyección S07 y consulta un snapshot fijo en `/run/netlab360-s08-inference/diagnostics.json`. El directorio debe pertenecer a root con modo 0750 y el archivo regular a root y al mismo grupo con modo 0640; se rechazan enlaces, permisos incompatibles, JSON inválido, rutas ajenas y datos caducados. El productor `scripts/s08/preparar_inferencia.py --collect` ejecuta una sola adquisición delimitada de S06 (tres ICMP por ruta), conserva la telemetría original y entrega un lote JSON sin publicar, con ambas rutas en un corte común. La publicación debe ser atómica y quedar a cargo de un componente protegido, independiente de la identidad web. No se concede sudo al portal ni se reabre el puerto 9145. El supervisor `scripts/s08/publicar_inferencia.py` mantiene el lock del broker durante cada adquisición, omite los ciclos ocupados y publica un lote validado de forma atómica. La identidad dedicada de adquisición utiliza una política sudo sin comodines, limitada a siete comandos de lectura o ICMP. La identidad web no obtiene permisos adicionales. El temporizador de systemd programa un ciclo 12 segundos después de finalizar el anterior, con precisión de un segundo, sin recuperación de ejecuciones omitidas. El lector conserva TTL de 30 segundos: los retrasos o fallos no se convierten en salud confirmada. Se instala una copia de código y modelos root-owned; no se altera la telemetría histórica. El preflight instalado conserva las guardas operacionales y omite únicamente el chequeo Git de la copia sin worktree. El arranque en frío y la habilitación permanente quedan sujetos a la aceptación de recuperación. Los consumidores históricos S05/S07 se conservan hasta verificar su equivalencia.

Conservamos `ProtectSystem=strict` y limitamos las rutas escribibles al directorio de publicación y al archivo de bloqueo existente `/run/netlab360-s06-hq/lock`. La consulta `status` del controlador S06 abre ese archivo con `O_RDWR` para adquirir su bloqueo exclusivo; no autorizamos escritura en el directorio del controlador ni en `state.json`. La excepción no cambia la política sudo ni los permisos Unix y requiere que el lock protegido exista antes del arranque. El contraste operacional de esta restricción se verifica por separado del arranque autónomo.

### Terminología y lectura contextual

Presentamos cada ruta de diagnóstico inteligente en una tarjeta independiente y adaptable, con latencia, pérdida, evaluación por método, consenso, vigencia y corte. Usamos nombres visibles en español y conservamos las claves originales de los contratos y la abstención ante desacuerdos. Los datos vencidos o ausentes no conservan mediciones ni resultados antiguos. Las restantes vistas de supervisión mantienen sus tablas; no incorporamos glosarios al pie de las páginas. Las respuestas técnicas y sus exportaciones conservan sus códigos originales.

### Presentación de Inicio y documentación interactiva

En Inicio presentamos únicamente las tecnologías directamente utilizadas por el proyecto, con las columnas Componente, Versión y Última actualización local acreditada. El inventario administrativo completo conserva las versiones, procedencia y fechas originales; no inventamos datos ausentes. Los estados de procesos se consultan en un apartado independiente. Excluimos el propio producto del catálogo de dependencias y mostramos su versión en los pies de acceso, consola y seguridad. Compactamos Swagger mediante estilos exclusivos del marco, alineamos el selector de servidor con el título cuando ambos comparten contenedor y traducimos rótulos conocidos de presentación. Conservamos rutas, métodos HTTP, parámetros, valores, esquemas, ejemplos JSON y restricciones de ejecución originales. No modificamos los recursos del proveedor ni el contrato de la API.

## Solicitudes, diagnóstico y copiloto integrados

Desplegamos la consola oficial en `127.0.0.1:9140` con pruebas activas, observabilidad, ML/RCA, Copilot RAG y solicitudes supervisadas. La consola conserva su identidad no privilegiada; el proveedor RAG y el broker Unix tienen identidades y límites propios. Validamos la solicitud HTTP, la autorización local, la ejecución de retardo protegida, su restauración, el rechazo de reutilización y la auditoría vinculada. Conservamos la base NOOP histórica y los resultados de los seis ejecutores y los dos pilotos bajo carga.

Consultamos los diseños de [RAG](../../docs/diseno/s08-copiloto-rag.md), [observabilidad](../../docs/diseno/s08-observabilidad-integrada.md), [RCA](../../docs/diseno/s08-diagnostico-rca-integrado.md) y [RFC](../../docs/diseno/s08-rfc-supervisadas.md). Desplegamos también la administración de identidades y MFA. Mantenemos pendientes la comprobación operacional por rol, la custodia externa, el retiro selectivo de interfaces tras equivalencia integral, la instalación independiente y la aceptación integral. Las dependencias actualizadas y la recuperación autónoma posterior al reinicio del invitado se comprobaron en la instalación existente.

## Uso actual del encabezado y acceso seguro

El menú de sincronización se presenta solo en las vistas con actualización periódica. Al activarla ocultamos Actualizar; al desactivarla mostramos esa acción y deshabilitamos el intervalo. Observabilidad conserva su preferencia independiente y un mínimo de diez segundos para las sondas; notificaciones e históricos se consultan por entrada o selección. Las acciones de trabajos, RFC, Copiloto RAG, seguridad y diagnóstico técnico conservan sus controles propios.

En el menú de perfil consultamos exclusivamente la identidad propia, su fotografía PNG autorizada o inicial alternativa, nombre, correo opcional, rol, modalidad de operación y vencimiento en hora de Panamá. La modalidad se deriva del rol y del estado comunicado por el servidor, no habilita permisos. La apariencia compartida se selecciona con un menú compacto de tres opciones.

En acceso y seguridad mantenemos dos controles de regreso a Inicio: uno lateral y otro de icono en el encabezado. Los ofrecemos únicamente en sesión completa, a una identidad distinta de ADMIN y con autorización de /home. ADMIN con sesión completa y MFA confirmado dispone de Cambiar usuario: revocamos la sesión anterior antes de mostrar las credenciales y, cuando corresponda, la verificación multifactor de la nueva cuenta. Cancelar no restaura la sesión revocada.

Aceptamos el refinamiento visual en ambos temas y el despliegue de 17 recursos, con doce recursos HTTP cotejados y guardas anónimas conservadas. La prueba con fotografía real, la aceptación operacional de todos los roles y el retiro de interfaces independientes no se acreditan mediante estas capturas.
