# Copiloto documental generativo

Integramos un copiloto documental que combina recuperación léxica y selección generativa de fragmentos verificables. Utilizamos Ollama y Qwen3-4B-Instruct-2507 cuantizado en Q4_K_M mediante procesamiento local en CPU.

## Fundamentación documental

Conservamos un corpus autorizado de once referencias. Contrastamos su contenido y procedencia antes de incorporarlo al proveedor. El índice histórico de recomendaciones permanece independiente.

El modelo selecciona fragmentos pertinentes mediante una respuesta estructurada. Construimos el resultado utilizando únicamente los extractos autorizados. Volvemos a verificar su identidad y contenido antes de presentarlos.

Diferenciamos respuestas fundamentadas, abstenciones, bloqueos y respuestas inválidas. La información documental no demuestra el estado operacional actual ni confirma causas raíz.

## Aislamiento y autorización

Separamos el proveedor generativo mediante un usuario de sistema dedicado, un espacio de red privado y un socket Unix protegido. Limitamos el procesamiento a tres CPU equivalentes, cinco GiB de memoria y una consulta simultánea.

La interfaz exige una sesión válida y verificación de origen y CSRF. Volvemos a comprobar la identidad antes de devolver el resultado. El modelo no dispone de ejecutores, credenciales, permisos de aprobación ni acceso directo a la infraestructura.

## Presentación

Presentamos consultas manuales, fragmentos documentales y referencias. Conservamos el tema seleccionado, los controles comunes y el formato horario de la consola. No almacenamos conversaciones de forma persistente ni ejecutamos consultas generativas periódicas. Conservamos hasta doce intercambios válidos (documentales, generales y de orientación) por sesión en memoria RAM durante cinco minutos desde la última respuesta retenida. Limitamos la retención global a 32 sesiones. Eliminamos el historial al cerrar sesión o seleccionar una nueva consulta; no retenemos consultas bloqueadas, abstenciones ni resultados inválidos. El navegador recupera el historial autenticado mediante la ruta de continuidad, sin almacenamiento persistente.

## Orientación y recuperación

Incorporamos orientación determinista sobre la identidad, las capacidades y las restricciones de Copilot RAG. Diferenciamos esta información de las respuestas fundamentadas y no le atribuimos referencias documentales.

Ampliamos la recuperación mediante equivalencias técnicas explícitas, conservando mayor peso para los términos originales de la consulta. Priorizamos fragmentos que contienen los valores concretos solicitados, sin delegar al modelo la autorización de acciones.

La orientación no requiere inferencia generativa. Mantenemos las restricciones de seguridad antes de clasificar las consultas. Para preguntas directas reconocidas sobre el perfil documental de costos OSPF, la consola selecciona de forma determinista el fragmento autorizado que contiene los costos principal y de respaldo, comprueba su procedencia y lo incorpora al historial con sus referencias. Identificamos que no se utilizó el modelo en este caso. No inferimos valores operacionales vigentes ni aplicamos esta selección a preguntas generales o ambiguas.

## Conocimiento técnico general

Habilitamos una modalidad explícita mediante el prefijo `Consulta general:`. En esta modalidad utilizamos el conocimiento aprendido por Qwen3 sin enviar el corpus documental, telemetría, herramientas ni credenciales. Conservamos el transporte local, las restricciones de recursos, la política de consultas y la separación de privilegios.

Limitamos la generación general a 384 tokens y 1800 caracteres. Validamos el esquema, los límites y la ausencia de autoridad y referencias documentales; no podemos demostrar automáticamente la exactitud semántica del texto generado. Presentamos una advertencia visible. El historial temporal distingue las modalidades y no convierte las respuestas generales en evidencia. Las preguntas de seguimiento mediante «Continuar:» o «¿Y …?» reutilizan únicamente la pregunta técnica efectiva anterior, nunca la respuesta generada; aplicamos las políticas a la consulta original y a la consulta efectiva, conservamos la modalidad precedente y limitamos el total a 300 caracteres. No implementamos memoria semántica general ni un historial persistente. Las respuestas documentales mantienen el contrato extractivo. No habilitamos Internet ni acciones de red.

## Evaluación y limitaciones

Contrastamos los resultados de la evaluación original y la política reforzada. La modalidad extractiva limita la generación de afirmaciones nuevas, pero no garantiza pertinencia universal. El bloqueo de patrones explícitos no constituye una defensa completa frente a todas las formas de inyección.

Evaluamos ambos perfiles autenticados, el historial temporal y las consultas documentales y generales. En la evaluación histórica, el asistente recuperó los intervalos experimentales de inferencia y el retardo aplicado, pero omitió parte de las métricas y limitaciones de detección. Recuperó la conmutación WAN documentada y los costos del inventario candidato, sin atribuirles vigencia actual. Se abstuvo ante una solicitud de estado actual y causa raíz. Estos casos acreditan la fidelidad de los extractos y la separación de autoridad dentro del alcance evaluado, no la completitud universal de las respuestas.

## Reproducción y comprobaciones operacionales

Conservamos los verificadores reutilizables `scripts/s08/verificar_modelo_rag.py` y `scripts/s08/comparar_systemd_rag.py` derivados de las comprobaciones de instalación. El primero resuelve la etiqueta V2 autorizada dentro de `blobs`, verifica la identidad criptográfica completa del modelo y las referencias de sus descriptores de distribución. El segundo conserva la comparación de configuración y normaliza exclusivamente los campos dinámicos de ejecución observados; contrastamos adicionalmente los archivos fuente de las unidades.

En el árbol privado del proveedor instalamos los marcadores `scripts/__init__.py` y `scripts/s08/__init__.py` con propietario `root:root`, modo 0644, y contenido `"""Marcador de paquete del release operacional NETLAB360."""` seguido de un salto de línea. Conservamos directorios 0755 y verificamos las importaciones aisladas con el usuario del servicio. No copiamos los pesos ni las evidencias al repositorio. El modelo, el motor, el corpus y las unidades permanecen independientes de la consola.

Preparamos el árbol de instalación mediante `scripts/s08/preparar_release_rag.py`, ejecutado sin privilegios y con una revisión Git completa, directorios locales del motor y modelo autorizados y un destino nuevo fuera del repositorio. El procedimiento comprueba el contenido del motor, valida el modelo antes y después de copiarlo, reconstruye el proveedor con sus marcadores de paquete, incorpora las dos unidades y la configuración de identidad del modelo. No descarga artefactos, crea usuarios de sistema, instala archivos en rutas operacionales ni inicia servicios. Conservamos los artefactos fuera del repositorio.

Por ejemplo, ejecutamos `python3 scripts/s08/preparar_release_rag.py --repo RUTA_REPOSITORIO --revision REVISION_COMPLETA --motor RUTA_MOTOR --models RUTA_MODELOS --destino DESTINO_NUEVO`. La prueba del árbol preparado no sustituye el aprovisionamiento integral en una VM limpia. Para la instalación efectiva quedan por comprobar las identidades de servicio, los propietarios y permisos operacionales, la ubicación de los archivos, la activación protegida del socket, la integración de consola y la recuperación de servicios tras el arranque. Mantenemos esas comprobaciones diferenciadas de la reconstrucción sin conexión.
