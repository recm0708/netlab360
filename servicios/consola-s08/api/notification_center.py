"""Proyección de alertas para la cabecera; no ejecuta ni confirma intervenciones."""
from datetime import datetime
import re

from . import alerts_reader as A, notification_reader as N, readers, slo_contract as S

SCHEMA = 'NETLAB360_NOTIFICATION_CENTER_V1'
PROBE_RULES = {
    'NETLAB360S08ProbeFailed': 'Fallo medido de sonda',
    'NETLAB360S08ProbeAcquisitionFailed': 'Adquisición de sonda no disponible',
    'NETLAB360S08ProbeMetricMissing': 'Sonda sin métrica válida',
}
NAMES = {**A.RULES, **PROBE_RULES, **S.BACKEND_RULES}


def classify(labels):
    """Admitir solo reglas, recursos y destinos de navegación conocidos."""
    name = labels['alertname']
    if name in S.BACKEND_RULES:
        return name, S.backend_resource(labels), "/services"
    if name in PROBE_RULES:
        if labels.get('phase') != 's08' or labels.get('laboratory') != 'netlab360-lab':
            raise ValueError('PROBE_IDENTITY')
        probe = S.probe(labels['probe_id'])
        return name, probe['id'], '/observability'
    if name not in A.RULES or labels.get('phase') != 's04':
        raise ValueError('ALERT_IDENTITY')
    if name == 'NETLAB360S04RouterStopped':
        A.router_site(labels)
        return name, labels['router'], '/topology'
    site = labels.get('site', 'GLOBAL')
    if site not in A.SITES:
        raise ValueError('ALERT_SITE')
    if name == 'NETLAB360S04WANAdminDown':
        return name, site + '/' + A.label(labels['interface']), '/wan'
    if name == 'NETLAB360S04VLANAdminDown':
        return name, site + '/' + A.label(labels['vlan']), '/lan'
    return name, site, '/observability'


def severity(labels):
    value = labels.get('severity')
    return value if value in ('info', 'warning', 'critical') else 'unknown'


def project_current(payload, received, transport):
    """Separar la consulta vigente de la recepción histórica de webhooks."""
    out = {'transport': transport, 'queried_at_utc': received,
           'records': [], 'firing_count': None, 'pending_count': None}
    if transport != 'OK':
        return out
    # La fuente de alertas vigentes debe entregar una respuesta de éxito sin advertencias y dentro del límite previsto.
    try:
        rows = payload['data']['alerts']
        if payload['status'] != 'success' or payload.get('warnings') or not isinstance(rows, list) or len(rows) > 1000:
            raise ValueError('ALERTS_RESPONSE')
        result = []
        seen = set()
        # Limitamos la proyección de alertas a reglas conocidas y descartamos registros sintéticos.
        for item in rows:
            labels = item['labels']
            if labels['alertname'] not in NAMES:
                continue
            if 'synthetic' in labels:
                raise ValueError('SYNTHETIC_OPERATIONAL')
            name, resource, route = classify(labels)
            stamp = A.timestamp(item['activeAt'])
            if item['state'] not in ('pending', 'firing') or datetime.fromisoformat(stamp) > datetime.fromisoformat(received):
                raise ValueError('ALERT_STATE')
            key = (name, resource, stamp)
            if key in seen:
                raise ValueError('DUPLICATE_ALERT')
            seen.add(key)
            result.append({'rule': name, 'title': NAMES[name], 'resource': resource,
                           'severity': severity(labels), 'state': item['state'], 'started_at_utc': stamp,
                           'route': route})
        result.sort(key=lambda x: (x['state'] != 'firing', x['started_at_utc'], x['rule'], x['resource']))
        out.update(records=result[:200], firing_count=sum(r['state']=='firing' for r in result),
                   pending_count=sum(r['state']=='pending' for r in result), truncated=len(result)>200)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        out['transport'] = 'INVALID'
    return out


def project_history(data):
    """Conservar solo campos autorizados; recepción no equivale a estado activo."""
    out = {'transport': data.get('transport', 'INVALID'), 'total': None,
           'records': [], 'truncated': False}
    if out['transport'] != 'OK':
        return out
    # Contrastamos alcance, total y longitud de la página del historial antes de proyectar registros.
    try:
        rows = data['records']
        total = data['total']
        if (data['scope'] != 'operational' or type(total) is not int or total < 0
                or not isinstance(rows, list) or len(rows) != min(total, 200)):
            raise ValueError('HISTORY_RESPONSE')
        result, seen = [], set()
        # Contrastamos la clasificación de cada registro histórico con su alcance y estado declarado.
        for row in rows:
            labels = row['labels']
            name, resource, route = classify(labels)
            if ('synthetic' in labels or row['scope'] != 'operational' or name != row['alertname']
                    or row['status'] not in ('firing','resolved')
                    or type(row['id']) is not int or row['id'] <= 0
                    or not re.fullmatch('[a-f0-9]{64}', row['fingerprint'])):
                raise ValueError('HISTORY_IDENTITY')
            start = A.timestamp(row['starts_at_utc'])
            end = A.timestamp(row['ends_at_utc'], optional=True)
            received = A.timestamp(row['received_at_utc'])
            if ((row['status']=='resolved') != (end is not None) or (end is not None and end < start)):
                raise ValueError('HISTORY_STATE')
            key = (row['fingerprint'], start, row['status'], end)
            if key in seen:
                continue
            seen.add(key)
            result.append({'id': row['id'], 'rule': name, 'title': NAMES[name], 'resource': resource,
                           'severity': severity(labels), 'event': row['status'], 'started_at_utc': start,
                           'ended_at_utc': end, 'received_at_utc': received, 'route': route})
        out.update(total=total, records=result, truncated=total>len(rows))
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        out['transport'] = 'INVALID'
    return out


def collect():
    """Consultar las dos fuentes existentes; no escribir estados ni credenciales."""
    current = project_current(*readers._fetch_fixed(9091, '/api/v1/alerts', A.MAX_BYTES))
    history = project_history(N.collect('operational'))
    return {'schema': SCHEMA, 'current': current, 'history': history,
            'unread_count': None, 'acknowledgement_available': False,
            'network_mutations_authorized': False}
