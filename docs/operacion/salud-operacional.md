# Salud operacional de la red

## Alcance

Consolidamos observaciones vigentes de HQ, S1, S2 y el dominio SDN independiente. El catálogo contiene cuatro enlaces WAN, ocho extremos OSPF, nueve gateways VLAN y cuatro pruebas SDN de alcance fijo. Una respuesta ICMP a un gateway no certifica todos los servicios ni todas las ACL. Una ausencia esperada de respuesta SDN se interpreta junto con la conectividad positiva, el controlador y los puertos observados.

## Adquisición y contratos

El piloto de adquisición verifica el registro protegido de identidades FRR y consulta exclusivamente destinos del inventario. El publicador combina estas observaciones con HA, LACP y las cinco sondas reales de Blackbox. La salud global es una evaluación del alcance medido, no una garantía de ausencia de incidentes. Conservamos separados el estado de proceso de systemd, la salud funcional y los indicadores históricos de disponibilidad. Una fuente ausente o caducada nunca se convierte en normalidad. Los procesos periódicos en espera no se interpretan como fallas.

El publicador administrativo candidato usa una copia root no modificable por la aplicación ni por el operador. Genera un corte atómico de lectura para el grupo de la consola, ligado al identificador de arranque y a la vigencia de sus fuentes. La API pública proyecta únicamente estado, esquema y fecha del corte; la API de detalle exige autorización de red. El endpoint de salud de FastAPI conserva su contrato anterior. Ninguna de estas rutas ejecuta adquisición ni intervenciones.

## Operación y aceptación

Probamos primero la adquisición en la instalación existente sin activar el temporizador. Las unidades systemd y la regla tmpfiles son candidatas; su instalación permanente y orden de inicio requieren conciliación con la recuperación autónoma. No habilitamos autoinicio ni alteramos la política sudo en esta intervención. La cadencia propuesta es de diez segundos después de completar cada corte; queda sujeta a medición de coste y vigencia efectiva. Los estados de mantenimiento y recuperación requieren fuentes autorizadas adicionales antes de usarse. Las publicaciones reales de inferencia, RCA e Intent, el estado funcional de proveedores y el tablero/login se integran en los incrementos siguientes.

## Continuidad del desarrollo

Seguimiento: [#293](https://github.com/recm0708/netlab360/issues/293), [#205](https://github.com/recm0708/netlab360/issues/205), [#242](https://github.com/recm0708/netlab360/issues/242), [#294](https://github.com/recm0708/netlab360/issues/294), [#295](https://github.com/recm0708/netlab360/issues/295) y [#211](https://github.com/recm0708/netlab360/issues/211). Conservamos el avance en la rama `s08/salud-operacional` y un PR borrador con los controles no acreditados. Las etapas siguientes abarcan despliegue periódico protegido, acceso y tablero, componentes visuales reutilizables, sesiones, notificaciones, resiliencia y regresión. El mantenimiento tecnológico #283 permanece suspendido durante el desarrollo activo. Los cortes y registros reales se custodian fuera de Git.
