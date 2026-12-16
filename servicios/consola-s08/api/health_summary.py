"""Consolidamos evidencia de red vigente y separamos el estado de los procesos."""
from datetime import datetime, timedelta, timezone
import math
from . import network_health as N
from .slo_contract import PROBES

SCHEMA = 'NETLAB360_OPERATIONAL_HEALTH_V1'
STATES = ('NORMAL', 'DEGRADED', 'FAULT', 'OFFLINE', 'UNKNOWN', 'RECOVERY', 'MAINTENANCE')
UNITS = (
    'docker.service', 'openvswitch-switch.service', 'netlab360-recovery-autonomous.service',
    'netlab360-s04-exporter.service', 'netlab360-s04-prometheus.service',
    'netlab360-s05-noc.service', 'netlab360-s05-ha-backend-hq.service',
    'netlab360-s05-ha-backend-s1.service', 'netlab360-s05-ha-frontal-hq.service',
    'netlab360-s05-ha-monitor-s2.service', 'netlab360-s08-alert-am.service',
    'netlab360-s08-alert-read.socket', 'netlab360-s08-alert-receiver.service',
    'netlab360-s08-console.service', 'netlab360-s08-grafana.service',
    'netlab360-s08-inference.service', 'netlab360-s08-inference.timer',
    'netlab360-s08-observe-bb-hq.service', 'netlab360-s08-observe-bb-s2.service',
    'netlab360-s08-observe-gateway.service', 'netlab360-s08-observe-relay-hq.service',
    'netlab360-s08-observe-relay-s2.service', 'netlab360-s08-probe.socket',
    'netlab360-s08-rag.service', 'netlab360-s08-rag.socket', 'netlab360-s08-rca.service',
    'netlab360-s08-rca.timer', 'netlab360-s08-rfc-verify.socket', 'netlab360-s08-rfc.service',
)
PERIODIC = {'netlab360-s08-inference.service', 'netlab360-s08-rca.service'}


def unit_state(name, row):
    """La condición systemd no equivale a una comprobación funcional del servicio."""
    if not isinstance(row, dict) or row.get('LoadState') != 'loaded':
        return 'UNKNOWN'
    active, sub, result = (row.get(k) for k in ('ActiveState', 'SubState', 'Result'))
    if active == 'failed' or result not in (None, '', 'success'):
        return 'FAILED'
    if active in ('activating', 'deactivating', 'reloading'):
        return 'TRANSITION'
    if active == 'active':
        if name.endswith('.timer') or name.endswith('.socket'):
            return 'WAITING' if sub in ('waiting', 'listening') else 'ACTIVE'
        return 'COMPLETED' if sub == 'exited' else 'ACTIVE'
    if active == 'inactive':
        return 'WAITING' if name in PERIODIC else 'STOPPED'
    return 'UNKNOWN'


def build(cut, observations, probes, units, now, boot):
    """Relacionamos cada prueba con su alcance; el silencio no es un éxito general."""
    deadline = now + timedelta(seconds=25)
    states = {}
    def remember(key, state, stamp, ttl):
        nonlocal deadline
        if state not in STATES or not N.fresh(stamp, now, ttl):
            states[key] = 'UNKNOWN'
            return
        states[key] = state
        if state != 'UNKNOWN':
            deadline = min(deadline, datetime.fromisoformat(stamp) + timedelta(seconds=ttl))

    started = cut.get('started_at_utc')
    # La hora inicial acota la vigencia del ciclo completo, no solo su publicación.
    for site in N.SITES:
        value = cut['routers'].get(site)
        remember('router:'+site, 'NORMAL' if value is True else 'FAULT' if value is False else 'UNKNOWN', started, 60)
    for site in ('S1', 'S2'):
        remember('wan:'+site, cut['wan_redundancy'].get(site), started, 60)
    for vid in N.VLAN:
        remember('vlan:'+vid, cut['vlans'].get(vid, {}).get('state'), started, 60)
    remember('sdn', cut['sdn']['state'], started, 60)
    for key in ('LACP-HQ', 'LACP-S1', 'LACP-S2', 'FRONTAL_HQ'):
        rows = [r for r in observations if r.get('source') == 'NOC_S05' and r.get('resource') == key]
        row = rows[0] if len(rows) == 1 and rows[0].get('quality') == 'VALID' else {}
        remember('noc:'+key, row.get('state'), row.get('observed_at_utc'), 60)
    for key in PROBES:
        rows = [r for r in probes.get('probes', []) if r.get('probe', {}).get('id') == key]
        row = rows[0] if len(rows) == 1 and rows[0].get('quality') == 'VALID' else {}
        sample = row.get('latest') or {}
        ts = sample.get('timestamp_unix')
        valid = type(ts) in (int, float) and math.isfinite(ts) and 0 < ts <= now.timestamp()
        stamp = datetime.fromtimestamp(ts, timezone.utc).isoformat() if valid else None
        v = sample.get('probe_success') if sample.get('scrape_up') == 1 else None
        remember('probe:'+key, 'NORMAL' if v == 1 else 'FAULT' if v == 0 else 'UNKNOWN', stamp, 20)
    router_states = [states['router:'+s] for s in N.SITES]
    state = 'OFFLINE' if all(s == 'FAULT' for s in router_states) else N.summarize(states.values())
    # Separamos datos de procesos, métricas históricas y estado de red.
    return {'schema': SCHEMA, 'boot_id': boot, 'observed_at_utc': now.isoformat(),
            'valid_until_utc': deadline.isoformat(), 'state': state, 'checks': states,
            'network': cut, 'services': {u: unit_state(u, units.get(u)) for u in UNITS},
            'probes': [{'id': r['probe']['id'], 'latest': r.get('latest'), 'quality': r.get('quality'),
                        'windows': r.get('windows', [])} for r in probes.get('probes', [])],
            'network_mutations_authorized': False}



# Los denominadores describen comprobaciones, no una cantidad inferida de equipos.
DOMAIN_CHECKS = {
    'routers': tuple('router:' + site for site in N.SITES),
    'wan': ('wan:S1', 'wan:S2'),
    'vlan': tuple('vlan:' + vid for vid in N.VLAN),
    'lacp': tuple('noc:LACP-' + site for site in N.SITES),
    'ha': ('noc:FRONTAL_HQ',),
    'sdn': ('sdn',),
    'probes': tuple('probe:' + key for key in PROBES),
}

# Las rutas compartidas afectan a sus extremos sin atribuirles causalidad.
SITE_PROBES = {
    'HQ': tuple(PROBES),
    'S1': ('hq-s1-icmp',),
    'S2': ('hq-s2-icmp', 's2-hq-icmp', 's2-hq-tcp', 's2-hq-http'),
}

def scope_result(checks, keys):
    """Agregamos un catálogo fijo, conservando fallos y evidencia desconocida."""
    valid = ('NORMAL', 'DEGRADED', 'FAULT', 'UNKNOWN')
    values = tuple(
        checks.get(key) if checks.get(key) in valid else 'UNKNOWN'
        for key in keys
    )
    counts = {key.lower(): values.count(key) for key in valid}
    return {
        'state': N.summarize(values),
        'expected': len(keys),
        'known': len(keys) - counts['unknown'],
        **counts,
    }

def scope_summary(checks, global_state):
    """Proyectamos sedes y dominios del mismo corte, sin nuevas adquisiciones."""
    checks = checks if isinstance(checks, dict) else {}
    domains = {
        name: scope_result(checks, keys)
        for name, keys in DOMAIN_CHECKS.items()
    }
    sites = {}
    # Cada sede incluye sus recursos locales y las rutas observadas asociadas.
    for site in N.SITES:
        keys = ['router:' + site, 'noc:LACP-' + site]
        keys.extend('vlan:' + vid for vid, row in N.VLAN.items() if row[0] == site)
        branches = ('S1', 'S2') if site == 'HQ' else (site,)
        keys.extend('wan:' + branch for branch in branches)
        keys.extend('probe:' + key for key in SITE_PROBES[site])
        if site in ('HQ', 'S2'):
            keys.append('noc:FRONTAL_HQ')
        sites[site] = scope_result(checks, keys)
    all_keys = tuple(key for keys in DOMAIN_CHECKS.values() for key in keys)
    overall = scope_result(checks, all_keys)
    # Conservamos el estado global original, incluida la pérdida de los tres routers.
    if global_state == 'OFFLINE' and all(
        checks.get('router:' + site) == 'FAULT' for site in N.SITES
    ):
        overall['state'] = 'OFFLINE'
    return {'global': overall, 'domains': domains, 'sites': sites}



# Vinculamos servicios y recursos a evidencias de alcance explícito.
SERVICE_EVIDENCE = {
    'netlab360-s04-prometheus.service': (
        'COVERAGE',
        tuple('probe:' + key for key in PROBES),
        'Cobertura de muestras Prometheus'
    ),
    'netlab360-s08-observe-bb-hq.service': (
        'COVERAGE',
        ('probe:hq-s1-icmp', 'probe:hq-s2-icmp'),
        'Adquisición de sondas desde HQ'
    ),
    'netlab360-s08-observe-bb-s2.service': (
        'COVERAGE',
        ('probe:s2-hq-icmp', 'probe:s2-hq-tcp', 'probe:s2-hq-http'),
        'Adquisición de sondas desde S2'
    ),
    'netlab360-s05-noc.service': (
        'COVERAGE',
        ('noc:LACP-HQ', 'noc:LACP-S1', 'noc:LACP-S2', 'noc:FRONTAL_HQ'),
        'Cobertura de observaciones NOC'
    ),
    'netlab360-s05-ha-frontal-hq.service': (
        'RESOURCE',
        ('probe:s2-hq-http',),
        'Respuesta HTTP observada desde S2'
    ),
    'openvswitch-switch.service': (
        'RESOURCE',
        ('sdn',),
        'Control y tráfico SDN de alcance fijo'
    ),
    'resource:frr': (
        'RESOURCE',
        ('router:HQ', 'router:S1', 'router:S2', 'wan:S1', 'wan:S2'),
        'Routers y redundancia OSPF observados'
    ),
    'resource:faucet': (
        'RESOURCE',
        ('sdn',),
        'Controlador y tráfico SDN compartidos'
    ),
}


def service_mode(name):
    """Diferenciamos ciclos administrativos sin inferir disponibilidad."""
    if name.startswith('resource:'):
        return 'NETWORK_RESOURCE'
    if name.endswith('.timer'):
        return 'TIMER'
    if name.endswith('.socket'):
        return 'SOCKET'
    if name in PERIODIC:
        return 'PERIODIC_ONESHOT'
    if name == 'netlab360-recovery-autonomous.service':
        return 'RECOVERY_ONESHOT'
    return 'SERVICE'


def service_evidence(snapshot):
    """Proyectamos evidencia existente, no nuevos resultados de adquisición."""
    checks = snapshot.get('checks')
    checks = checks if isinstance(checks, dict) else {}
    services = snapshot.get('services')
    services = services if isinstance(services, dict) else {}
    result = {}

    # Una unidad activa sin comprobación funcional conserva estado desconocido.
    for name in (*UNITS, 'resource:frr', 'resource:faucet'):
        row = {
            'mode': service_mode(name),
            'process': services.get(name, 'UNKNOWN'),
            'kind': 'UNAVAILABLE',
            'state': 'UNKNOWN',
            'expected': 0,
            'known': 0,
            'scope': 'Sin comprobación funcional específica',
        }
        if name.startswith('resource:'):
            row['process'] = 'NOT_APPLICABLE'

        specification = SERVICE_EVIDENCE.get(name)
        # Evaluamos solo las especificaciones del catálogo y conservamos el alcance de cada evidencia.
        if specification:
            kind, keys, scope = specification
            observed = scope_result(checks, keys)
            row.update(
                kind=kind,
                state=observed['state'],
                expected=observed['expected'],
                known=observed['known'],
                scope=scope,
            )
            # Una sonda fallida puede ser una adquisición válida.
            if kind == 'COVERAGE':
                known, expected = row['known'], row['expected']
                row['state'] = (
                    'NORMAL' if known == expected
                    else 'DEGRADED' if known
                    else 'UNKNOWN'
                )
        result[name] = row
    return result


def public(snapshot, now, boot):
    """Proyectamos solo estado agregado; descartamos cortes de otro boot o vencidos."""
    empty = {'schema': SCHEMA, 'state': 'UNKNOWN', 'observed_at_utc': None, 'valid_for_ms': 0}
    # El corte debe pertenecer al arranque actual y seguir vigente; un contrato inválido no acredita salud.
    try:
        if (snapshot['schema'] != SCHEMA or snapshot['boot_id'] != boot
                or snapshot['state'] not in STATES or snapshot['network_mutations_authorized'] is not False
                or not N.fresh(snapshot['observed_at_utc'], now, 25)):
            return empty
        deadline = datetime.fromisoformat(snapshot['valid_until_utc'])
        if not now <= deadline <= now + timedelta(seconds=25):
            return empty
        remaining = int((deadline - now).total_seconds() * 1000)
        if remaining <= 0:
            return empty
        return {'schema': SCHEMA, 'state': snapshot['state'],
                'observed_at_utc': snapshot['observed_at_utc'], 'valid_for_ms': remaining}
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        return empty
