# Solicitudes de intervención supervisada

Separamos las consultas de diagnóstico y la inteligencia artificial de cualquier capacidad de intervención. Reutilizamos los alcances verificados previamente en el [broker operacional](s07-intent-assurance-y-rfc.md), los [ensayos operacionales](s07-ensayos-operacionales.md) y el [controlador de retardo](s06-experimentos-hq-reales-y-watchdog.md).

## Catálogo y vista previa

Definimos seis acciones candidatas en cinco familias: interrupción WAN principal, costo OSPF experimental, indisponibilidad HTTP del backend HQ, pérdida de un miembro LACP S1, interrupción de puerto SDN aislado y retardo del cliente HQ. Conservamos los destinos y estímulos delimitados. No admitimos comandos, direcciones, argumentos, aprobaciones ni evidencia de autorización enviados por el cliente. El catálogo indica explícitamente que la ejecución está deshabilitada.

Registramos `GET /api/v1/rfcs/catalog` para ambos perfiles autenticados y `POST /api/v1/rfcs/preview` exclusivamente para OPERATOR con sesión, origen y CSRF válidos. La vista previa es una selección informativa, no crea una solicitud persistente ni concede autoridad. Las rutas de aprobación, consumo y ejecución aún no están registradas. Swagger conserva las escrituras no ejecutables.

## Frontera de intervención

Exigimos aprobación administrativa separada, observación privilegiada actual, exclusión de operaciones concurrentes, consumo único, plazo de vigencia, restauración independiente armada antes de modificar el recurso y auditoría. Conservamos el mecanismo de recuperación cuando el resultado es incierto. Nunca autorizamos acciones sobre la interfaz de administración. La identidad web no equivale a un UID administrativo del sistema ni demuestra separación de personas. El modelo generativo no participa en esta frontera.

La integración del transporte Unix, la persistencia protegida, la aprobación separada y la adaptación de cada ejecutor requieren pruebas adicionales. Las pruebas previas de la topología no acreditan automáticamente esta nueva integración. La correlación de transferencias con estímulos y recuperación se evaluará de manera independiente.

## Ensayo persistente y separación de privilegios

Preparamos un almacén SQLite privado para solicitudes NOOP. El identificador de solicitud se vincula a la selección fija, al UID solicitante, al identificador de arranque y al plazo monotónico de 120 segundos. Repetir el mismo identificador y acción devuelve el estado conservado; una acción distinta se rechaza. El consumo administrativo exige UID 0 y digest coincidente con la definición vigente, y se confirma atómicamente junto con su auditoría. El solicitante no puede consumir ni el administrador emitir una solicitud como operador. El vencimiento, cancelación y consumo son estados terminales; el cambio de arranque invalida las solicitudes pendientes. Limitamos el almacén a 1024 solicitudes sin purga automática. Registramos transiciones, no todos los rechazos de protocolo.

El [almacén](../../servicios/consola-s08/api/rfc_store.py) y el [transporte](../../servicios/consola-s08/api/rfc_noop_transport.py) no incluyen backend de ejecución. SO_PEERCRED obtiene el UID de una conexión Unix; no admitimos UID declarado por el cliente. Las pruebas usan una base temporal, identidades de prueba y sockets locales conectados; la aprobación NOOP no concede autoridad de cambio ni acredita aprobación por dos personas. El directorio del almacén y sus ancestros deben ser administrativamente confiables; en el despliegue posterior se verificarán propietario y permisos root, identidades reales, socket, arranque y exclusión operacional. No instalamos un servicio ni conectamos estas operaciones a FastAPI en este incremento. La asociación de sesiones web con solicitudes, auditoría de rechazos, preflight, watchdog, recuperación y ejecutores reales se integrarán y comprobarán separadamente.

Pruebas: [persistencia y transporte NOOP](../../tests/test_s08_rfc_noop.py).

## Broker temporal con identidades del sistema

Preparamos un [broker NOOP](../../servicios/consola-s08/api/rfc_noop_broker.py) que solo admite una raíz temporal administrada por root bajo `/run`, sin enlaces ni ancestros escribibles por terceros. El socket nuevo conserva el grupo de la API, modo privado de escritura y lectura para root y ese grupo, y las credenciales del kernel determinan cada transición. Rechazamos rutas y sockets preexistentes. En el piloto se ejecuta bajo una unidad transitoria con espacio de red privado, sin capacidades Linux ni shell de intervención. Se usa un almacén independiente que no se comparte con el portal. Las aprobaciones consumen solicitudes NOOP y no autorizan cambios. No se habilita una unidad permanente ni una ruta de ejecución web. La prueba del ciclo de vida bajo identidades reales y la conservación se realiza en el laboratorio; las [pruebas offline](../../tests/test_s08_rfc_noop_broker.py) verifican las guardas de rutas y sockets.

## Servicio persistente de solicitudes sin intervención

Instalamos el [servicio NOOP](../../servicios/consola-s08/api/rfc_noop_service.py) mediante una [unidad protegida](../../servicios/consola-s08/systemd/netlab360-s08-rfc.service) independiente del proveedor generativo y del portal. El código reside en un árbol administrado por root, el socket se crea en un directorio de ejecución administrado por systemd y el almacén SQLite persiste fuera de ese directorio. El socket permite únicamente acceso de root y del grupo de la API, y comprobamos cada UID con las credenciales del kernel. El proceso conserva UID administrativo para el protocolo, pero carece de capacidades Linux y de acceso a familias de sockets de red; no admite comandos ni contiene adaptadores de intervención. La base permanece privada y no compartida con FastAPI. Tras la aceptación, habilitamos el arranque autónomo de esta unidad. Comprobamos el consumo, la cancelación, la separación de identidades, el rechazo de acciones y la persistencia después de reiniciar solo el broker. Los rechazos no constituyen todavía una auditoría integral del protocolo. El consumo NOOP no concede autoridad de red ni acredita aprobación por personas independientes. Las rutas web de solicitud persistente, los ejecutores y la autorización de intervenciones permanecen pendientes.

Pruebas: [guardas del servicio persistente](../../tests/test_s08_rfc_noop_service.py).

## Adaptadores de lectura y contrato de retorno

Incorporamos un [adaptador común](../../scripts/s08/rfc_adaptadores.py) para comprobar la disponibilidad de los seis alcances fijos mediante los prechecks de WAN, OSPF, HTTP HA, LACP, SDN y netem. Reutilizamos las comprobaciones anteriores sin aceptar destinos, comandos, parámetros ni observaciones del cliente. Las tres comprobaciones privilegiadas se ejecutan mediante los controladores históricos cotejados. Las otras tres reutilizan los prechecks de los supervisores, bajo la cuenta operadora del laboratorio. Contrastamos la línea base antes y después del conjunto. Estas observaciones puntuales no son prueba de identidad futura ni autorización de cambio.

El contrato de traza sintética exige línea base, watchdog activo antes de aplicar, observación del estímulo, restauración, verificación y cancelación posterior del watchdog, con identidad constante y plazo vigente antes de intervenir. Es una validación estructural del camino nominal, no un journal operacional ni un mecanismo de recuperación. Los retornos por expiración y los estados inciertos requerirán pruebas separadas. Los watchdogs históricos de LACP y SDN deben reforzar la identidad de destino en la restauración, no solo su nombre; las unidades HTTP y los controladores necesitan una frontera administrativa independiente y comprobación de su estado al intervenir. El broker instalado permanece NOOP. No exponemos operaciones de escritura ni añadimos permisos sudo.

Pruebas: [adaptadores y contrato sintético](../../tests/test_s08_rfc_adaptadores.py).
