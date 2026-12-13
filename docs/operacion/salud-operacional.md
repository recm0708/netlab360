# Salud operacional de la red

## Alcance

Consolidamos observaciones vigentes de HQ, S1, S2 y el dominio SDN independiente. El catálogo contiene cuatro enlaces WAN, ocho extremos OSPF, nueve gateways VLAN y cuatro pruebas SDN de alcance fijo. Una respuesta ICMP a un gateway no certifica todos los servicios ni todas las ACL. Una ausencia esperada de respuesta SDN se interpreta junto con la conectividad positiva, el controlador y los puertos observados.

## Adquisición y contratos

El piloto de adquisición verifica el registro protegido de identidades FRR y consulta exclusivamente destinos del inventario. El publicador combina estas observaciones con HA, LACP y las cinco sondas reales de Blackbox. La salud global es una evaluación del alcance medido, no una garantía de ausencia de incidentes. Conservamos separados el estado de proceso de systemd, la salud funcional y los indicadores históricos de disponibilidad. Una fuente ausente o caducada nunca se convierte en normalidad. Los procesos periódicos en espera no se interpretan como fallas.

El publicador administrativo candidato usa una copia root no modificable por la aplicación ni por el operador. Genera un corte atómico de lectura para el grupo de la consola, ligado al identificador de arranque y a la vigencia de sus fuentes. La API pública proyecta únicamente estado, esquema y fecha del corte; la API de detalle exige autorización de red. El endpoint de salud de FastAPI conserva su contrato anterior. Ninguna de estas rutas ejecuta adquisición ni intervenciones.

## Operación y aceptación

Probamos primero la adquisición en la instalación existente sin activar el temporizador. Las unidades systemd y la regla tmpfiles son candidatas; su instalación permanente y orden de inicio requieren conciliación con la recuperación autónoma. No habilitamos autoinicio ni alteramos la política sudo en esta intervención. El piloto con espera de diez segundos publicó cuatro cortes normales, pero solo 31 de 61 muestras fueron vigentes. Optimizamos las pruebas ICMP de alcance fijo (dos paquetes espaciados 200 ms, espera de un segundo y concurrencia máxima de tres en VLAN o dos en SDN) y proponemos tres segundos de espera entre ciclos. Conservamos las ventanas de vigencia; exigimos contrastar la continuidad y coste antes de instalar permanentemente. Los estados de mantenimiento y recuperación requieren fuentes autorizadas adicionales antes de usarse. Las publicaciones reales de inferencia, RCA e Intent, el estado funcional de proveedores y el tablero/login se integran en los incrementos siguientes.

## Continuidad del desarrollo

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
