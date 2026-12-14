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
