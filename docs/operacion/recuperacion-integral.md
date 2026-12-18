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

Disponemos de una modalidad administrativa separada de la ejecución guiada.
La unidad netlab360-recovery-autonomous.service depende de la red de
gestión, Docker y Open vSwitch.
El código y el estado de recuperación residen en una copia administrativa,
con verificación de propiedad, rutas, revisión e integridad de archivos.

Los constructores conservan sus guardas de operador fuera de esa copia.
Publicamos los marcadores reconstruidos con la identidad del operador,
comprobando sus valores previos antes de sustituirlos. No escribimos en
el directorio del operador con privilegios de root. Rechazamos operaciones
RFC pendientes, diarios no resueltos y recursos incompatibles; no hay
reintentos automáticos de una reconstrucción parcial.

El modo autónomo requiere autorización administrativa y salvaguarda
vigentes. Contrastamos las unidades derivadas y la copia protegida antes
de habilitar el arranque. No ampliamos la política sudo ni almacenamos
contraseñas administrativas.

La consulta administrativa de solo lectura utiliza:

```bash
sudo /usr/bin/python3 -I -B /var/lib/netlab360/s08-recovery/autonomous/source/operacion/recuperacion_autonoma.py --check
```

No iniciamos manualmente la unidad autónoma sobre una red activa.
Después de cambios de código, unidades, identidades o marcadores,
conciliamos el contrato y la copia protegida antes del siguiente apagado.
Si una reconstrucción queda incompleta, conservamos su evidencia y
revisamos el estado antes de intervenir; no reintentamos automáticamente.

## Inicialización del diagnóstico

Las rutas de /run son efímeras. Las [reglas tmpfiles](../../operacion/netlab360-s08-recovery-runtime.conf)
crean seis recursos: dos directorios y sus bloqueos para NETEM y
el broker, más los directorios de publicación de inferencia y RCA.
No recreamos estados experimentales ni modificamos los permisos
que delimitan los servicios. Intent reutiliza el directorio RCA.

El administrador debe cotejar las reglas con la configuración efectiva,
rechazar conflictos y obtenerlas de la copia administrativa revisada.
Instalamos la configuración en /etc/tmpfiles.d con propiedad root,
sin sustituir reglas incompatibles ni truncar bloqueos existentes.
La inicialización corresponde a systemd-tmpfiles-setup al arrancar;
la aplicación manual se limita a ese archivo y requiere quiescencia.

Comprobamos publicaciones recientes de inferencia, RCA e Intent
posteriores al arranque. Los temporizadores activos y la salud HTTP
no acreditan por sí solos el funcionamiento de estos productores.
Conservamos los registros de los fallos de inicialización anteriores.

## Validación y aceptación

Ejecutamos las regresiones desde la raíz del repositorio.

Cuando utilizamos lanzadores externos de evidencias,
incorporamos explícitamente la raíz mediante PYTHONPATH.

La existencia de código, definiciones persistentes y pruebas
aisladas no acredita por sí misma una recuperación real.

Acreditamos el apagado completo y la recuperación guiada y autónoma
en la instalación histórica, con el kernel de referencia 7.0.0-44,
identidades conservadas, cuatro contenedores y 21 espacios de nombres.
En el arranque autónomo systemd completó la recuperación sin una sesión
SSH previa. Confirmamos siete marcadores, siete servicios básicos,
cinco etapas S08, seis objetivos Prometheus, cinco sondas recientes y
publicaciones periódicas de inferencia, RCA e Intent. Las seis reglas
tmpfiles coincidieron con la configuración instalada. Verificamos las
bases SQLite y los respaldos locales sin atribuirles restauración externa.
El contrato del siguiente arranque se actualiza después de recuperar
la infraestructura. La recuperación exige un contrato vigente; no cubre
recursos incompatibles ni intervenciones inconclusas.

Tras actualizar las tecnologías del proyecto verificamos un reinicio del invitado con consola disponible aproximadamente a los 32 segundos y recuperación autónoma completa a los 215 segundos. Comprobamos cinco etapas, cuatro contenedores, 21 espacios de nombres, ocho objetivos Prometheus, cinco sondas y dos backends vigentes. La salud final fue NORMAL. El reinicio del invitado no equivale al apagado físico del anfitrión.

La instalación desde cero, restauración independiente de respaldos y aceptación funcional integral requieren comprobaciones separadas.


## Documentación relacionada

- [Instalación y operación de NETLAB360](../../operacion/README.md).
- [Convenciones de contribución](../../.github/CONTRIBUTING.md).
- [Reglas de aceptación de GitHub](../gestion/reglas-aceptacion-github.md).

### Recuperación del canal de aprobación RFC

El catálogo protegido incorpora los dos sockets de aprobación web y sus
plantillas de servicio: verificamos las 29 unidades y el complemento de
consola antes de iniciar las etapas. Los sockets se inician en proveedores,
primero identidad y después ejecución; no se instancian trabajadores ni se
aplican intervenciones durante el arranque. La presencia de un trabajador
RFC activo o un diario no terminal impide asumir quiescencia. Conservamos la
activación web explícita y actualizamos conjuntamente el contrato de
recuperación, la copia de fuente y el complemento antes del siguiente
arranque. La validación de la reconstrucción real sigue siendo independiente.
