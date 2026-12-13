# Recuperación integral de NETLAB360

## Propósito

Recuperamos instalaciones existentes conservando sus
contenedores, identidades protegidas y datos persistentes.
Diferenciamos esta operación de la instalación independiente.

## Secuencia operacional

1. Verificamos la identidad del host, gestión administrativa,
   contenedores, marcadores y autorización protegida.
2. Custodiamos los marcadores originales y reutilizamos los routers.
3. Recuperamos WAN, OSPF, LAN y VLAN.
4. Iniciamos observabilidad base y servicios HTTP HA.
5. Recuperamos LACP, SDN y enlaces efímeros.
6. Contrastamos las identidades protegidas de los routers.
7. Recuperamos sondas, alertas, diagnóstico y proveedores.
8. Validamos la disponibilidad de la consola.

## Persistencia y seguridad

Preparamos definiciones persistentes desde las unidades
efectivas, conservando sus cuentas, restricciones y capacidades.

Las plantillas systemd se verifican mediante su definición
efectiva, sin instanciar servicios innecesariamente.

Preservamos la retención configurada de Prometheus,
bases SQLite, identidades, corpus documental y modelos.

Los registros de configuración particulares de cada
instalación y los respaldos permanecen fuera del repositorio.

Rechazamos recursos ajenos, identidades incompatibles
y estados parciales no reconocidos.

No iniciamos actuaciones RFC automáticamente ni repetimos
operaciones parciales de manera indiscriminada.

## Comprobación no mutadora

El módulo recuperacion_guiada permite contrastar una referencia
operacional mediante --check y comprobar la disponibilidad de
los servicios mediante --check-services.

La comprobación de sondas exige las cinco identidades previstas
y muestras recientes de Prometheus.

La salud pública de FastAPI no constituye una afirmación
sobre la salud integral de la infraestructura.

## Recuperación guiada

El modo de aplicación requiere autorización administrativa
persistente, confirmación explícita de salvaguarda, un nuevo
arranque y comprobación de las unidades instaladas.

Este modo depende de una sesión administrativa autorizada.
No concedemos acceso sudo general sin contraseña.

## Arranque autónomo protegido

Preparamos una modalidad administrativa separada de la ejecución guiada.
La unidad candidata depende de la red de gestión, Docker y Open vSwitch.
El código y el estado de recuperación residen en una copia administrativa,
con verificación de propiedad, rutas, revisión e integridad de archivos.

Los constructores conservan sus guardas de operador fuera de esa copia.
Publicamos los marcadores reconstruidos con la identidad del operador,
comprobando sus valores previos antes de sustituirlos. No escribimos en
el directorio del operador con privilegios de root. Rechazamos operaciones
RFC pendientes, diarios no resueltos y recursos incompatibles; no hay
reintentos automáticos de una reconstrucción parcial.

El modo candidato requiere autorización administrativa y salvaguarda
vigentes. La instalación, el contraste de las unidades derivadas, la
prueba en frío y la conciliación del siguiente arranque son independientes.
No ampliamos la política sudo ni almacenamos contraseñas administrativas.

## Validación y aceptación

Ejecutamos las regresiones desde la raíz del repositorio.

Cuando utilizamos lanzadores externos de evidencias,
incorporamos explícitamente la raíz mediante PYTHONPATH.

La existencia de código, definiciones persistentes y pruebas
aisladas no acredita por sí misma una recuperación real.

Quedan sujetas a validación independiente la instalación
protegida, recuperación en frío, arranque desatendido,
instalación desde cero y aceptación funcional integral.


## Documentación relacionada

- [Instalación y operación de NETLAB360](../../operacion/README.md).
- [Convenciones de contribución](../../.github/CONTRIBUTING.md).
- [Reglas de aceptación de GitHub](../gestion/reglas-aceptacion-github.md).
