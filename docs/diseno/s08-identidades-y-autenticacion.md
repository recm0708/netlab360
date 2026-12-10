# Administración de identidades y autenticación multifactor

## Descripción

Separamos la administración de la aplicación de los permisos operacionales y de las identidades Unix protegidas. Conservamos la autoría de trabajos, solicitudes y eventos; la retirada de una cuenta no implica eliminar su historial.

## Arquitectura candidata

Definimos seis perfiles de aplicación. El catálogo es explícito y deniega permisos desconocidos. La tabla candidata `identity_roles` conserva las asignaciones anteriores sin promover cuentas. El rol legado permanece intacto mientras integramos los consumidores HTTP y de persistencia.

| Perfil | Alcance previsto |
| --- | --- |
| MASTER | Control de aplicación y administración delegada; MFA obligatorio. |
| ADMIN | Identidades, recuperación y sesiones de cuentas ordinarias; MFA obligatorio. |
| OPERATOR | Monitoreo, diagnóstico, pruebas y solicitudes RFC autorizadas por recurso. |
| SUPPORT | Diagnóstico y pruebas acotadas por un catálogo específico. |
| AUDITOR | Lectura y exportación de trazabilidad sanitizada. |
| VIEWER | Monitoreo sin operaciones privilegiadas. |

El permiso de administración no autoriza intervenciones de red. MASTER tampoco sustituye la aprobación local ni el broker protegido. La administración de MASTER se reserva a un procedimiento local supervisado; el portal no podrá crear, degradar ni recuperar estas cuentas sin dicho procedimiento. Para administrar otras cuentas se exige reautenticación y se comprueban el rol de origen y el de destino. Las restricciones del último administrador, revocación transaccional y permisos por recurso se integrarán antes de habilitar las operaciones.

## Persistencia y reversión

La migración candidata v4 crea una asignación por usuario y conserva las tablas v3. Verificamos la identidad de la base, las claves foráneas, el historial de migraciones y la integridad dentro de la transacción. La reversión lógica solo se permite mientras las asignaciones coincidan con el legado; en otro caso se requiere un procedimiento de recuperación que preserve la trazabilidad. Los eventos de migración y reversión se conservan.

## Autenticación multifactor

Las primitivas TOTP candidatas utilizan semillas aleatorias de 160 bits, HMAC-SHA1, seis dígitos y períodos de 30 segundos. Admitimos una ventana de un paso a cada lado y rechazamos contadores reutilizados. La aceptación del contador debe realizarse mediante una operación atómica en la persistencia antes de emitir sesión. No registramos semillas ni códigos de usuario.

## Validación y limitaciones

El módulo candidato no está registrado en FastAPI ni modifica el almacenamiento operacional. Las pruebas sintéticas cubren el catálogo, la delegación, la migración, la reversión y los vectores públicos TOTP. Quedan pendientes el bootstrap administrativo, la protección criptográfica de semillas, la confirmación MFA, los códigos de recuperación, los límites persistentes de intentos, la gestión de sesiones, la integración HTTP y la aceptación visual. No habilitamos roles adicionales ni creamos cuentas reales hasta completar dichos controles.

## Documentación relacionada

- [Consola interactiva y acciones](s08-consola-interactiva-y-acciones.md).
- [Servicio de consola](../../servicios/consola-s08/README.md).
