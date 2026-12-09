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

Presentamos consultas manuales, fragmentos documentales y referencias. Conservamos el tema seleccionado, los controles comunes y el formato horario de la consola. No almacenamos conversaciones de forma persistente ni ejecutamos consultas generativas periódicas. Conservamos únicamente la última respuesta documental válida por sesión en memoria RAM durante un máximo de cinco minutos. Limitamos la retención global a 32 intercambios y eliminamos el resultado temporal al cerrar sesión o seleccionar una nueva consulta.

## Orientación y recuperación

Incorporamos orientación determinista sobre la identidad, las capacidades y las restricciones de Copilot RAG. Diferenciamos esta información de las respuestas fundamentadas y no le atribuimos referencias documentales.

Ampliamos la recuperación mediante equivalencias técnicas explícitas, conservando mayor peso para los términos originales de la consulta. Priorizamos fragmentos que contienen los valores concretos solicitados, sin delegar al modelo la autorización de acciones.

La orientación no requiere inferencia generativa. Mantenemos las restricciones de seguridad antes de clasificar las consultas. No habilitamos todavía generación general de texto libre ni acceso a Internet.

## Evaluación y limitaciones

Contrastamos los resultados de la evaluación original y la política reforzada. La modalidad extractiva limita la generación de afirmaciones nuevas, pero no garantiza pertinencia universal. El bloqueo de patrones explícitos no constituye una defensa completa frente a todas las formas de inyección.

La evaluación operacional y la aceptación del proveedor instalado requieren comprobaciones adicionales.
