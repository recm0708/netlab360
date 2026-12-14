# Administración de identidades y autenticación multifactor

## Descripción

Separamos la administración de la aplicación de los permisos operacionales y de las identidades Unix protegidas. Conservamos la autoría de trabajos, solicitudes y eventos; la retirada de una cuenta no implica eliminar su historial.

## Arquitectura candidata (diseño histórico)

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

Ampliamos el esquema candidato v4 con tablas de semillas cifradas, intentos y verificadores de recuperación. Utilizamos AES-256-GCM con nonce aleatorio y datos asociados al identificador de cuenta. La clave de 32 bytes se suministra desde fuera de SQLite; su instalación, permisos, respaldo y recuperación quedan pendientes del despliegue protegido. El bootstrap inicial crea un MASTER deshabilitado, con rol legado VIEWER y asignación explícita MASTER. Rechazamos una segunda alta maestra mediante este mecanismo y la promoción de identidades previas. La confirmación exige contraseña y TOTP dentro de diez minutos y habilita la cuenta en una transacción que revoca sesiones. Los diez códigos de recuperación aleatorios de 128 bits se devuelven una sola vez al consumidor y solo conservamos sus verificadores criptográficos unidireccionales de 256 bits. Limitamos a cinco intentos por cuenta cada cinco minutos; la limitación global y el tratamiento de cuentas inexistentes pertenecen a la futura frontera HTTP. Consumimos contadores y códigos de recuperación de forma transaccional. La verificación de factor no emite una sesión ni constituye autorización administrativa.

## Administración y recuperación candidata

Incorporamos operaciones transaccionales de alta, habilitación, asignación de rol, recuperación de contraseña y revocación. La reautenticación comprueba la contraseña y consume un TOTP fresco para actores con MFA confirmado. No se acepta un código de recuperación como autorización de cambios sensibles. Las cuentas con contraseña temporal y las recuperadas requieren sustituirla antes de acceder a operaciones ordinarias; la futura emisión de sesiones debe verificar esta restricción. El alta ADMIN requiere confirmación MFA explícita; una deshabilitación cancela el enrolamiento pendiente y no puede revertirse mediante el formulario de enrolamiento. Una promoción a ADMIN exige MFA confirmado. Conservamos los factores confirmados al recuperar contraseñas, y revocamos las sesiones afectadas en la misma transacción. MASTER no puede modificarse mediante estas operaciones delegadas. No eliminamos cuentas ni referencias históricas.

## Política de contraseñas y alta delegada

Distinguimos el alta aleatoria de la manual. Generamos 24 caracteres con un generador criptográficamente seguro, incluyendo cuatro familias de caracteres. Entregamos el secreto generado una sola vez al administrador autorizado y marcamos el cambio obligatorio. Una contraseña manual conforme puede permanecer; la opción de cambio inicial permite exigir su sustitución incluso si es conforme. MASTER y ADMIN pueden asignar una excepción inicial a cuentas ordinarias, con cambio obligatorio; las altas privilegiadas no admiten esa excepción. En el restablecimiento de ADMIN, MASTER puede autorizar una excepción explícita; registramos la decisión sin secretos y exigimos el cambio posterior. El bootstrap aleatorio de MASTER marca la sustitución obligatoria en la misma transacción. La reautenticación con TOTP y las reglas de delegación se conservan. Exigimos entre 15 y 128 caracteres (hasta 256 bytes UTF-8) para una contraseña permanente, rechazamos valores vacíos, caracteres de control y el identificador de usuario como contraseña. Permitimos frases, espacios interiores y Unicode sin normalizar el secreto. El cambio propio y el bootstrap aplican la misma política; la recuperación administrativa mantiene el cambio obligatorio por defecto. El restablecimiento manual conforme permite seleccionar si se exige cambio; los secretos aleatorios y las excepciones débiles lo exigen siempre. No almacenamos contraseñas recuperables ni incluimos secretos en eventos o representaciones de resultados.

El consumidor HTTP deberá impedir el acceso operacional de sesiones con cambio pendiente, entregar la contraseña generada exclusivamente en la respuesta protegida y sin caché, y no registrarla en consola, telemetría ni evidencias. Los modos de alta son contratos candidatos, no funcionalidades desplegadas.

## Sesiones candidatas y perfil personal

Emitimos sesiones v4 después de verificar la contraseña y, cuando corresponda, consumir TOTP o un código de recuperación dentro de la misma transacción. Conservamos una sesión por cuenta y el contexto de factor vinculado al digest mediante clave foránea. Las sesiones heredadas sin contexto v4 no acreditan autenticación. Resolvemos el rol efectivo, el estado de cuenta y el factor en cada acceso. Una contraseña pendiente restringe la sesión al cambio propio; la recuperación concede exclusivamente un contexto restringido, sin permisos ordinarios ni administrativos, hasta completar el procedimiento supervisado pendiente. Revocamos la sesión al sustituir la contraseña. Las sesiones restringidas vencen a los diez minutos y no se renuevan; las completas mantienen ocho horas como límite absoluto, cinco minutos de actividad y un minuto de aviso. No ampliamos vigencia por lectura ni aceptamos escrituras sin comprobante CSRF en los consumidores que lo requieren.

Gestionamos el perfil propio a partir del token de sesión, sin aceptar un identificador de tercero. Conservamos nombre, correo opcional y preferencia de tema (sistema, claro u oscuro). Aceptamos fotografías JPEG/PNG estáticas de hasta 2 MiB y cuatro millones de píxeles, que reconstruimos como PNG RGB de hasta 256 píxeles por lado, sin metadatos y con límite de almacenamiento. No servimos el archivo original ni registramos datos personales en los eventos de cambio. Las rutas HTTP deberán limitar sus cuerpos, proteger el origen, servir las fotografías con un tipo fijo y aplicar una política de caché privada.

## Renovación del autenticador y trazabilidad

Preparamos URI `otpauth` con emisor NETLAB360, identificador individual, HMAC-SHA1, seis dígitos y período de 30 segundos. El consumidor deberá renderizar el QR localmente, sin servicios externos, sin caché y sin registrar el URI. Permitimos sustituir el autenticador propio sin límite acumulado, tras reautenticación con contraseña y TOTP vigente cuando exista. Conservamos el factor anterior hasta confirmar el nuevo. Vinculamos el candidato cifrado a la sesión de origen; cancelar, cerrar la sesión o revocarla descarta el candidato. La confirmación sustituye el factor, genera nuevos códigos de recuperación y revoca sesiones en una transacción. No ofrecemos desactivación de MFA obligatorio ni recuperación de semillas anteriores. La pérdida del factor sigue requiriendo recuperación supervisada.

Proyectamos los eventos de identidad conocidos mediante identificador, fecha, tipo, actor y destinatario, sin entregar el JSON original. Cada titular puede consultar su historial y los perfiles con permiso `security:audit` pueden consultar la vista global. No exponemos contraseñas, factores, direcciones de correo ni fotografías. El registro de resultados y cambios pertenece a la persistencia privada; no se permiten modificaciones ni eliminaciones de auditoría desde el portal. La presentación, el QR renderizado y las rutas HTTP quedan pendientes de integración.

## Validación y limitaciones

El módulo candidato no está registrado en FastAPI ni modifica el almacenamiento operacional. Las pruebas sintéticas cubren el catálogo, la delegación, la migración, la reversión y los vectores públicos TOTP. Quedan pendientes el CLI local supervisado, la custodia y restauración de la clave, la recuperación de un bootstrap vencido, la recuperación supervisada de factores perdidos y de altas ADMIN canceladas, la integración de sesiones, perfiles y preferencias con HTTP y la aceptación visual. No habilitamos roles adicionales ni creamos cuentas reales hasta completar dichos controles.

## Documentación relacionada

- [Consola interactiva y acciones](s08-consola-interactiva-y-acciones.md).
- [Servicio de consola](../../servicios/consola-s08/README.md).

## Frontera HTTP candidata de identidades

Implementamos un registro explícito de rutas de identidad v4 bajo `/api/v1/identity`, con una aplicación ASGI aislada para pruebas. No conectamos todavía estas rutas a la consola operacional ni a los transportes de red. La cookie independiente es HttpOnly y SameSite estricta; exigimos origen local exacto en escrituras, CSRF y autorización por alcance, limitamos cuerpos y derivaciones scrypt simultáneas y evitamos reflejar credenciales o detalles de validación. El cambio de contraseña propio vincula la sesión a la misma transacción de modificación. Las rutas de perfil, fotografía y auditoría no aceptan identificadores de terceros.

El enrolamiento y la rotación entregan el URI TOTP exclusivamente al titular autorizado, con prohibición de caché. La representación QR local, la custodia de clave en el servicio, la recuperación supervisada, las operaciones administrativas por HTTP y la conexión de los consumidores operacionales quedan pendientes de integración. Las pruebas ASGI no equivalen a aceptación en navegador ni despliegue.

## Administración HTTP y aprovisionamiento visual

Incorporamos un inventario paginado de cuentas con proyección mínima de datos y operaciones delegadas de alta, roles, habilitación, credenciales y sesiones. Validamos la sesión y CSRF dentro de las transacciones de escritura, además de la reautenticación del actor. El QR se genera localmente a partir del URI TOTP con qrcode 8.2 y Pillow; la respuesta no se cachea y contiene material de enrolamiento sensible. La instalación protegida y la lectura mediante un autenticador físico requieren aceptación posterior.

## Integración de lectores operacionales

Separamos la autorización granular de los contratos legados mediante una selección explícita de la aplicación. Validamos el alcance de sesión antes de consultar topología, fuentes, históricos, sondas, alertas, RCA, AIOps y Copilot RAG. Conservamos los catálogos y los límites de los lectores; la consulta documental exige origen y CSRF y utiliza la cookie de su generación. No habilitamos todavía la selección v4 en el ensamblador oficial. Los trabajos, RFC, diagnóstico técnico y la navegación requieren conciliación adicional con los consumidores protegidos.

## Trabajos y diagnóstico técnico

Integramos el diagnóstico técnico y Swagger mediante el permiso de lectura correspondiente, sin convertir los roles nuevos en operadores legados. Para los trabajos limitamos SUPPORT a ping corto y HTTP con perfil predeterminado y rutas del catálogo. MASTER y OPERATOR conservan el catálogo completo. Revalidamos sesión, permiso y selección dentro de las transacciones de reserva, lectura, cancelación y reclamación; si la sesión se revoca antes de reclamar una reserva, cancelamos únicamente el trabajo en cola sin iniciar tráfico. No alteramos la ejecución protegida ni la conservación de reservas de resultado incierto. La autorización de solicitudes RFC y el ensamblador v4 se integran después de conciliar los consumidores protegidos.

## Intervenciones supervisadas y ensamblado HTTP

Integramos las solicitudes RFC con el rol efectivo y una sesión completa. El verificador protegido comprueba la vinculación por digest, el estado habilitado, el plazo, el contexto MFA y la ausencia de una contraseña pendiente de cambio. Conservamos la aprobación externa y la ejecución privilegiada independiente. El catálogo puede consultarse con permiso de lectura operacional; las solicitudes siguen limitadas al titular autorizado. La consulta transversal de trazabilidad para auditoría permanece pendiente.

El ensamblador admite una clave explícita para el modo v4; no registra rutas de autenticación legadas ni activa el transporte RFC por variable de entorno en ese modo. No publica todavía el frontend legado sobre v4. Validamos estos contratos con bases temporales y un transporte inerte; la conciliación de las copias instaladas y el despliegue protegido son comprobaciones independientes.

## Acceso gráfico y perfil personal

Separamos las páginas de identidad de la navegación operacional durante la integración. Presentamos el inicio de sesión, el cambio obligatorio de contraseña, el alcance de recuperación restringida, el enrolamiento mediante QR y el perfil propio. La confirmación inicial de MASTER utiliza el factor preparado por el bootstrap local. Las operaciones de perfil, fotografía, contraseña y renovación MFA conservan las comprobaciones HTTP y transaccionales del servidor. Entregamos los códigos de recuperación una sola vez y no persistimos credenciales ni tokens en el navegador. Las pruebas de rutas y recursos no sustituyen la aceptación visual con el navegador ni el escaneo físico del QR.

## Administración gráfica de cuentas y auditoría

Presentamos el inventario paginado de cuentas y las acciones delegadas exclusivamente a MASTER y ADMIN con MFA verificado. Reutilizamos las fronteras HTTP para crear cuentas, cambiar roles y estado, restablecer contraseñas y revocar sesiones. Entregamos las contraseñas aleatorias una sola vez en memoria y exigimos confirmación de las excepciones manuales. La vista global de auditoría está disponible para MASTER, ADMIN y AUDITOR; filtramos solamente la página consultada. La ruta /administration redirige las sesiones restringidas al flujo de identidad. Conservamos la navegación operacional separada hasta adaptar sus contratos.

## Navegación operacional por identidad efectiva

Integramos las vistas originales con el alcance completo de la sesión v4 y un catálogo explícito de permisos por página. Redirigimos las sesiones temporales o de recuperación al flujo de identidad y las cuentas administrativas sin lectura operacional a su sección de seguridad. El servidor enumera las rutas permitidas; el cliente conserva los roles efectivos y adapta únicamente los contratos de sesión. Mantenemos los controles independientes de cada endpoint, las restricciones de trabajos y las RFC supervisadas. Reutilizamos los recursos locales y las políticas CSP delimitadas por vista. Las pruebas ASGI no sustituyen la aceptación en navegador de los seis perfiles. La consulta transversal de trazabilidad RFC y la recuperación supervisada de MFA permanecen pendientes.

## Custodia, recuperación local y ensayo de restauración

Custodiamos la clave AES de 32 bytes en un archivo exclusivo de la identidad Unix del servicio, con permisos 0600. Impedimos sustituir una clave existente o generar otra si ya existen factores cifrados. La copia externa de la clave se conserva separada de SQLite y nunca se publica.

Recuperamos MFA bajo supervisión local explícita, con contraseña vigente y confirmación del nuevo TOTP. La preparación reside en memoria y no cambia el factor anterior. Al confirmar, revocamos sesiones y sustituimos códigos de recuperación; conservamos la política de contraseña y el rol. No reactivamos cuentas deshabilitadas, salvo el alta privilegiada expresamente pendiente. La CLI exige identidad Unix dedicada y terminal interactiva; no acepta secretos como argumentos.

Ensayamos el respaldo mediante SQLite Backup API en un directorio nuevo y privado, verificamos el esquema y los factores cifrados, y restauramos exclusivamente sobre otra copia. Invalidamos sesiones y códigos de recuperación de la copia restaurada. No realizamos una restauración operacional automática: antes de cualquier restauración real conciliamos cambios de contraseñas, factores, habilitaciones, contadores y autorizaciones posteriores al respaldo, además de la custodia externa de la clave.

## Trazabilidad RFC y selección explícita de identidad en el servicio

Separamos la consulta transversal del contrato de solicitud. MASTER y AUDITOR consultan una proyección paginada de solicitudes; SUPPORT consulta únicamente agregados de escenario y estado. El broker comprueba el UID de su cliente y vuelve a validar el rol efectivo, contexto de sesión y MFA mediante un proceso sin privilegios. No expone digests, comprobantes ni comandos. La lectura no modifica el estado persistido, incluso si una solicitud ha vencido y aún no se ha reconciliado.

El ensamblador dedicado admite una selección explícita de identidad v4. Bajo el lock de instancia verificamos esquema y clave antes de recuperar trabajos. No activamos esta selección automáticamente ni modificamos el servicio instalado; la conciliación de dependencias, copias protegidas y respaldo operacional se realiza antes del despliegue.


## Verificación aislada de la trazabilidad

Separamos la comprobación de sesión de lectura del broker RFC mediante un socket Unix privado, activado por systemd y reservado a root. El verificador se ejecuta con la identidad de aplicación, sin capacidades Linux, sin acceso de escritura al directorio de estado y sin red IP. Validamos la credencial del par, una trama acotada y la política SQL de lectura. Ante indisponibilidad o respuesta inválida, denegamos la consulta. Conservamos el mecanismo de autorización local de ejecución sin modificaciones.

## Importación del verificador en la instalación protegida

Conservamos el árbol del broker bajo propiedad exclusiva de root. El servicio de verificación utiliza la copia de fuentes de la consola protegida, accesible a la identidad dedicada y no modificable por ella. Mantenemos el socket privado, las capacidades nulas y la consulta SQLite de solo lectura. Comprobamos el contrato de importación antes de activar la persistencia de identidades.

## Estado desplegado y navegación de identidad

Desplegamos la persistencia v5 y el acceso en dos pasos con seis identidades habilitadas con MFA; conservamos dos identidades RFC deshabilitadas y dos archivadas, sin eliminar su atribución histórica. Los apartados candidatos anteriores registran la evolución del diseño y no describen por sí solos el estado operativo actual.

La consola consulta el perfil y fotografía propios mediante las rutas autenticadas, sin aceptar identificadores de terceros. Mostramos un PNG normalizado o la inicial del nombre, y descartamos respuestas tardías si cambia la identidad o vence el contexto de consulta. La CSP de consola admite imágenes data:; la de identidad permite self y data:, y la de observabilidad admite además blob: para su presentación gráfica. No ampliamos los orígenes de scripts ni de formularios.

Ofrecemos el regreso lateral y superior a Inicio solo con sesión completa, rol distinto de ADMIN y autorización explícita de /home. La política de servidor sigue siendo determinante. En ADMIN con MFA verificado, Cambiar usuario revoca primero la sesión actual y reutiliza las ventanas de credenciales y segundo factor en una página de acceso sin contenido privado anterior. La cancelación no restaura la sesión revocada; una revocación no confirmada impide iniciar el cambio.

Acreditamos las dos ventanas de cambio de cuenta, el perfil en ambos temas y el acceso superior de retorno en navegador con MASTER. Contrastamos sintéticamente el retorno de los cinco roles operacionales y la denegación de ADMIN, sesiones restringidas y anónimas. Conservamos como pendientes la fotografía real en navegador, la aceptación operacional positiva y negativa por cada identidad, la recuperación y la custodia externa autorizada de la clave MFA.

## Política configurable de inactividad

El candidato admite SQLite v6 mediante migración explícita desde v5. Las tablas `identity_idle_policy` e `identity_last_activity` conservan el plazo por cuenta y la última actividad de la sesión. El valor predeterminado sigue siendo 240 segundos; admitimos 120 a 1800 segundos en incrementos de 60, un aviso adicional de 60 segundos y límite absoluto de ocho horas. Las sesiones restringidas conservan su plazo independiente. La migración conserva los vencimientos existentes y utiliza una cota conservadora para la actividad anterior no registrada.

MASTER gestiona su política y las cuentas autorizadas; ADMIN gestiona la propia y las de roles ordinarios, no MASTER ni otros ADMIN. `POST /api/v1/identity/accounts/{target}/idle-policy` requiere sesión completa, origen, CSRF, contraseña actual y TOTP, revalidados en la transacción. El cambio recalcula el vencimiento de las sesiones completas aún vigentes, sin reactivar caducadas, y registra actor, objetivo y valores anterior y nuevo. El archivado retira la política y los metadatos de sesión asociados.

El cliente consulta el plazo cada quince segundos sin registrar actividad y al recuperar visibilidad. Solo la interacción humana delimitada o la confirmación explícita renueva la sesión. El catálogo OpenAPI contiene 74 operaciones en cuatro configuraciones, incluyendo transportes RFC opcionales. La regresión sintética de 306 casos acredita los contratos dirigidos de identidad, trabajos, archivado y verificadores RFC; la instalación, migración operacional, custodia previa y aceptación entre pestañas siguen pendientes.
