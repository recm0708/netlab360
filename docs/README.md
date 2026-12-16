# Índice de documentación técnica de NETLAB360

Organizamos la documentación vigente por responsabilidad. Cada documento describe su alcance, implementación, resultados y limitaciones pertinentes. Conservamos los catálogos de capturas y los registros experimentales separados. Este índice no reemplaza los README específicos de cada componente.

## Arquitectura

- [Arquitectura multisede implementada](arquitectura/arquitectura-multisede-implementada.md)

## Decisiones arquitectónicas

- [ADR 001 entorno virtualizacion](decisiones/adr-001-entorno-virtualizacion.md)
- [ADR 002 direccion administrativa](decisiones/adr-002-direccion-administrativa.md)
- [ADR 003 aislamiento redes](decisiones/adr-003-aislamiento-redes.md)

## Infraestructura

- [Inventario host y vmware](infraestructura/inventario-host-y-vmware.md)
- [Ubuntu desktop y ssh](infraestructura/ubuntu-desktop-y-ssh.md)

## Diseño técnico

- [Dominio SDN con Open vSwitch y Faucet](diseno/s05-dominio-sdn-ovs-faucet.md)
- [Diseño de disponibilidad HTTP](diseno/s05-ha-servicios-multisede.md)
- [Diseño de agregación LACP](diseno/s05-lacp-8023ad-multisede.md)
- [Adquisición observacional de telemetría](diseno/s06-adquisicion-observacional.md)
- [Auditoría de muestreo ICMP del corpus histórico](diseno/s06-auditoria-muestreo-protocolo-historico.md)
- [Auditoría preventiva del cliente HQ](diseno/s06-auditoria-preintervencion.md)
- [Auditoría de preparación prospectiva del corpus histórico](diseno/s06-auditoria-readiness-prospectiva.md)
- [Línea base no supervisada y regla P95](diseno/s06-baseline-ml-no-supervisado.md)
- [Escenarios experimentales y etiquetado verificable](diseno/s06-escenarios-y-etiquetado.md)
- [Estados de incertidumbre IA y observación LACP/SDN](diseno/s06-estados-ia-y-observacion-lacp-sdn.md)
- [Evaluación binaria exploratoria por sesiones](diseno/s06-evaluacion-binaria-holdout.md)
- [Intervención controlada y watchdog del cliente HQ](diseno/s06-experimentos-hq-reales-y-watchdog.md)
- [Falla HTTP HQ y etiquetado independiente](diseno/s06-fault-http-hq-etiquetado-independiente.md)
- [Guardia privilegiada y temporizador sin mutación](diseno/s06-guardia-root-y-watchdog-noop.md)
- [Inferencia histórica y API de solo lectura](diseno/s06-inferencia-hq-replay-readonly.md)
- [Adquisición experimental multisesión en HQ](diseno/s06-lotes-multisesion-hq.md)
- [Mediciones activas de rendimiento](diseno/s06-mediciones-rendimiento.md)
- [Normalización y calidad de datos de telemetría](diseno/s06-normalizacion-y-calidad.md)
- [Panel de diagnóstico IA en el NOC](diseno/s06-panel-ia-noc-readonly.md)
- [Prerregistro y congelación del estudio histórico](diseno/s06-preregistro-futuro-modelos-congelados.md)
- [Protocolo experimental uniforme V2](diseno/s06-protocolo-uniforme-v2.md)
- [Recuperación de veth aislada ante pérdida del controlador](diseno/s06-recuperacion-veth-aislada.md)
- [Restauración de qdisc en namespace aislado](diseno/s06-restauracion-aislada.md)
- [Simulación de seguridad y restauración](diseno/s06-rollback-simulacion.md)
- [Plan maestro y criterios de aceptación](diseno/s06-s08-plan-maestro-y-criterios.md)
- [Telemetría reciente e inferencia exploratoria](diseno/s06-telemetria-reciente-inferencia-hq.md)
- [Deriva descriptiva y oportunidad de detección V2](diseno/s06-v2-deriva-deteccion-y-limitaciones-finales.md)
- [Evaluación cronológica V2 con modelos congelados](diseno/s06-v2-evaluacion-cronologica-congelada.md)
- [Entrenamiento y congelación de modelos V2](diseno/s06-v2-train-freeze-modelos.md)
- [Ventanas normales con etiquetado independiente](diseno/s06-ventanas-normales-verificadas.md)
- [Temporizador independiente y requisitos de rollback](diseno/s06-watchdog-rollback-gates.md)
- [API local controlada v1](diseno/s07-api-controlada.md)
- [Contexto topológico y correlación RCA](diseno/s07-contexto-y-correlacion-rca.md)
- [Contrato de eventos e incidentes multisede](diseno/s07-contrato-eventos-e-incidentes.md)
- [Ensayos operacionales y escenarios compuestos](diseno/s07-ensayos-operacionales.md)
- [Intent Assurance y autorización RFC](diseno/s07-intent-assurance-y-rfc.md)
- [Intervención OSPF y recuperación independiente](diseno/s07-intervencion-ospf-y-watchdog.md)
- [Preflight privilegiado del orquestador](diseno/s07-preflight-orquestador.md)
- [Runbooks y recomendaciones](diseno/s07-runbooks-y-recomendaciones.md)
- [Consola interactiva y acciones](diseno/s08-consola-interactiva-y-acciones.md)
- [Identidades, autenticación y perfiles](diseno/s08-identidades-y-autenticacion.md)
- [Archivado definitivo de identidades](diseno/s08-archivado-identidades.md)

- [Adquisición continua de sondas](diseno/s08-adquisicion-continua.md)
- [Entrega y registro de alertas](diseno/s08-alertas-operacionales.md)
- [Broker local de diagnóstico y transferencias](diseno/s08-broker-local-diagnostico.md)
- [Consulta del registro de notificaciones](diseno/s08-consulta-notificaciones.md)
- [Contrato y persistencia de trabajos de diagnóstico](diseno/s08-contrato-trabajos.md)
- [Copiloto documental generativo](diseno/s08-copiloto-rag.md)
- [Diagnóstico operacional y correlación de evidencias](diseno/s08-diagnostico-rca-integrado.md)
- [Ejecución manual de diagnóstico](diseno/s08-ejecucion-manual-diagnostico.md)
- [Convención numérica de presentación](diseno/s08-formato-numerico.md)
- [Acceso nativo de lectura a Grafana](diseno/s08-grafana-acceso-lector.md)
- [Ejecución de paneles Grafana](diseno/s08-grafana-ejecucion-paneles.md)
- [Grafana especializado](diseno/s08-grafana-especializado.md)
- [Integración de incidentes, AIOps e Intent Assurance](diseno/s08-incidentes-aiops-intent.md)
- [Integración HTTP de trabajos de diagnóstico](diseno/s08-integracion-http-trabajos.md)
- [Progreso nativo y cancelación de iPerf3](diseno/s08-iperf-activo.md)
- [Contratos temporales de observabilidad y rendimiento](diseno/s08-metricas-temporales.md)
- [Observabilidad integrada](diseno/s08-observabilidad-integrada.md)
- [Solicitudes de intervención supervisada](diseno/s08-rfc-supervisadas.md)
- [Sondas de servicio y presupuesto de errores](diseno/s08-sondas-y-presupuesto.md)
- [Transferencias de rendimiento por tiempo y volumen](diseno/s08-transferencias-rendimiento.md)

## Operación

- [Recuperación integral de NETLAB360](operacion/recuperacion-integral.md)
- [Resiliencia supervisada y recuperación](operacion/resiliencia-supervisada.md)
- [Centro de notificaciones operacionales](operacion/centro-notificaciones.md)
- [Salud operacional de la red](operacion/salud-operacional.md)

## Validación

- [Validación técnica de entorno, red y observabilidad](validacion/s01-s04-resultados.md)
- [Validación técnica de disponibilidad y SDN](validacion/s05-integracion-y-aceptacion.md)

## Evidencias técnicas

- [Evidencia GitOps y CI](evidencias/s03-gitops-ci-regresion.md)

## Gestión del proyecto

- [Cobertura académica y criterios de aceptación de NETLAB360](gestion/cobertura-academica-netlab360.md)
- [Convenciones de issues, pull requests y metadatos de GitHub](gestion/convenciones-issues-etiquetas.md)
- [Gestión y aceptación de hitos](gestion/gestion-milestones-s01-s08.md)
- [Acta de aceptación técnica](gestion/s05-acta-aceptacion-tecnica.md)

- [Reglas de aceptación y metadatos de GitHub](gestion/reglas-aceptacion-github.md)

## Catálogos y componentes

- [Evidencias gráficas](../evidencias/capturas/README.md)
- [Topología de referencia](../topologias/b2-frr/README.md)
- [Topología multisede](../topologias/s02-frr/README.md)
- [Ansible](../ansible/s03/README.md)
- [OpenTofu](../iac/s03/README.md)
- [Observabilidad](../servicios/observabilidad/README.md)
- [NOC de observabilidad](../servicios/noc-s04/README.md)
- [NOC topológico](../servicios/topologia-s05/README.md)
- [NOC histórico](../servicios/noc-historico/README.md)
