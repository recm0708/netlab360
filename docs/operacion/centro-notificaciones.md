# Centro de notificaciones operacionales

## Fuentes y alcance

Reutilizamos la consulta fija de Prometheus para alertas actuales de colector, WAN/VLAN y sondas, y el lector protegido de notificaciones de Alertmanager para el historial de recepciones. No instalamos otro receptor ni concedemos acceso al socket o SQLite del receptor a los usuarios del portal. Las alertas vigentes se separan de las transiciones recibidas. Un webhook histórico no certifica que la alerta siga activa ni que una intervención haya sido resuelta. Una fuente ausente o inválida conserva contadores desconocidos; un resultado vacío confirmado es distinto. El catálogo excluye notificaciones sintéticas y limita los destinos a vistas internas autorizadas por el servidor. No se publican etiquetas arbitrarias, credenciales ni comandos.

La proyección inicial usa `GET /api/v1/notification-center`, sesión vigente y permiso `alerts:read`, con revalidación posterior a la adquisición y limitación de frecuencia. Los recuentos se circunscriben a las reglas de alerta catalogadas y no equivalen a salud global ni a incidentes confirmados. No existe todavía un contador de no leídas ni reconocimiento persistente; se devuelve `null` o disponibilidad falsa según corresponda. No se autorizan cambios de red.

## Matriz de permisos prevista

| Perfil | Alertas operacionales | Lectura personal | Reconocimiento y solicitud de atención |
|---|---|---|---|
| MASTER | Sí, con MFA vigente | Propia | Según permisos operacionales y reautenticación aplicable |
| ADMIN | No; seguridad e identidades por su permiso propio | Solo ámbito autorizado | No intervención de red |
| OPERATOR | Sí | Propia | Solicitudes RFC según política existente |
| SUPPORT | Sí | Propia | Diagnóstico y escalamiento, sin ejecución correctiva |
| AUDITOR | Sí | Propia | Lectura y trazabilidad, sin ejecución correctiva |
| VIEWER | Sí | Propia | Sin intervención de red |

La persistencia personal, el centro visual de cabecera, las fuentes RCA/Intent, servicios, RFC y auditoría de seguridad y sus controles de aislamiento se incorporan después de validar el contrato de lectura. La identidad persistente no debe reutilizar datos de cuentas archivadas; se comprobarán ciclo de cuenta, revocación, retención, concurrencia y migración reversible. Marcar leído no cierra una alerta ni un incidente. No se duplicarán ejecutores ni se automatizará remediación. La aceptación incluye casos reales y negativos, ambos temas y teclado; las pruebas de este candidato son sintéticas y no acreditan despliegue.
