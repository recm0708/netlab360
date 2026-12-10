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

## Custodia candidata y bootstrap local

Ampliamos el esquema candidato v4 con tablas de semillas cifradas, intentos y verificadores de recuperación. Utilizamos AES-256-GCM con nonce aleatorio y datos asociados al identificador de cuenta. La clave de 32 bytes se suministra desde fuera de SQLite; su instalación, permisos, respaldo y recuperación quedan pendientes del despliegue protegido. El bootstrap inicial crea un MASTER deshabilitado, con rol legado VIEWER y asignación explícita MASTER. Rechazamos una segunda alta maestra mediante este mecanismo y la promoción de identidades previas. La confirmación exige contraseña y TOTP dentro de diez minutos y habilita la cuenta en una transacción que revoca sesiones. Los diez códigos de recuperación aleatorios de 128 bits se devuelven una sola vez al consumidor y solo conservamos sus verificadores SHA-256. Limitamos a cinco intentos por cuenta cada cinco minutos; la limitación global y el tratamiento de cuentas inexistentes pertenecen a la futura frontera HTTP. Consumimos contadores y códigos de recuperación de forma transaccional. La verificación de factor no emite una sesión ni constituye autorización administrativa.

## Administración y recuperación candidata

Incorporamos operaciones transaccionales de alta, habilitación, asignación de rol, recuperación de contraseña y revocación. La reautenticación comprueba la contraseña y consume un TOTP fresco para actores con MFA confirmado. No se acepta un código de recuperación como autorización de cambios sensibles. Las cuentas con contraseña temporal y las recuperadas requieren sustituirla antes de acceder a operaciones ordinarias; la futura emisión de sesiones debe verificar esta restricción. El alta ADMIN requiere confirmación MFA explícita; una deshabilitación cancela el enrolamiento pendiente y no puede revertirse mediante el formulario de enrolamiento. Una promoción a ADMIN exige MFA confirmado. Conservamos los factores confirmados al recuperar contraseñas, y revocamos las sesiones afectadas en la misma transacción. MASTER no puede modificarse mediante estas operaciones delegadas. No eliminamos cuentas ni referencias históricas.

## Política de contraseñas y alta delegada

Distinguimos el alta aleatoria de la manual. Generamos 24 caracteres con un generador criptográficamente seguro, incluyendo cuatro familias de caracteres. Entregamos el secreto generado una sola vez al administrador autorizado y marcamos el cambio obligatorio. Una contraseña manual conforme puede permanecer; la opción de cambio inicial permite exigir su sustitución incluso si es conforme. MASTER y ADMIN pueden asignar una excepción inicial a cuentas ordinarias, con cambio obligatorio; las altas privilegiadas no admiten esa excepción. En el restablecimiento de ADMIN, MASTER puede autorizar una excepción explícita; registramos la decisión sin secretos y exigimos el cambio posterior. El bootstrap aleatorio de MASTER marca la sustitución obligatoria en la misma transacción. La reautenticación con TOTP y las reglas de delegación se conservan. Exigimos entre 15 y 128 caracteres (hasta 256 bytes UTF-8) para una contraseña permanente, rechazamos valores vacíos, caracteres de control y el identificador de usuario como contraseña. Permitimos frases, espacios interiores y Unicode sin normalizar el secreto. El cambio propio y el bootstrap aplican la misma política; la recuperación administrativa mantiene el cambio obligatorio por defecto. El restablecimiento manual conforme permite seleccionar si se exige cambio; los secretos aleatorios y las excepciones débiles lo exigen siempre. No almacenamos contraseñas recuperables ni incluimos secretos en eventos o representaciones de resultados.

El consumidor HTTP deberá impedir el acceso operacional de sesiones con cambio pendiente, entregar la contraseña generada exclusivamente en la respuesta protegida y sin caché, y no registrarla en consola, telemetría ni evidencias. Los modos de alta son contratos candidatos, no funcionalidades desplegadas.

## Validación y limitaciones

El módulo candidato no está registrado en FastAPI ni modifica el almacenamiento operacional. Las pruebas sintéticas cubren el catálogo, la delegación, la migración, la reversión y los vectores públicos TOTP. Quedan pendientes el CLI local supervisado, la custodia y restauración de la clave, la recuperación de un bootstrap vencido, la recuperación supervisada de factores perdidos y de altas ADMIN canceladas, la emisión y gestión de sesiones con MFA, los perfiles y preferencias, la integración HTTP y la aceptación visual. No habilitamos roles adicionales ni creamos cuentas reales hasta completar dichos controles.

## Documentación relacionada

- [Consola interactiva y acciones](s08-consola-interactiva-y-acciones.md).
- [Servicio de consola](../../servicios/consola-s08/README.md).
