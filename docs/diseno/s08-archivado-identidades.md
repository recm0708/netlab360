# Archivado definitivo de identidades

Implementamos un núcleo candidato para separar la suspensión reversible del retiro definitivo. La migración explícita de SQLite v4 a v5 conserva las filas de identidad y los trabajos históricos, incorpora el registro de archivado inmutable y protege las identidades retiradas contra reactivación y modificaciones de credenciales. No archivamos automáticamente las cuentas deshabilitadas.

El retiro requiere reautenticación del administrador y respeta la delegación existente, impide retirar MASTER o la propia cuenta y rechaza trabajos activos del titular. Revocamos sesiones, eliminamos material MFA y recuperación, sustituimos verificadores de contraseña y vaciamos los datos personales del perfil. Los eventos y trabajos conservan su identificador original. La eliminación lógica no garantiza la desaparición de versiones históricas en copias de respaldo o medios físicos.

## Integración y publicación

El servicio admite v4 y v5 explícitamente; la migración sigue siendo una operación separada. La papelera solicita archivado definitivo solo en v5, con sesión completa, CSRF y reautenticación. La suspensión permanece reversible desde el editor. El inventario distingue activas y pendientes, deshabilitadas y archivadas; estas últimas se consultan sin controles de gestión. Los eventos históricos y el nuevo evento ACCOUNT_ARCHIVED se conservan. Los verificadores protegidos de RFC requieren sincronización de sus copias instaladas antes de migrar producción. La revocación impide reclamar nuevas intervenciones con sesiones retiradas; no interrumpe una ejecución previamente autorizada. Las pruebas usan bases temporales. No ejecutamos la migración sobre la base de producción en esta etapa.

## Estado desplegado

Activamos SQLite v5 mediante una migración explícita y protegida, después de sincronizar los verificadores RFC. Conservamos seis cuentas habilitadas con MFA, dos identidades RFC deshabilitadas y dos identidades de demostración archivadas, con sus eventos y atribuciones históricas. La prueba de archivado y la presentación por estados no sustituyen la aceptación operacional por rol, la recuperación en frío ni la custodia externa. No restauramos una copia v4 sobre la base v5 vigente.
