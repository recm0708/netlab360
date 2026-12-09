# Solicitudes de intervención supervisada

Separamos las consultas de diagnóstico y la inteligencia artificial de cualquier capacidad de intervención. Reutilizamos los alcances verificados previamente en el [broker operacional](s07-intent-assurance-y-rfc.md), los [ensayos operacionales](s07-ensayos-operacionales.md) y el [controlador de retardo](s06-experimentos-hq-reales-y-watchdog.md).

## Catálogo y vista previa

Definimos seis acciones candidatas en cinco familias: interrupción WAN principal, costo OSPF experimental, indisponibilidad HTTP del backend HQ, pérdida de un miembro LACP S1, interrupción de puerto SDN aislado y retardo del cliente HQ. Conservamos los destinos y estímulos delimitados. No admitimos comandos, direcciones, argumentos, aprobaciones ni evidencia de autorización enviados por el cliente. El catálogo indica explícitamente que la ejecución está deshabilitada.

Registramos `GET /api/v1/rfcs/catalog` para ambos perfiles autenticados y `POST /api/v1/rfcs/preview` exclusivamente para OPERATOR con sesión, origen y CSRF válidos. La vista previa es una selección informativa, no crea una solicitud persistente ni concede autoridad. Las rutas de aprobación, consumo y ejecución aún no están registradas. Swagger conserva las escrituras no ejecutables.

## Frontera de intervención

Exigimos aprobación administrativa separada, observación privilegiada actual, exclusión de operaciones concurrentes, consumo único, plazo de vigencia, restauración independiente armada antes de modificar el recurso y auditoría. Conservamos el mecanismo de recuperación cuando el resultado es incierto. Nunca autorizamos acciones sobre la interfaz de administración. La identidad web no equivale a un UID administrativo del sistema ni demuestra separación de personas. El modelo generativo no participa en esta frontera.

La integración del transporte Unix, la persistencia protegida, la aprobación separada y la adaptación de cada ejecutor requieren pruebas adicionales. Las pruebas previas de la topología no acreditan automáticamente esta nueva integración. La correlación de transferencias con estímulos y recuperación se evaluará de manera independiente.
