"""Proyectamos trazabilidad RFC sin divulgar comprobantes ni conceder ejecución."""
from contextlib import closing
from datetime import datetime
import re

SCOPES = ('full', 'summary', 'approval')
PAGE = 20
MAX_OFFSET = 10000
STATES = frozenset(('PENDING','CLAIMED','LINKED','VERIFIED','CANCELLED','EXPIRED',
                    'FAILED_NO_STIMULUS','FAILED_BASELINE_VERIFIED','REVIEW_REQUIRED'))


def valid_page(offset):
    """Limitamos la consulta a páginas de tamaño fijo, sin SQL suministrado por el cliente."""
    return type(offset) is int and 0 <= offset <= MAX_OFFSET and offset % PAGE == 0


def read(store, scope, offset):
    """Consultamos una instantánea sin expirar propuestas ni escribir eventos."""
    if scope not in SCOPES or not valid_page(offset):
        raise ValueError('INVALID_REQUEST')
    with closing(store.connect()) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        if scope == 'summary':
            # Soporte solo recibe agregados; nunca identificadores ni actores.
            rows = db.execute('SELECT action,state,COUNT(*) AS count FROM requests GROUP BY action,state ORDER BY action,state LIMIT ? OFFSET ?', (PAGE+1,offset)).fetchall()
            fields = ('action','state','count')
        elif scope == 'approval':
            # Solo MASTER recibe los vínculos de propuestas que todavía se pueden consumir.
            now = store.clock()
            rows = db.execute("SELECT id,actor,action,state,admin_id,reason,digest FROM requests WHERE state='PENDING' AND boot=? AND created<=? AND expires>? ORDER BY rowid DESC LIMIT ? OFFSET ?", (store.boot, now, now, PAGE+1, offset)).fetchall()
            fields = ('id','actor','action','state','admin_id','reason','digest')
        else:
            # Ordenamos por inserción persistente, no por reloj monotónico de distintos arranques.
            rows = db.execute('SELECT id,actor,action,state,admin_id,admin_digest,reason FROM requests ORDER BY rowid DESC LIMIT ? OFFSET ?', (PAGE+1,offset)).fetchall()
            fields = ('id','actor','action','state','admin_id','reason')
        return {'scope':scope,'offset':offset,'next_offset':offset+PAGE if len(rows)>PAGE and offset+PAGE<=MAX_OFFSET else None,
                'records':[{key:row[key] for key in fields} | (store.timing(row) if scope == 'full' else {}) | (store.presentation(db,row,finished=scope=='full') if scope!='summary' else {}) for row in rows[:PAGE]]}


def projection(value, scope, offset):
    """Validamos y reconstruimos la respuesta del broker; no reenviamos campos desconocidos."""
    if (type(value) is not dict or value.get('scope') != scope or value.get('offset') != offset
            or type(value.get('records')) is not list or len(value['records']) > PAGE
            or (value.get('next_offset') is not None and
                (value['next_offset'] != offset+PAGE or not valid_page(value['next_offset'])))):
        raise ValueError('INVALID_TRACE_RESPONSE')
    result=[]
    fields = {'action','state','count'} if scope=='summary' else {'id','actor','action','state','admin_id','reason'}
    if scope == 'approval':
        fields.add('digest')
    for row in value['records']:
        timing_fields = {'execution_ms', 'execution_live'} if scope == 'full' and type(row) is dict and ('execution_ms' in row or 'execution_live' in row) else set()
        # Aceptamos ambos cortes durante despliegue/reversión, pero rechazamos campos parciales o privados.
        date_key='finished_utc' if scope=='full' else 'started_utc'
        display_fields={'display_seq',date_key} if scope!='summary' and type(row) is dict and ('display_seq' in row or date_key in row) else set()
        if type(row) is not dict or set(row)!=fields|timing_fields|display_fields or row['state'] not in STATES or not isinstance(row['action'],str) or not re.fullmatch(r'[A-Z_0-9]{1,64}',row['action']):
            raise ValueError('INVALID_TRACE_ROW')
        if scope=='summary':
            if type(row['count']) is not int or not 1<=row['count']<=1000000:
                raise ValueError('INVALID_TRACE_COUNT')
        else:
            if (not isinstance(row['id'],str) or not re.fullmatch(r'[0-9a-f]{32}',row['id'])
                    or not isinstance(row['actor'],str) or not re.fullmatch(r'[a-z][a-z0-9_-]{2,31}',row['actor'])
                    or (row['admin_id'] is not None and (not isinstance(row['admin_id'],str) or not re.fullmatch(r'[0-9a-f]{32}',row['admin_id'])))
                    or not isinstance(row['reason'],str) or not re.fullmatch(r'[A-Z_]{1,64}',row['reason'])):
                raise ValueError('INVALID_TRACE_FIELDS')
        if scope == 'approval' and (row['state'] != 'PENDING' or
                type(row['digest']) is not str or not re.fullmatch(r'[0-9a-f]{64}', row['digest'])):
            raise ValueError('INVALID_APPROVAL_ROW')
        if timing_fields:
            ms, live = row['execution_ms'], row['execution_live']
            if (type(live) is not bool or (ms is not None and (type(ms) is not int or not 0 <= ms <= 2**53-1))
                    or (live and (ms is None or row['state'] != 'LINKED'))
                    or (ms is not None and row['state'] not in ('LINKED','VERIFIED'))):
                raise ValueError('INVALID_EXECUTION_TIMING')
        if display_fields:
            seq,stamp=row['display_seq'],row[date_key]
            if seq is not None and (type(seq) is not int or not 1<=seq<=2**53-1):
                raise ValueError('INVALID_TRACE_SEQUENCE')
            if stamp is not None:
                if type(stamp) is not str or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z',stamp):
                    raise ValueError('INVALID_TRACE_DATE')
                datetime.fromisoformat(stamp)
                if scope=='approval' or row['state'] not in ('VERIFIED','FAILED_NO_STIMULUS','FAILED_BASELINE_VERIFIED'):
                    raise ValueError('INVALID_TRACE_DATE_STATE')
        result.append({k:row[k] for k in fields|timing_fields|display_fields})
    return {'scope':scope,'offset':offset,'next_offset':value.get('next_offset'),'records':result,
            'approval_granted':False,'execution_enabled':False,'network_mutations_authorized':False}

