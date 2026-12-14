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
    ('Enlace WAN de respaldo', 'Evaluar la pérdida de redundancia sin afirmar conmutación si el principal sigue activo.'),
    ('Router o sucursal', 'Evaluar indisponibilidad local. Un router único por sede no dispone de redundancia de router.'),
    ('Servicio o dominio independiente', 'Evaluar aislamiento y retorno con guarda propia; no confundir recuperación con conmutación.'),
    ('Mantenimiento de topología o VM', 'Operación administrativa separada; exige quiescencia, respaldo, canal de gestión y retorno independiente.'),
)


def project():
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
