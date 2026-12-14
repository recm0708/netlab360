# Convenciones de contribución de NETLAB360

## Documentación

Cada documento técnico describe un asunto concreto mediante un título H1 único y descriptivo, seguido de secciones de nivel H2/H3. Utilizar **Descripción**, **Arquitectura o implementación**, **Validación**, **Limitaciones** y **Documentación relacionada** cuando sean pertinentes. Los títulos, índices y textos visibles del producto identifican el asunto técnico sin sufijos de fase ni referencias al orden académico. Conservamos los identificadores funcionales, rutas, contratos y catálogos históricos; la planificación se registra en los espacios de gestión correspondientes. Los ADR conservan su identificador.

La documentación vigente describe el sistema y sus resultados. Las instrucciones de continuidad de conversaciones, estimaciones intermedias y bitácoras administrativas de desarrollo no pertenecen a ella. Los registros históricos útiles se identifican como tales y se conservan sin alterar los datos originales. Los catálogos gráficos contienen la lista de imágenes y su alcance.

### Alcance y voz editorial

Redactamos como equipo académico, en primera persona del plural para nuestras decisiones, implementaciones y resultados (por ejemplo, «implementamos», «comprobamos» y «observamos»). Utilizamos la voz técnica impersonal para describir contratos, condiciones, requisitos y procedimientos. Diferenciamos los resultados comprobados, las limitaciones y el trabajo previsto. No atribuimos pruebas ni capacidades que no hayamos validado.

Conservamos el nombre `README.md` en cada directorio que necesita una introducción propia. La ruta identifica su ámbito y el H1 identifica el componente. El README raíz presenta el proyecto; el de docs indexa la documentación; los de servicios, topologías, IaC y Ansible describen sus propios componentes; los de evidencias catalogan exclusivamente las imágenes de su ámbito. No copiamos descripciones ni resultados ajenos al directorio. Los catálogos utilizan Descripción, Capturas disponibles y Uso académico; los documentos técnicos utilizan las secciones pertinentes según su función, sin rellenar secciones vacías.

## Nomenclatura

| Tipo | Convención |
|---|---|
| Markdown técnico | minúsculas ASCII y palabras separadas por guiones; prefijo sNN cuando corresponde |
| Módulos Python | snake_case; identificador válido de Python; conservar `__init__.py` para inicializar paquetes |
| Pruebas Python | test_sNN_componente.py o test_transversal_componente.py para comprobaciones transversales |
| Ejecutables Bash | minúsculas ASCII separadas por guiones; prefijo de fase cuando corresponde |
| Configuración y datos | nombre descriptivo estable, según formato y consumidor |
| Evidencia PNG | SNN_FNN_Descripcion_Tecnica.png |
| Archivos institucionales | nombres reconocidos por GitHub y el ecosistema (README.md, LICENSE, CITATION.cff, SECURITY.md, etc.) |

Los archivos de herramientas con nombres convencionales, las rutas de systemd, las interfaces de importación, los recursos de runtime y las referencias fijadas a revisiones históricas requieren un análisis de compatibilidad antes de modificarse. Los identificadores históricos B1–B4, versiones de ensayos y nombres de registros originales se conservan cuando identifican procedimientos o procedencia experimental. Los archivos .yml y .yaml son válidos según su consumidor; las unidades .service, plantillas .j2, configuraciones .conf, main.tf y nombres reservados conservan su contrato. No renombrar indiscriminadamente por extensión. Las referencias a revisiones históricas permanecen vinculadas a la revisión original.

## Código y pruebas

Documentamos el propósito del archivo, los contratos de entrada/salida, las decisiones relevantes y los límites de seguridad. En Python preferimos docstrings de módulos, clases y funciones cuando aportan información; en Bash explicamos precondiciones, etapas y limpieza; en YAML, HCL, FRR, systemd, Jinja y HTML usamos comentarios compatibles con cada sintaxis. Explicamos bloques no triviales, casos límite y motivos, no cada instrucción evidente. Conservamos shebangs, directivas, delimitadores y los contratos del consumidor.

No añadimos comentarios a JSON, JSONL, PNG, registros originales, archivos de citación o licencia, estados generados ni formatos que no los admiten o cuya identidad debe preservarse. No alteramos corpus congelados, configuraciones históricas ni copias privilegiadas instaladas para aplicar cambios cosméticos. Los cambios de comentarios en código protegido requieren revisión y comprobación de la equivalencia funcional antes de desplegar otra versión.

La autoría académica corresponde al equipo. Centralizamos el aviso de derechos en [LICENSE](../LICENSE) y en el README raíz; los archivos originales de código pueden incluir `SPDX-License-Identifier: MIT` y el aviso de copyright con sintaxis válida. No repetimos la licencia en cada documento ni sustituimos avisos de terceros.

Al cambiar nombres o rutas, actualizar referencias Markdown, importaciones, rutas declarativas, scripts, workflows y pruebas dependientes en la misma integración. Verificar sintaxis, regresión, enlaces y ausencia de secretos. Las pruebas offline no sustituyen las comprobaciones de red activa.

### Cobertura de comentarios y revisión editorial permanente

Aplicamos estas reglas a todos los archivos propios, existentes y futuros, incluidos código, scripts, pruebas, configuración, plantillas y documentación. Redactamos las explicaciones en español técnico, desde la perspectiva del equipo al describir decisiones y resultados. Conservamos el infinitivo para procedimientos y la voz impersonal para contratos, condiciones y definiciones. No atribuimos capacidades o comprobaciones inexistentes.

Cada archivo de código debe identificar su propósito y explicar los bloques funcionales no triviales. Los comentarios describen **qué hace el bloque, por qué existe y qué condición o límite preserva**. Un encabezado aislado no basta en un archivo extenso. Evitamos repetir instrucciones evidentes, comentarios desactualizados, relleno por cuotas o referencias conversacionales. Actualizamos los comentarios cuando cambia la lógica.

| Formato | Bloques que documentamos |
|---|---|
| Python | Módulos, clases, contratos de funciones, procesamiento, validaciones, excepciones, concurrencia y limpieza. |
| JavaScript y TypeScript | Inicialización, eventos, consultas, transformación, renderizado, estados, identidad y errores. |
| Java, C y otros lenguajes incorporados | Clases, interfaces, métodos, responsabilidades, contratos, recursos y casos límite, con su sintaxis propia. |
| CSS | Tokens de tema, grupos de selectores, componentes, estados, accesibilidad y media queries. |
| HTML y XML | Estructura funcional, navegación, formularios, paneles y regiones de datos, sin insertar comentarios en atributos o contenidos sensibles. |
| Bash y PowerShell | Precondiciones, preparación, etapas, intervención, verificación, rollback y limpieza, sin alterar heredocs ni directivas. |
| Pruebas y fixtures | Preparación, casos normales y negativos, propósito de cada grupo de pruebas, entradas sintéticas, resultado esperado y limpieza. |
| YAML, HCL, systemd, FRR y plantillas | Bloques declarativos, dependencias, restricciones y parámetros no evidentes, utilizando comentarios admitidos por el consumidor. |
| Markdown y TXT documentales | Título, alcance, estructura, redacción propia, validación y límites cuando correspondan. |

Revisamos por ruta y responsabilidad, no solo por extensión o cantidad de comentarios. En archivos triviales basta una explicación pertinente; los archivos vacíos requeridos por el ecosistema, JSON y otros formatos sin comentarios, licencias, dependencias, datos generados, fuentes de terceros y registros originales conservan su formato. No editamos evidencias ni copias operativas protegidas por motivos de estilo. En recursos cuyo contenido se verifica por identidad, coordinamos el cambio de fuente y consumidores, las pruebas y el despliegue en una integración independiente. Los corpus y referencias fijados a revisiones históricas no se regeneran por una corrección editorial.

Antes de fusionar, revisamos la documentación y los comentarios de todos los archivos nuevos o modificados. El [auditor de comentarios](../scripts/validacion/auditar_comentarios.py) inventaría bloques Python y señales de cobertura en otros formatos; sus candidatos requieren lectura del código. No interpretamos una coincidencia léxica como una prueba de calidad semántica. Registramos las excepciones justificadas en el PR y ejecutamos la regresión correspondiente. La política se aplica también al mantenimiento de issues, PR y milestones, conservando estados, criterios y resultados históricos.

## Gestión de cambios

Mantenemos ramas de trabajo acotadas, historial ordinario y commits descriptivos. Cada PR, abierto o cerrado, debe disponer de al menos una etiqueta temática y un responsable (assignee). Asignamos las etiquetas de fase que describen su alcance real; un PR de gestión general puede no tener fase. El milestone es condicional: lo asignamos únicamente cuando existe un hito de aceptación inequívoco, incluso si el cambio afecta varias fases. Si no existe tal hito, dejamos el campo vacío y conservamos la trazabilidad mediante etiquetas, descripción e issues relacionadas. Antes de fusionar verificamos estos criterios y la CI aplicable; no modificamos estados ni criterios históricos para completar metadatos. No incluir estados privados, credenciales, material ajeno ni copias temporales. Consultar [convenciones de GitHub](../docs/gestion/convenciones-issues-etiquetas.md) y [política de seguridad](../SECURITY.md).

### Validación desde la creación

Utilizamos los formularios de issues y la plantilla de PR también como referencia para creación mediante CLI o API. La guarda de cierre revisa la estructura y los metadatos, sin asignar categorías por inferencia. La pertinencia de etiquetas y la calidad de las explicaciones se comprueban en revisión técnica. Reutilizamos las convenciones por formato, el auditor de comentarios y las pruebas transversales de documentación y nomenclatura; no creamos comentarios inválidos ni archivos vacíos de ejemplo para cada extensión. Los archivos de control de GitHub se tratan como configuración funcional.

### Voz del equipo en los registros de GitHub

Redactamos los títulos, las descripciones y los comentarios propios de issues y pull requests, abiertos o cerrados, con la misma voz académica y técnica que utilizamos en los documentos Markdown. Empleamos la primera persona del plural para nuestras decisiones, actividades y resultados; mantenemos el infinitivo en tareas pendientes y la voz impersonal en contratos y requisitos. Evitamos referencias conversacionales o atribuciones al equipo como tercero. Conservamos el término usuario cuando designa una identidad o un perfil de la aplicación. Las correcciones editoriales preservan las casillas, estados, cifras, fechas, referencias y resultados originales, sin modificar comentarios ajenos, citas literales ni evidencias. Revisamos primero los cambios posteriores a la última conciliación y no reescribimos textos que ya cumplen la convención.

### Explicación obligatoria de fragmentos de código

Documentamos el propósito de cada fuente propia y sus bloques funcionales, incluidas clases, funciones, condiciones, ciclos, consultas, transformaciones, validaciones, excepciones, configuración, estilos y procedimientos de retorno. Explicamos individualmente las instrucciones cuyo efecto no sea evidente y agrupamos las operaciones simples que comparten una responsabilidad. Utilizamos comentarios válidos para el formato, español técnico y voz del equipo. No añadimos comentarios redundantes, separadores sin contenido, marcadores pendientes ni explicaciones que contradigan el código.

El auditor existente inventaría las fuentes y documentos actuales, los formatos excluidos y los bloques candidatos a revisión. En cada PR, la CI exige señales de propósito en las fuentes modificadas y rechaza los bloques Python extensos nuevos o modificados sin comentarios o docstrings pertinentes. Los bloques heredados sin cambios se conservan como candidatos explícitos, no como aprobaciones. En los demás lenguajes las señales léxicas apoyan la revisión por bloque, sin sustituir parsers ni lectura semántica. La aceptación requiere corregir o justificar cada hallazgo aplicable, incluidos los actuales. No alteramos registros originales, dependencias fijadas, archivos generados ni formatos que no admiten comentarios; los documentos TXT se explican mediante su propio texto. Las excepciones se determinan por contrato y procedencia, no por conveniencia. La guarda documental no autoriza una fusión sin revisión técnica.

## Presentación operacional transversal

En las vistas actuales y nuevas, incluidas acceso, formularios, diálogos y diagnóstico técnico, reutilizamos los componentes de estado, tablas, controles y ayudas contextuales. Presentamos datos vigentes con procedencia y alcance accesibles; nunca sustituimos ausencia de evidencia por una medición favorable. Los textos visibles son concisos y profesionales. Reservamos las explicaciones ampliadas para controles de ayuda bajo demanda, sin ocultar advertencias necesarias de seguridad, impacto, vigencia o errores. Verificamos contraste claro/oscuro, teclado, táctil, foco, permisos del servidor, formato numérico/temporal, actualización y conservación del desplazamiento. Las consultas automáticas no acreditan actividad del usuario. Antes de aceptar una vista nueva o modificada comprobamos estos criterios y sus regresiones aplicables.

Mantenemos los colores semánticos como tokens de tema; no sustituimos etiquetas por color. Antes de publicar cambios cromáticos, ejecutamos `python3 -B scripts/validacion/auditar_paleta_ui.py --output /ruta/privada/paleta.json` y las pruebas de presentación. Conservamos 7:1 para los pares de texto del contrato y 3:1 para los indicadores y controles contrastados. Revisamos los colores calculados, gradientes, gráficas, foco y estados interactivos en navegador; una auditoría de tokens no equivale a conformidad WCAG integral. Las herramientas de accesibilidad adicionales se fijan por versión y procedencia y se ejecutan localmente sin exponer credenciales.
