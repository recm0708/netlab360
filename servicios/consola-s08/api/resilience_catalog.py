"""Contexto informativo; no amplía el conjunto de acciones ni autoriza ejecución."""
from . import rfc_contract, job_contract

# Los plazos son referencias de las guardas históricas, no duración garantizada de una falla.
DETAIL = {
    'WAN_PRIMARY': (180, 'Contrastar la conmutación HQ-S1 y retorno al enlace principal.', 'Puede interrumpir paquetes y cambiar la ruta; no garantiza sesiones TCP continuas.', 'FIB, vecinos OSPF, pérdida, RTT y transferencia limitada antes/durante/después.'),
    'OSPF_COST': (90, 'Contrastar intención y selección de ruta con costo experimental.', 'Puede cambiar la selección de ruta; no equivale a apagar un router.', 'Costo y FIB observados, adyacencias e intención antes/durante/después.'),
    'HTTP_HA': (120, 'Comprobar el servicio frontal durante pérdida temporal del backend HQ.', 'El backend HQ deja de atender; el frontal puede seleccionar S1. No promete transferencia sin interrupción.', 'Backend seleccionado, respuestas HTTP, interrupción y retorno a HQ.'),
    'LACP_MEMBER': (120, 'Contrastar continuidad con un miembro menos en S1.', 'Capacidad agregada reducida; no garantiza igual rendimiento ni cero pérdidas.', 'Miembros en ambos extremos, conectividad, transferencia y retorno de dos miembros.'),
    'SDN_PORT': (120, 'Contrastar pérdida y restauración de un puerto del dominio aislado.', 'Interrumpe el extremo A; no representa caída de todo el controlador.', 'Estado del puerto, A-B permitido tras retorno y B-C aislado.'),
    'HQ_LATENCY': (35, 'Contrastar degradación controlada del cliente HQ.', 'Retardo fijo temporal de 40 ms; no representa latencia física de un enlace.', 'Cola, RTT, pérdida, vigencia del estímulo y retorno a noqueue.'),
}

# Son alcances de estudio, no identificadores que el broker acepte.
EXTENSIONS = (
    ('Enlace WAN de respaldo', 'Candidato administrativo: WAN_BACKUP_S1/S2; exige principal operativo, alerta real, FIB y retorno. Disponible como propuesta supervisada cuando el catálogo ampliado está habilitado; pendiente de ensayo, no implica conmutación.'),
    ('Enlace LAN y puerto/interfaz', 'Candidato administrativo: LAN_PORT_HQ/S1/S2 para puertos de servicios; propuesta del catálogo ampliado cuando está habilitado; pendiente de ensayo real. SDN_PORT y LACP_MEMBER conservan sus recursos fijos.'),
    ('Segmento/VLAN', 'Candidato administrativo: nueve VLAN_GATEWAY para pérdida de puerta de enlace, pendiente de ensayo. Los nueve VLAN_SEGMENT permiten además proponer aislamiento lógico de capa 2; pendiente de ensayo real.'),
    ('Router virtual', 'Candidato administrativo ROUTER_ISOLATE_HQ/S1/S2: aislamiento de interfaces de datos sin detener FRR. Pendiente de ensayo; no equivale a apagar el contenedor.'),
    ('Switch virtual', 'Candidato administrativo: LAN_SWITCH_HQ/S1/S2 para bridge lógico LAN; pendiente de ensayo real. No equivale a apagar la sede.'),
    ('Servidor o contenedor', 'Detención controlada propuesta: identificar servicio, dependencias y persistencia; verificar aplicación, no solo proceso.'),
    ('Servicio o dominio independiente', 'Detención controlada propuesta: comprobar fuente real, dependencias, guarda de retorno y respuesta funcional. HTTP_HA cubre el backend HQ; HTTP_FRONTEND_DOWN cubre el frontal. La monitorización independiente de backends y demás servicios permanece pendiente.'),
    ('Sede HQ', 'Candidato administrativo SITE_ISOLATE_HQ: aislamiento WAN y bridge LAN; no detiene servicios ni el contenedor. Pendiente de ensayo.'),
    ('Sede S1', 'Candidato administrativo SITE_ISOLATE_S1: aislamiento WAN y bridge LAN; pendiente de ensayo, no apagado de contenedor.'),
    ('Sede S2', 'Candidato administrativo SITE_ISOLATE_S2: aislamiento WAN y bridge LAN; pendiente de ensayo, no apagado de contenedor.'),
    ('Topología lógica completa', 'Candidato MULTISITE_ISOLATE para WAN/LAN multisede; no detiene SDN ni la VM. El apagado completo requiere recuperación externa y evidencia independiente.'),
    ('Nodo VM completo', 'Mantenimiento separado: respaldo, canal VMware independiente, arranque y recuperación externa; no apagar host físico ni ens33.'),
)


def project(*, supervised=False):
    """Presentar contexto sin cambiar los datos que vinculan y autorizan una RFC."""
    rows = rfc_contract.catalog()
    if {r['action'] for r in rows} != set(DETAIL) or len(rows) != len(DETAIL):
        raise ValueError('RESILIENCE_CATALOG_MISMATCH')
    scenarios = {}
    for row in rows:
        seconds, goal, impact, evidence = DETAIL[row['action']]
        scenarios[row['action']] = {
            'goal': goal, 'impact': impact, 'watchdog_seconds_reference': seconds,
            'preconditions': 'Línea base e identidad protegidas, exclusión, solicitud vigente y autorización administrativa separada.',
            'evidence_required': evidence, 'restoration': row['restoration'],
            'result': 'Antecedente aceptado; sin resultado de un ensayo actual.',
            'execution_enabled': False,
        }
    # Presentamos objetivos y límites adicionales sin atribuir un ensayo real ni autorizar cambios.
    if supervised:
        for row in rfc_contract.supervised_catalog()[len(rows):]:
            action=row['action']; family=row['family']
            impact='Puede interrumpir tráfico de datos; no afecta el plano administrativo.'
            evidence='Identidad fija, observación real del estímulo, alerta operacional y retorno funcional.'
            # Delimitamos la intervención al puerto de acceso y exigimos
            # evidencia del recurso afectado.
            if action.startswith('LAN_PORT_'):
                impact='Interrumpe el puerto de acceso del cliente de servicios de la sede seleccionada; conserva los demás puertos y el router.'
                evidence='Estado del puerto fijo, acceso desde otra sede, alerta del recurso y restauración de conectividad.'
            # Distinguimos la interrupción del bridge de la detención del
            # router o del contenedor.
            elif action.startswith('LAN_SWITCH_'):
                impact='Deshabilita el bridge lógico de la LAN seleccionada y puede afectar las tres VLAN; no detiene el router ni el contenedor.'
                evidence='Estado del bridge, conectividad externa, acceso a puertas de enlace, alerta real y retorno.'
            # Exigimos comprobar conmutación al respaldo y recuperación
            # posterior del enlace principal.
            elif action=='WAN_PRIMARY_S2':
                impact='Interrumpe el enlace principal HQ–S2; el respaldo debe conservar conectividad y asumir la ruta.'
                evidence='FIB en ambos sentidos, enlace primario, alerta WAN, ICMP y retorno a ruta principal.'
            # Delimitamos el aislamiento a la WAN de datos y preservamos la
            # gestión administrativa.
            elif action=='WAN_ISOLATE_ALL':
                impact='Interrumpe los cuatro enlaces WAN de datos; conserva las LAN, servicios y gestión administrativa local.'
                evidence='Estado de los cuatro enlaces, alertas WAN, pérdida de conectividad intersede y retorno OSPF/FIB.'
            # Diferenciamos pérdida de redundancia de conmutación efectiva del
            # tráfico.
            elif action.startswith('WAN_BACKUP_'):
                impact='Pérdida de redundancia, no implica conmutación; el principal debe continuar operativo.'
                evidence='Estado del respaldo, alerta WAN, FIB principal y conectividad antes/durante/después.'
            # Distinguimos pérdida de la puerta de enlace del aislamiento
            # completo del segmento L2.
            elif family=='VLAN':
                impact='Pérdida de la puerta de enlace; no equivale a apagar todo el segmento de capa 2.'
                evidence='Identidad VLAN, alerta de subinterfaz, acceso a puerta de enlace y retorno.'
            elif family=='Servicio HTTP':
                impact='Interrumpe el frontal HTTP, no apaga la VM ni los backends; la conectividad IP debe permanecer disponible.'
                evidence='Estado de unidad, dos backends saludables, rechazo TCP, alertas TCP/HTTP reales y retorno del frontal.'
            elif family=='Segmento VLAN':
                impact='Aislamiento de todos los puertos dedicados y puerta de enlace de una VLAN; conserva el troncal y las otras VLAN.'
                evidence='Membresía L2 exacta, journal por miembro, alerta real de VLAN, acceso remoto y continuidad de VLAN vecinas.'
            elif family in ('Router','Sede','Multisede'):
                impact={
                    'Router':'Aísla interfaces WAN y troncal de datos del router; no detiene FRR ni el contenedor.',
                    'Sede':'Aísla interfaces WAN y bridge LAN de una sede; no detiene sus procesos ni su contenedor.',
                    'Multisede':'Aísla cuatro enlaces WAN y tres bridges LAN; no detiene FRR, SDN, contenedores ni la VM.',
                }[family]
                evidence='Identidad por miembro, journal previo, alertas WAN, ICMP/FIB y restauración de todos los miembros propios.'
            scenarios[action]={
                'goal':row['stimulus'], 'impact':impact, 'watchdog_seconds_reference':120,
                'preconditions':'Preflight, exclusión, autorización administrativa separada y watchdog previo a la intervención.',
                'evidence_required':evidence, 'restoration':row['restoration'],
                'result':'Escenario del catálogo ampliado; pendiente de ensayo real y aceptación.',
                'execution_enabled':False,
            }
    jobs = job_contract.catalog()
    families = {
        'test.ping.short': 'Conectividad, RTT y pérdida (corta)', 'test.ping.long': 'Conectividad, RTT y pérdida (larga)',
        'test.traceroute': 'Trazado de ruta', 'test.http': 'Servicio HTTP',
        'test.iperf.tcp': 'Transferencia TCP limitada', 'test.iperf.udp': 'Transferencia UDP limitada',
        'test.content.tcp': 'Transferencia de contenido TCP',
    }
    if not jobs or any(r['action'] not in families or r['execution_enabled'] is not False for r in jobs):
        raise ValueError('RESILIENCE_JOBS_CATALOG_MISMATCH')
    probes = [{'title': families[action], 'selections': sum(r['action']==action for r in jobs)}
              for action in families if any(r['action']==action for r in jobs)]
    return {'schema':'NETLAB360_RESILIENCE_CONTEXT_V1','scenarios':scenarios,
            'ordinary_tests':probes,
            'extensions':[{'title':title,'limit':limit,'status':'DESIGN_ONLY','execution_enabled':False} for title,limit in EXTENSIONS],
            'network_mutations_authorized':False}
