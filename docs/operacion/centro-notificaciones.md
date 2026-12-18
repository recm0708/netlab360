# Centro de notificaciones operacionales

## Contrato vigente del candidato

Reutilizamos Prometheus para alertas actuales del catálogo y Alertmanager para las recepciones históricas. Separamos la alerta vigente de una transición recibida: un aviso leído no certifica una recuperación. No añadimos receptores ni concedemos acceso a sockets o bases privadas. Las consultas exigen sesión y permiso del recurso, revalidación posterior y límites de frecuencia. No conceden autorización para cambios de red.

La campana presenta las fuentes autorizadas, filtro Todas y filtros específicos. El contador rojo distingue total exacto, mínimo visible con signo + y cobertura desconocida. Una fuente parcial o inválida no se interpreta como cero. La adquisición de seguridad recorre hasta veinte páginas de cien registros de auditoría sanitizada; la presentación se acota a cien avisos, con prioridad a los no leídos. Los contextos de salud, RCA, Intent y RFC no fabrican transiciones ni incrementan el contador de eventos.

## Lectura compartida y registro

La base auxiliar privada `notificaciones-personales.sqlite3` conserva las marcas previas. Una lectura confirmada de un evento retira el aviso de las campanas de los usuarios autorizados; el reconocimiento sigue asociado a la identidad que lo realiza. El esquema auxiliar v2 incorpora un registro de primera lectura, escrito de forma transaccional con la marca cuando existen metadatos del actor y del evento. No reconstruimos actores ni horas de lecturas históricas. La migración se realiza en la primera escritura autorizada, no por consulta. La retención es de noventa días; no es un archivo permanente. La generación de cuenta distingue el titular del registro. Las consultas no crean bases auxiliares.

| Perfil | Alertas de red | Avisos de seguridad | Registro de lecturas |
|---|---|---|---|
| MASTER | Sí | Sí | Global autorizado |
| ADMIN | No | Sí | Global de seguridad |
| OPERATOR | Sí | No | Propio operacional |
| SUPPORT | Sí | No | Propio operacional |
| AUDITOR | Sí | Sí | Propio autorizado |
| VIEWER | Sí | No | Propio operacional |

`GET /api/v1/notification-read-log` proyecta el registro paginado bajo los permisos de identidad y fuente, sin exponer datos privados de las bases. Las escrituras requieren origen, CSRF y evento autorizado. No publicamos registros reales en Git.

## Atención operacional independiente

En Observabilidad conservamos la gestión de alertas vigentes aunque su aviso haya sido leído. MASTER, OPERATOR y SUPPORT pueden solicitar, tomar y liberar atención según la política vigente. La toma es voluntaria, temporal (treinta minutos), y no asigna a terceros ni aprueba RFC. Los cambios de atención se custodian en `notificaciones-atencion.sqlite3`, con retención de noventa días. No se interpreta el vencimiento de la toma ni la desaparición de una fuente parcial como resolución.

## Custodia y aceptación

El respaldo auxiliar admite los esquemas v1 y v2 de preferencias y la base de atención. Se requieren copias consistentes, permisos privados e integridad SQLite; la coherencia entre bases durante mantenimiento exige quiescencia independiente. Las pruebas dirigidas del candidato acreditan lectura compartida, permisos, paginación, compatibilidad de respaldo y accesibilidad estructural. Permanecen pendientes publicación, despliegue, comprobación con sesiones reales, persistencia durante mantenimiento y aceptación visual. El registro histórico de diseño permanece en el historial Git; no confundimos el contrato inicial personal con el vigente compartido.

## Lecturas consecutivas y registro automático

Separamos la limitación de frecuencia de GET de la serialización de las escrituras. Una lectura individual espera una adquisición previa y revalida sesión, origen, CSRF y permisos antes de confirmar su evento; la repetición no modifica la atribución de primera lectura. Los clientes esperan la consulta en curso sin perder la acción explícita ni trasladarla a otra sesión.

Las rutas POST `/api/v1/notification-center/read-all` y `/api/v1/notification-security/read-all` requieren confirmación explícita y el mismo permiso de escritura del centro correspondiente. El servidor selecciona los avisos no leídos de las fuentes autorizadas antes de truncar su presentación; no acepta listas de eventos ni ámbitos arbitrarios del cliente. Cuando la cobertura es parcial, confirmamos únicamente los avisos conocidos. La persistencia valida el lote y confirma primeras lecturas y registro en una sola transacción del esquema v2 existente; no modifica reconocimiento, atención ni resolución. La respuesta distingue cantidad seleccionada, lecturas nuevas y cobertura.

El registro reciente se carga al entrar, se actualiza después de lecturas confirmadas en el centro de seguridad y se consulta periódicamente mientras su panel está visible. Conservamos el cursor de páginas históricas y la posición del contenedor; no exponemos registros fuera del alcance autorizado. La gestión de alertas vigentes permanece independiente de la lectura y no presenta un cero confirmado con fuente ausente, parcial o caducada. El cliente considera caducado un corte actual de más de 45 segundos frente a la cadencia de consulta de 30 segundos. Las comprobaciones sintéticas no acreditan todavía la aceptación de seis perfiles en el navegador instalado.

## Avisos no modales y sonido opcional

Proyectamos la severidad presente en las reglas y recepciones autorizadas; un valor ausente o desconocido no se eleva artificialmente. Mostramos avisos recientes de severidad warning o critical mediante un componente común a las dos cabeceras. Deducimos la transición de activación por regla, recurso e inicio, sin duplicar las recepciones correspondientes. Para una resolución recibida exigimos un corte vigente completo sin alerta del mismo recurso y no la presentamos como retorno funcional confirmado. No mutamos lecturas, atención ni datos operacionales.

El sonido es opcional y se activa mediante interacción explícita con el navegador. Coordinamos pestañas mediante Web Locks temporales y un registro acotado exclusivamente en memoria. Conservamos en almacenamiento persistente solo la preferencia enumerada de sonido (on/off), nunca huellas de sesión, eventos, tokens, nombres, títulos ni recursos. Las plazas de frecuencia se mantienen durante treinta segundos y los locks de transición hasta cinco minutos mientras su pestaña siga abierta; cerrar o recargar las pestañas puede permitir repetir un aviso reciente. La campana y el historial son las fuentes persistentes autorizadas. Cuando la coordinación no está disponible limitamos la presentación a cada pestaña y el sonido a la pestaña visible y enfocada, si su audio ya está activado. No garantizamos exclusión entre pestañas en ese contexto. La limitación de frecuencia no elimina eventos de la campana ni del historial. No garantizamos avisos en segundo plano, con consola indisponible o ante fuentes truncadas. La aceptación real y la recuperación funcional siguen pendientes.

Usamos las señales originales C (advertencia importante), D (crítica) y A (resolución recibida) sintetizadas localmente con Web Audio. El selector de prueba permite comprobar cada señal, sin registrar una alerta real. No superponemos sonidos y limitamos la cola; una resolución recibida no demuestra por sí sola retorno funcional.

## Detección independiente de routers

La regla `NETLAB360S04RouterStopped` reutiliza la métrica de contenedores de los tres routers del colector S04. Solo se activa con fuente válida, scrape satisfactorio y estado observado igual a cero; un estado desconocido no se interpreta como detención. Clasificamos el evento como crítico y conservamos el identificador del router y la sede, con destino a Topología. La resolución de la regla no acredita por sí sola restauración de las rutas o servicios. Verificamos el contrato con series y webhooks sintéticos; la aceptación de la detención real y retorno controlado queda pendiente. Esta regla no amplía las facultades de intervención ni implica parada del host o de VMware.

## Observación directa de backends y preferencias

Separamos dos comprobaciones HTTP de los backends HQ y S1 desde S2, usando destinos fijos, módulos con código e identidad de servicio y el relé existente. El job `netlab360-s08-backends` no modifica las cinco sondas ni los denominadores SLO históricos. Distinguimos respuesta medida no válida de pérdida de adquisición. Una alerta de backend no demuestra por sí sola detención del proceso ni pérdida de toda la sede; su resolución requiere corroboración funcional. La incorporación operacional exige recarga comprobada, copias privilegiadas coherentes y comprobación real de ambas sondas; no se acredita con las pruebas sintéticas. Separamos las preferencias de avisos en un diálogo nativo accesible mediante un botón de configuración y conservamos las señales C, D y A aprobadas por el usuario, activación por gesto, silencio y ámbito de sesión.
