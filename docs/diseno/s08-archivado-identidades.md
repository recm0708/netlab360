# Archivado definitivo de identidades

Implementamos un núcleo candidato para separar la suspensión reversible del retiro definitivo. La migración explícita de SQLite v4 a v5 conserva las filas de identidad y los trabajos históricos, incorpora el registro de archivado inmutable y protege las identidades retiradas contra reactivación y modificaciones de credenciales. No archivamos automáticamente las cuentas deshabilitadas.

El retiro requiere reautenticación del administrador y respeta la delegación existente, impide retirar MASTER o la propia cuenta y rechaza trabajos activos del titular. Revocamos sesiones, eliminamos material MFA y recuperación, sustituimos verificadores de contraseña y vaciamos los datos personales del perfil. Los eventos y trabajos conservan su identificador original. La eliminación lógica no garantiza la desaparición de versiones históricas en copias de respaldo o medios físicos.

## Alcance del candidato

El núcleo y sus pruebas utilizan bases temporales. Todavía no habilitamos el esquema v5 en el servicio web, ni registramos endpoints, filtros o acciones de archivado. Antes de la publicación operacional debemos conciliar todos los consumidores de esquema, integrar autorización de sesión y CSRF, inventario, auditoría y controles de interfaz, y validar respaldo y recuperación. No ejecutamos la migración sobre la base de producción en esta etapa.
