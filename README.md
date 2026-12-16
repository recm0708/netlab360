# NETLAB360

**Plataforma virtualizada para la automatización, observabilidad y diagnóstico de redes empresariales multisede**

## Descripción

Desarrollamos NETLAB360 para integrar tres sedes (HQ, S1 y S2) en un laboratorio virtualizado que permite estudiar encaminamiento, segmentación, automatización, observabilidad, diagnóstico inteligente y recuperación supervisada. Las intervenciones se limitan a recursos experimentales y conservan separado el plano administrativo.

## Arquitectura y tecnologías

| Componente | Función |
|---|---|
| Ubuntu, VMware y Docker | Entorno virtualizado y aislamiento de recursos |
| FRRouting y OSPF | Enrutamiento y redundancia WAN |
| VLAN y LACP | Segmentación y agregación Ethernet |
| OpenTofu y Ansible | Metadatos declarativos y reconciliación de FRR |
| Prometheus, Blackbox Exporter, Alertmanager, Grafana y NOC | Telemetría, sondas, alertas y visualización |
| Open vSwitch y Faucet | Control SDN en dominio aislado |
| HTTP HA | Selección de backend principal y alternativo |
| Python, scikit-learn, NumPy, Pandas y SciPy | Análisis experimental de telemetría e inferencia |
| Ollama y Qwen3 cuantizado | Copiloto documental local con recuperación de evidencias y abstención |
| SQLite y systemd | Persistencia, autorización, auditoría y recuperación supervisada |
| API HTTP sobre socket Unix | Consultas y actuaciones RFC con control de acceso |
| FastAPI, Uvicorn, Plotly y Swagger UI | Consola web autenticada, visualización y documentación de API |

## Estado de implementación

La versión del producto se obtiene de una fuente común en la aplicación y se presenta en los pies de acceso, consola y seguridad. El contrato HTTP mantiene su versión independiente. La revisión instalada es candidata y no constituye una publicación estable.

| Componente | Estado comprobado |
|---|---|
| Entorno, direccionamiento y red multisede | Operativo: tres sedes, cuatro WAN, nueve VLAN |
| Automatización y cumplimiento | Metadatos OpenTofu y reconciliación FRR validados |
| Observabilidad y supervisión | Prometheus, exportador, históricos y alertas consultables |
| Disponibilidad y SDN | HTTP HA, LACP y OVS/Faucet comprobados |
| Diagnóstico inteligente | Modelos históricos congelados e inferencia exploratoria de lectura |
| AIOps supervisado | RCA, Intent Assurance, RFC, watchdog y API protegida validados en su alcance original |
| Consola interactiva | FastAPI, SQLite privado, sesiones, topología SVG, vistas operacionales, históricos Plotly y Swagger integrado validados |
| Pruebas de red y calidad de servicio | Diagnósticos activos, transferencias TCP/UDP, Blackbox, SLI/SLO y observabilidad integrados y aceptados en su alcance experimental |
| Actuación supervisada | Seis ejecutores protegidos, solicitudes persistentes, autorización administrativa local y dos pilotos UDP bajo carga aceptados |
| Copiloto documental | RAG local, fundamentación, historial de sesión y abstención; sin autoridad de red |
| Identidades y administración | Seis roles, seis cuentas habilitadas con MFA, perfiles propios y administración desplegados; aceptación operacional por rol y custodia externa pendientes |
| Reconstrucción y extensiones | Recuperación autónoma acreditada en la instalación histórica y tras actualización; instalación independiente, aceptación funcional final, ampliaciones multivendor y evaluación científica adicional pendientes |

La consola utiliza HTML, CSS y JavaScript locales, apariencia clara, oscura o automática, filtros por sede, actualización configurable desde el encabezado, consultas históricas por selección y exportaciones delimitadas. El perfil propio reúne identidad, modalidad de operación y vencimiento; el acceso y la navegación mantienen autorización de servidor. La topología única conserva el inventario completo de la fuente NOC y sus observaciones originales; no se atribuye conectividad a un estado administrativo ni a la existencia de un contenedor.

Validamos Swagger, consultas GET y exportaciones mediante el navegador. Integramos posteriormente las pruebas de red, la observabilidad, el diagnóstico RCA, el copiloto y las solicitudes supervisadas. Completamos el refinamiento de presentación y el contraste incremental de las interfaces; conservamos las fuentes y páginas independientes hasta acreditar su equivalencia integral, sus dependencias y la recuperación. Actualizamos las tecnologías del proyecto conservando sus contratos y los modelos científicos congelados. La aceptación operacional por rol y los ensayos finales permanecen pendientes. Los resultados y límites específicos se documentan por componente. La [matriz de cobertura](docs/gestion/cobertura-academica-netlab360.md) registra los resultados y las brechas de validación.

## Documentación

Organizamos la documentación por componente. El [índice completo de documentación técnica](docs/README.md) organiza todos los documentos por su responsabilidad.

| Área | Referencia |
|---|---|
| Arquitectura | [Red multisede](docs/arquitectura/arquitectura-multisede-implementada.md) |
| Infraestructura | [Virtualización](docs/infraestructura/inventario-host-y-vmware.md) · [Ubuntu y SSH](docs/infraestructura/ubuntu-desktop-y-ssh.md) |
| Automatización | [Ansible](ansible/s03/README.md) · [OpenTofu](iac/s03/README.md) |
| Consola | [Aplicación y API](servicios/consola-s08/README.md) |
| Observabilidad | [Prometheus](servicios/observabilidad/README.md) · [NOC](servicios/topologia-s05/README.md) |
| Disponibilidad y SDN | [HTTP HA](docs/diseno/s05-ha-servicios-multisede.md) · [LACP](docs/diseno/s05-lacp-8023ad-multisede.md) · [SDN](docs/diseno/s05-dominio-sdn-ovs-faucet.md) |
| Diagnóstico inteligente | [Protocolo V2](docs/diseno/s06-protocolo-uniforme-v2.md) · [Evaluación](docs/diseno/s06-v2-evaluacion-cronologica-congelada.md) · [Falla HTTP](docs/diseno/s06-fault-http-hq-etiquetado-independiente.md) |
| AIOps supervisado | [Eventos](docs/diseno/s07-contrato-eventos-e-incidentes.md) · [RCA](docs/diseno/s07-contexto-y-correlacion-rca.md) · [Runbooks](docs/diseno/s07-runbooks-y-recomendaciones.md) |
| Actuación y API | [Intent Assurance y RFC](docs/diseno/s07-intent-assurance-y-rfc.md) · [Watchdog](docs/diseno/s07-intervencion-ospf-y-watchdog.md) · [API](docs/diseno/s07-api-controlada.md) |
| Validación | [Entorno, redes y observabilidad](docs/validacion/s01-s04-resultados.md) · [Disponibilidad y SDN](docs/validacion/s05-integracion-y-aceptacion.md) · [Ensayos AIOps](docs/diseno/s07-ensayos-operacionales.md) |
| Evidencias | [Catálogo general](evidencias/capturas/README.md) |
| Planificación | [Plan maestro](docs/diseno/s06-s08-plan-maestro-y-criterios.md) · [Consola interactiva](docs/diseno/s08-consola-interactiva-y-acciones.md) · [Cobertura académica](docs/gestion/cobertura-academica-netlab360.md) |

## Instalación y operación

Centralizamos los requisitos del sistema, las dependencias
y los procedimientos reproducibles en el
[directorio de operación](operacion/README.md).

El [catálogo de comandos](operacion/comandos/README.md) organiza los procedimientos por componente.

La reconstrucción integral desde un sistema limpio y
la compatibilidad con otras distribuciones Linux requieren
validación independiente.

## Comprobaciones

Desde la raíz del repositorio, con las dependencias del entorno técnico disponibles:

```bash
python3 -m unittest discover -s tests -p 'test_*.py' -v
python3 scripts/validacion/validar_capturas_unificadas.py
```

Las regresiones de software no sustituyen las comprobaciones de la infraestructura activa. No ejecutar procedimientos de intervención sin verificar el alcance y disponer de los mecanismos de recuperación correspondientes.

## Alcance y limitaciones

El laboratorio funciona dentro de una única máquina virtual. La disponibilidad lógica no acredita redundancia física ni disponibilidad continua. Los modelos de diagnóstico inteligente se evaluaron bajo un protocolo ICMP controlado; el escenario HTTP es independiente. La actuación supervisada conserva incertidumbre, autorización humana y alcance acotado, sin remediación autónoma. La consola oficial está desplegada. Acreditamos recuperación autónoma en la instalación histórica y un reinicio del invitado con las dependencias actualizadas; la instalación independiente, restauración externa y aceptación integral requieren comprobaciones separadas.

## Autoría, licencia y contribuciones

Desarrollamos este proyecto como equipo académico de NETLAB360. El material original autorizado se distribuye bajo la [licencia MIT](LICENSE); las dependencias y los recursos de terceros conservan sus licencias respectivas.

**Copyright © 2026 Rubén Enrique Cañizares Miranda.**

Para contribuir, consultar las [convenciones del proyecto](.github/CONTRIBUTING.md), la [política de seguridad](SECURITY.md) y los [datos de citación](CITATION.cff). Los datos privados, credenciales y estados operativos quedan fuera del repositorio.
