# Salud operacional de la red

## Alcance

Consolidamos observaciones vigentes de HQ, S1, S2 y el dominio SDN independiente. El catálogo contiene cuatro enlaces WAN, ocho extremos OSPF, nueve gateways VLAN y cuatro pruebas SDN de alcance fijo. Una respuesta ICMP a un gateway no certifica todos los servicios ni todas las ACL. Una ausencia esperada de respuesta SDN se interpreta junto con la conectividad positiva, el controlador y los puertos observados.

## Implementación vigente

La adquisición periódica protegida y el lector HTTP están instalados. Inicio utiliza cortes vigentes de salud, indicadores funcionales por sede, estados de servicios independientes del catálogo tecnológico y consultas autorizadas de inferencia, RCA e Intent. El catálogo visible se limita a las dependencias propias de NETLAB360 y muestra componente, versión instalada y fecha local acreditada; el inventario técnico original permanece separado. La versión del producto se presenta en el pie de página. Acreditamos el arranque integrado del consumidor tras el reinicio del invitado y la recuperación en caliente de las revisiones de interfaz. La aceptación visual comunicada por el usuario no sustituye los ensayos de falla, permisos efectivos ni la validación de todos los navegadores.

Los apartados de pilotos y refinamientos que siguen describen resultados y limitaciones de sus cortes históricos, no el estado vigente de instalación.

## Agregación por sede y dominio

La revisión candidata centraliza la cobertura de salud en el backend, mediante un catálogo de 24 comprobaciones: tres routers, dos evaluaciones de redundancia WAN, nueve gateways VLAN, tres agregaciones LACP, un frontal HTTP, un dominio SDN y cinco sondas. Conservamos los denominadores esperados, las cantidades conocidas, normales, degradadas, en fallo y desconocidas.

Cada sede contiene sus recursos locales y las rutas compartidas que le corresponden. No sumamos los denominadores de las sedes para reconstruir el total global porque algunas comprobaciones pertenecen a ambos extremos. El dominio SDN independiente se conserva separado de las sedes. La salud no constituye atribución causal ni demuestra disponibilidad de todos los servicios.

Proyectamos las nuevas agregaciones exclusivamente en el detalle autenticado, desde el mismo corte vigente. Conservamos el contrato público mínimo, los plazos de caducidad y las restricciones de autorización. El frontend presenta los resultados del servidor y muestra ausencia de cobertura cuando faltan esos datos.

Esta ampliación no genera nuevas adquisiciones ni modifica los ejecutores de red. Las pruebas reales, la medición de sobrecarga, el despliegue protegido y la aceptación visual permanecen pendientes.

## Evidencia funcional de servicios y diagnóstico asesor

La revisión candidata separa los estados administrativos de 29 unidades y dos recursos lógicos, FRRouting y Faucet, de sus comprobaciones observadas. La evidencia distingue cobertura de adquisición y resultado funcional de recursos. Una falla de conectividad medida correctamente conserva la adquisición como disponible, sin atribuir la falla a Prometheus o Blackbox.

Reutilizamos los cortes existentes de routers, WAN, SDN, HTTP y NOC. Los componentes sin comprobación funcional específica conservan estado desconocido, incluso cuando su proceso está activo. Los resultados compartidos no demuestran causalidad ni certifican la totalidad de funciones de un servicio.

El resumen RCA e Intent conserva vigencias independientes, candidatos y brechas de cobertura. Diferenciamos abstención, histórico, ausencia, errores y resultados recientes. La ausencia de candidatos no acredita ausencia de incidentes reales.

Conservamos la autorización, el contrato público, el inventario tecnológico y la frecuencia de adquisición. Las comprobaciones específicas restantes de productores, escenarios reales y aceptación del despliegue permanecen pendientes.

## Adquisición y contratos

El piloto de adquisición verifica el registro protegido de identidades FRR y consulta exclusivamente destinos del inventario. El publicador combina estas observaciones con HA, LACP y las cinco sondas reales de Blackbox. La salud global es una evaluación del alcance medido, no una garantía de ausencia de incidentes. Conservamos separados el estado de proceso de systemd, la salud funcional y los indicadores históricos de disponibilidad. Una fuente ausente o caducada nunca se convierte en normalidad. Los procesos periódicos en espera no se interpretan como fallas.

El publicador administrativo usa una copia root no modificable por la aplicación ni por el operador. Genera un corte atómico de lectura para el grupo de la consola, ligado al identificador de arranque y a la vigencia de sus fuentes. La API pública proyecta únicamente estado, esquema, fecha del corte y plazo restante de vigencia; la API de detalle exige autorización de red. El endpoint de salud de FastAPI conserva su contrato anterior. Ninguna de estas rutas ejecuta adquisición ni intervenciones.

## Operación y aceptación

Probamos primero la adquisición en la instalación existente sin activar el temporizador. Las unidades systemd y la regla tmpfiles son candidatas; su instalación permanente y orden de inicio requieren conciliación con la recuperación autónoma. No habilitamos autoinicio ni alteramos la política sudo en esta intervención. El piloto con espera de diez segundos publicó cuatro cortes normales, pero solo 31 de 61 muestras fueron vigentes. Optimizamos las pruebas ICMP de alcance fijo (dos paquetes espaciados 200 ms, espera de un segundo y concurrencia máxima de tres en VLAN o dos en SDN) y proponemos tres segundos de espera entre ciclos. Conservamos las ventanas de vigencia; exigimos contrastar la continuidad y coste antes de instalar permanentemente. Los estados de mantenimiento y recuperación requieren fuentes autorizadas adicionales antes de usarse. Las publicaciones reales de inferencia, RCA e Intent, el estado funcional de proveedores y el tablero/login se integran en los incrementos siguientes.

## Continuidad del desarrollo (registro histórico)

Seguimiento: [#293](https://github.com/recm0708/netlab360/issues/293), [#205](https://github.com/recm0708/netlab360/issues/205), [#242](https://github.com/recm0708/netlab360/issues/242), [#294](https://github.com/recm0708/netlab360/issues/294), [#295](https://github.com/recm0708/netlab360/issues/295) y [#211](https://github.com/recm0708/netlab360/issues/211). Conservamos el avance en la rama `s08/salud-operacional` y un PR borrador con los controles no acreditados. Las etapas siguientes abarcan despliegue periódico protegido, acceso y tablero, componentes visuales reutilizables, sesiones, notificaciones, resiliencia y regresión. El mantenimiento tecnológico #283 permanece suspendido durante el desarrollo activo. Los cortes y registros reales se custodian fuera de Git.

## Presentación operacional

Incorporamos un cuadro agregado en el acceso y durante MFA, con texto y punto de color, sin credenciales ni detalles de topología. El contrato público añade el plazo restante `valid_for_ms`; la interfaz descarta el corte vencido mediante un reloj monotónico. Inicio consume la misma evaluación mediante autorización de red y separa los estados de recursos, sondas y procesos. RCA e Intent se consultan por la ruta autorizada existente, sin convertir resultados históricos en diagnósticos actuales.

Reutilizamos los componentes de estado y ayuda contextual bajo demanda, con soporte de ambos temas. La revisión transversal de todas las páginas y las pruebas de accesibilidad corresponden a #205. La definición candidata de adquisición no inicia el recuperador por dependencia: exige que este esté activo, y comprueba que la consola esté activa antes de medir. Durante mantenimiento deberá detenerse el temporizador y esperar a que termine la adquisición antes de cerrar la admisión o detener recursos; la instalación permanente, validación de ciclos y retorno siguen pendientes.

## Validación de continuidad operacional

El candidato de cadencia reducida aprobó las pruebas dirigidas y la CI, pero el primer intento de medición se detuvo al importar el paquete API con la identidad de lectura. Exigimos verificar el catálogo de once archivos, normalizar únicamente los modos de la copia candidata y comprobar la importación antes de activar el temporizador temporal. Contrastamos los once archivos y normalizamos sus permisos sin modificar sus bytes. Verificamos la importación antes y después de sustituir temporalmente la copia. En la repetición registramos 15 cortes, 181 de 181 muestras vigentes, 0 sin vigencia y una brecha máxima de 0 muestras de medio segundo. El margen mínimo observado entre cortes fue 3.316 segundos. Acreditamos continuidad durante 90 segundos en la línea base medida y retorno de la copia anterior. No certificamos continuidad indefinida, estados de falla ni comportamiento del navegador. El despliegue permanente, el arranque integrado y la aceptación visual continúan pendientes. Conservamos los registros privados fuera de Git y mantenemos el PR de salud abierto.

## Refinamiento de acceso y tablero

El despliegue candidato acreditó 46 consultas HTTP vigentes de 46, ocho cortes y las denegaciones previstas (401, 400 y 405). La revisión visual mostró contraste insuficiente del rótulo de acceso en tema claro y exceso de ancho de tarjetas y estados de tabla. Reubicamos el indicador público junto al control de apariencia, mantenemos cinco columnas iguales en escritorio amplio, con reducción progresiva a cuatro, tres, dos o una según el ancho, y dejamos libres las pistas de filas incompletas. Aplicamos anchuras según el esquema real de cada tabla, estado textual con fondo localizado y una marca semántica discreta en las tablas comunes. Conservamos ayuda contextual y desplazamiento. La aceptación visual de la nueva presentación, la integración del arranque y la revisión de las restantes vistas siguen pendientes; no alteramos los contratos ni la adquisición.

## Paleta compartida y contraste

Conservamos la política interna de contraste 7:1 para textos semánticos y 3:1 para los indicadores y límites de controles contrastados. El verde de texto y el punto positivo tienen tokens distintos para equilibrar percepción y legibilidad; el estado de mantenimiento usa tokens por tema y Swagger conserva la correspondencia del método POST. Las demás parejas declaradas se verifican, no se cambian por preferencia arbitraria. Los estados mantienen sus etiquetas y significado; un proceso bajo demanda en espera no implica degradación de red.

El auditor local `scripts/validacion/auditar_paleta_ui.py --output <ruta-privada.json>` calcula relaciones sRGB, registra opciones de verde y candidatos cromáticos en CSS, JS, HTML y SVG; las exclusiones se enumeran. Las regresiones verifican ambos temas y automático, y un caso negativo. El análisis estático no acredita conformidad WCAG integral. Quedan pendientes la revisión de colores literales y gráficas, estilos calculados en navegador, axe-core o Lighthouse local con procedencia fijada, teclado, táctil y aceptación de las demás vistas (#205 y #211). No enviamos datos de sesión ni capturas sensibles a servicios externos. Conservamos el PR #296 y la rama de desarrollo; la integración de arranque y las demás ampliaciones permanecen abiertas.

## Homologación transversal de presentación

Incorporamos indicadores compactos en las tablas operacionales y de alertas, conservando el estado semántico de la celda y los datos observados. Trasladamos ayudas de historial propio, Copiloto, sondas y topología a controles contextuales, sin ocultar advertencias ni estados dinámicos. El auditor de paleta contrastó 192 pares en K5A5-R1; la homologación de los restantes renderizadores y la revisión de colores calculados en navegador requieren aceptación independiente en #205. Conservamos el arranque de salud pendiente y la actualización tecnológica suspendida.

## Homologación adicional y arranque de salud

Reutilizamos los indicadores de estado en pruebas, observabilidad, solicitudes supervisadas e Intent/AIOps. Los colores de una solicitud describen su ciclo administrativo, no la salud de la red. Conservamos etiquetas, permisos, valores, tablas especializadas y controles originales. La auditoría de accesibilidad en navegador se ejecuta con herramientas locales en un entorno separado, sin credenciales, contra el acceso real y componentes sintéticos identificados; sus hallazgos no equivalen a conformidad integral ni sustituyen la revisión de vistas autenticadas.

El temporizador de salud se integra como consumidor posterior a la recuperación autónoma mediante una dependencia de orden y requisito sin iniciar el ejecutor de reconstrucción. Se vincula a `multi-user.target`, no a `timers.target`, y conserva las relaciones de apagado explícitas. Reutilizamos sin cambios la configuración tmpfiles instalada en el despliegue anterior, que recrea únicamente el directorio efímero de cortes con propiedad administrativa y lectura de grupo. Conservamos la copia protegida de recuperación previamente aceptada; la prueba de arranque en frío, la funcionalidad de productores y la aceptación integral siguen pendientes. No se aumenta ninguna ventana de vigencia.

La matriz de compatibilidad utiliza Chromium, Firefox y WebKit en entornos aislados, con resultados separados por motor, dos temas y cinco resoluciones de componentes. No exigimos un navegador comercial específico. Los motores de Playwright no equivalen a certificar cada versión comercial ni Safari nativo; quedan pendientes las vistas autenticadas y las comprobaciones reales de plataforma. Las bibliotecas indispensables de validación pueden instalarse con autorización administrativa, mediante una transacción aditiva y un inventario reproducible. No se deshabilitan las protecciones globales del anfitrión.

## Lectura conjunta de métricas binarias

Las consultas separadas de `up` y `probe_success` pueden observar incorporaciones de muestras distintas aun cuando comparten instante de evaluación. En el diagnóstico del episodio TCP recuperamos series retrospectivas coherentes; no reproducimos una discrepancia persistente ni acreditamos la causa raíz. Consultamos las dos métricas mediante un selector matricial único y validamos sus identidades y timestamps por separado. Conservamos las consultas opcionales, la ventana de 60 minutos, el límite de bytes, las reglas de emparejamiento, los estados desconocidos y los plazos de vigencia. Una discrepancia real sigue invalidando la sonda; una ausencia no se imputa como éxito o fallo. La evaluación conjunta reduce la ventana entre consultas, pero no certifica atomicidad absoluta de almacenamiento. La aceptación requiere contrastar el lector candidato con datos reales y superar regresión y CI antes de modificar la instalación.

## Aceptación de continuidad y accesibilidad

El lector de métricas binarias se instaló en el publicador protegido. Las tres ventanas de aceptación de ese despliegue registraron 963 consultas normales vigentes de 963; conservamos la API anterior y su PID. Integramos después el temporizador con multi-user.target y la recuperación autónoma: 423 consultas normales de 423 en tres ventanas, sin omisiones de turno en las mediciones finales. El temporizador quedó activo y habilitado; la prueba de arranque en frío sigue pendiente. No ampliamos vigencias ni modificamos la topología.

La auditoría aislada con Firefox completó 10 comprobaciones de diseño de 10 y 14 ejecuciones axe. Identificó una región desplazable sin foco en el fixture, en ambos temas, y seis resultados incompletos de contraste; estos últimos no constituyen infracciones confirmadas. Chromium quedó bloqueado por sandbox y WebKit por bibliotecas del anfitrión. Incorporamos foco de teclado, nombre accesible y foco visible en las tablas desplazables reales y en el fixture; no desactivamos el sandbox, instalamos paquetes del sistema ni alteramos el degradado del acceso. Pendientes: contraste manual, vistas autenticadas, motores en entorno aislado compatible, activación del lector en FastAPI y arranque en frío coordinado.

## Dependencias de validación y compatibilidad

El entorno de auditoría reutiliza Playwright 1.66.0, Playwright Core 1.66.0 y axe-core 4.14.1, con Node.js v24.22.3 y npm 11.19.1. Son herramientas de validación, no dependencias del publicador ni de la API operacional. El inventario [de dependencias de navegador](../../inventario/dependencias-validacion-navegador.json) registra versiones, procedencia, paquetes transitivos y resultados.

| Dependencia | Versión instalada | Finalidad |
|---|---|---|
| `libavif16` | 1.3.0-1ubuntu4 | Decodificación y codificación de imágenes AVIF para WebKit |
| `libmanette-0.2-0` | 0.2.13-1 | Biblioteca de acceso a mandos y dispositivos de entrada utilizada por WebKit |
| `libgav1-2:amd64` | 0.20.0-2build1 | Dependencia transitiva: AV1 decoder developed by Google -- runtime library |
| `libhidapi-hidraw0:amd64` | 0.15.0-2 | Dependencia transitiva: Multi-Platform library for communication with HID devices (hidraw backend) |
| `libyuv0:amd64` | 0.0.1922.20260106-1 | Dependencia transitiva: Library for YUV scaling (shared library) |

| Motor | Versión efectiva | Diseño | Auditorías | Infracciones | Incompletos | Estado |
|---|---|---:|---:|---:|---:|---|
| chromium | No verificada | 0/10 | 0/14 | 0 | 0 | PENDIENTE |
| firefox | 162.0 | 10/10 | 14/14 | 0 | 6 | APROBADO_EN_ALCANCE |
| webkit | 27.2 | 10/10 | 14/14 | 0 | 6 | APROBADO_EN_ALCANCE |

Las pruebas abarcan el acceso real sin sesión y un fixture sintético. Un error de arranque no acredita incompatibilidad; cero infracciones en una auditoría no ejecutada tampoco acredita conformidad. Los resultados incompletos requieren comprobación manual. Conservamos el sandbox de Chromium y las restricciones del anfitrión. No se reinician servicios ni se modifica la red. La activación del lector de FastAPI y el arranque frío se reservan para la aceptación coordinada.

## Refinamiento consolidado del candidato

La adquisición protegida y el lector operacional se mantienen separados. En Inicio, el cliente consulta la salud independientemente de diagnósticos y otras fuentes, con intervalo de dos segundos; no amplía la vigencia de un corte. Una respuesta inválida no se convierte en normalidad. La presentación candidata admite seis tarjetas por fila en escritorio amplio, con reducción responsive y sin cambiar las métricas de origen.

El corte de regresión consolidado de diciembre de 2026 acreditó 306 pruebas dirigidas sin fallos ni omisiones; la instalación activa seguía NORMAL y las tres unidades comprobadas activas. Esta evidencia no acredita todavía la presentación nueva instalada, continuidad indefinida, arranque frío ni estados de mantenimiento. La aceptación de accesibilidad real y de ambos temas permanece pendiente.
