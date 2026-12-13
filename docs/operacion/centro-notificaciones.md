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

## Preferencias personales y cabecera

El centro operacional usa una base SQLite auxiliar privada `notificaciones-personales.sqlite3`, con esquema propio v1, sin migrar la base principal. La identidad de persistencia deriva del identificador de cuenta y su fecha de creación. Una cuenta nueva no reutiliza las marcas de la generación anterior. Cada marca corresponde a un evento del catálogo consultado; las alertas actuales y recepciones históricas se distinguen. Las marcas vencen tras 90 días; las escrituras purgan las vencidas y limitan la capacidad a 5000 por identidad y 100000 en total. La base debe incluirse en la salvaguarda de datos privados antes del mantenimiento; su retirada reversible no modifica las tablas principales. No se exportan identidades ni marcas a Git.

La lectura personal requiere `alerts:read`; el reconocimiento personal de una alerta activa corresponde a OPERATOR, SUPPORT o MASTER con sesión vigente y MFA cuando procede. Las dos acciones requieren origen y CSRF, revalidación de sesión y evento reconocido por la fuente. Reconocer es una marca propia, no una resolución global, asignación de trabajo ni autorización RFC. El contador de no leídas se limita al catálogo de alertas actuales y recepciones visibles, y se desconoce si una fuente es parcial o no está disponible. La campana de consola presenta ambos contadores, filtros por fuente, enlace al recurso y actualización periódica; no almacena datos en el navegador y descarta respuestas de identidades anteriores. Las fuentes de seguridad/administración, RCA/Intent, servicios y RFC y la asignación de atención quedan pendientes de integración; ADMIN no recibe alertas operacionales. La aceptación real de sesiones, temas y navegación requiere despliegue posterior y pruebas de los perfiles existentes.
