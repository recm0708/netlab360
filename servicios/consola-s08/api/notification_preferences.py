"""Lectura compartida, reconocimiento personal y trazabilidad privada de avisos."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
import re
import sqlite3
import time

from . import storage

NAME = 'notificaciones-personales.sqlite3'
APP_ID = 0x4E4C4E43
RETENTION = 90 * 86400
ACK_ROLES = frozenset({'OPERATOR', 'SUPPORT', 'MASTER'})
KEY = re.compile(r'[a-f0-9]{64}')
DDL = '''CREATE TABLE preferences (
    owner TEXT NOT NULL, event_key TEXT NOT NULL,
    read_at INTEGER NOT NULL, acknowledged_at INTEGER,
    PRIMARY KEY(owner,event_key),
    CHECK(length(owner)=64 AND length(event_key)=64),
    CHECK(acknowledged_at IS NULL OR acknowledged_at>=read_at)
) WITHOUT ROWID'''


# La versión 2 añade un registro atómico de la primera lectura, sin reconstruir actores históricos.
LOG_DDL = """CREATE TABLE read_log (
    id INTEGER PRIMARY KEY, event_key TEXT UNIQUE NOT NULL,
    owner TEXT NOT NULL, actor TEXT NOT NULL, role TEXT NOT NULL,
    category TEXT NOT NULL CHECK(category IN ('current','history','security')),
    title TEXT NOT NULL, resource TEXT NOT NULL, event_at TEXT NOT NULL,
    read_at INTEGER NOT NULL, action TEXT NOT NULL CHECK(action IN ('read','acknowledge')),
    CHECK(length(owner)=64 AND length(event_key)=64)
)"""


def digest(parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def owner(directory, actor):
    """Distinguir generaciones de cuenta y no almacenar nombres en la base auxiliar."""
    path = storage._directory(directory, create=False)
    # Derivamos la clave de preferencias desde la generación persistente de la
    # identidad y evitamos depender de nombres modificables.
    with closing(storage._connect(path, readonly=True)) as db:
        db.execute('BEGIN')
        row = db.execute('SELECT created_at_utc FROM users WHERE username=? AND enabled=1',
                         (actor['username'],)).fetchone()
        if row is None:
            raise ValueError('NOTIFICATION_IDENTITY_CHANGED')
        # Conservamos el contrato de las generaciones históricas sin importar MFA.
        version = db.execute('PRAGMA user_version').fetchone()[0]
        if version in (1, 2, 3, 4, 5, 6):
            return digest([actor['username'], row[0]])
        if version != 7:
            raise ValueError('NOTIFICATION_IDENTITY_SCHEMA')
        # Solo v7 necesita resolver el alias persistente; nunca degradamos a la clave mutable.
        from . import identity_names
        return digest(list(identity_names.principal(db, actor['username'])))


def event_key(kind, row):
    # La transición de pendiente a activa genera un aviso distinto; el historial no prueba vigencia.
    if kind == 'security':
        return digest([kind,row['id'],row['rule'],row['started_at_utc']])
    return digest([kind, row['rule'], row['resource'], row['started_at_utc'],
                   row.get('state'), row.get('event'), row.get('ended_at_utc')])


# Conservamos las preferencias en una base auxiliar privada, con creación exclusiva de escritura y validación de esquema.
@contextmanager
def database(directory, *, write=False):
    path = storage._directory(directory, create=False).with_name(NAME)
    try:
        storage._owned_database(path)
    # El modo lectura no crea la base auxiliar si todavía no existen preferencias.
    except FileNotFoundError:
        if not write:
            yield None
            return
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
            with closing(storage._connect(path, readonly=False)) as db:
                db.execute('BEGIN IMMEDIATE')
                db.execute(DDL)
                db.execute(f'PRAGMA application_id={APP_ID}')
                db.execute('PRAGMA user_version=1')
                db.commit()
    with closing(storage._connect(path, readonly=not write)) as db:
        # La migración solo ocurre con escritura autorizada y bajo bloqueo SQLite.
        if write:
            db.execute('BEGIN IMMEDIATE')
        version=db.execute('PRAGMA user_version').fetchone()[0]
        tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        expected={1:{'preferences'},2:{'preferences','read_log'}}
        if (db.execute('PRAGMA application_id').fetchone()[0]!=APP_ID
                or version not in expected or tables!=expected[version]):
            raise ValueError('NOTIFICATION_PREFERENCES_SCHEMA')
        if write:
            if version==1:
                db.execute(LOG_DDL)
                db.execute('CREATE INDEX read_log_owner ON read_log(owner,id)')
                db.execute('PRAGMA user_version=2')
            db.commit()
        yield db


def personalize(directory, identity, role, data):
    """Proyectar lecturas compartidas, reconocimiento propio y cobertura de fuentes autorizadas."""
    now = int(time.time())
    with database(directory) as db:
        marks = {} if db is None else {k: (r, a) for k,r,a in db.execute(
            'SELECT event_key,read_at,acknowledged_at FROM preferences WHERE owner=? AND read_at>=?',
            (identity, now-RETENTION))}
        # La lectura se comparte por evento; el reconocimiento sigue perteneciendo a la identidad.
        shared = set() if db is None else {row[0] for row in db.execute(
            'SELECT DISTINCT event_key FROM preferences WHERE read_at>=?', (now-RETENTION,))}
    count = 0
    complete = True
    # Contabilizamos únicamente los catálogos presentes y conservamos la incertidumbre de fuentes parciales.
    for kind in ('current', 'history', 'security'):
        if kind not in data:
            continue
        section = data[kind]
        complete &= section['transport']=='OK' and not section.get('truncated', False)
        for row in section['records']:
            key = event_key(kind, row)
            read, ack = marks.get(key, (None,None))
            row.update(key=key, read=key in shared, acknowledged=ack is not None,
                       can_acknowledge=kind=='current' and row.get('state')=='firing' and role in ACK_ROLES)
            if section['transport']=='OK':
                count += key not in shared
    data.update(unread_count=count if complete else None,
                unread_visible_count=count, unread_complete=complete,
                acknowledgement_available='current' in data and role in ACK_ROLES,
                unread_scope=('VISIBLE_CATALOG_SECURITY' if 'current' not in data else
                              'VISIBLE_CATALOG_CURRENT_RECEPTIONS_AND_SECURITY' if 'security' in data else
                              'VISIBLE_CATALOG_CURRENT_AND_RECEPTIONS'))
    return data


def _log_values(identity, key, action, actor, kind, row, now):
    """La API suministra exclusivamente un evento adquirido y una identidad autorizada."""
    from . import security, alerts_reader
    security.validate_username(actor['username'])
    role=actor['role']
    if role not in ('MASTER','ADMIN','OPERATOR','SUPPORT','AUDITOR','VIEWER'):
        raise ValueError('NOTIFICATION_LOG_ROLE')
    if kind not in ('current','history','security') or event_key(kind,row)!=key:
        raise ValueError('NOTIFICATION_LOG_EVENT')
    title=row.get('title') or row['rule']
    resource=row['resource']
    if any(not isinstance(v,str) or not 1<=len(v)<=200 or any(ord(c)<32 for c in v)
           for v in (title,resource)):
        raise ValueError('NOTIFICATION_LOG_TEXT')
    stamp=alerts_reader.timestamp(row.get('received_at_utc') or row['started_at_utc'])
    return (key,identity,actor['username'],role,kind,title,resource,stamp,now,action)


def journal(directory, identity, role, before=None, limit=50):
    """Consultar el registro por generación de cuenta o alcance administrativo vigente."""
    if (not KEY.fullmatch(identity) or role not in ('MASTER','ADMIN','OPERATOR','SUPPORT','AUDITOR','VIEWER')
            or type(limit) is not int or not 1<=limit<=100
            or (before is not None and (type(before) is not int or not 1<=before<2**63))):
        raise ValueError('NOTIFICATION_LOG_QUERY')
    scope='global' if role in ('MASTER','ADMIN') else 'own'
    clauses=['read_at>=?','id<?']
    params=[int(time.time())-RETENTION,before if before is not None else 2**63-1]
    if role=='ADMIN':
        clauses.append("category='security'")
    elif role not in ('MASTER','AUDITOR'):
        clauses.append("category IN ('current','history')")
    if scope=='own':
        clauses.append('owner=?');params.append(identity)
    with database(directory) as db:
        version=0 if db is None else db.execute('PRAGMA user_version').fetchone()[0]
        rows=[] if version<2 else db.execute(
            'SELECT id,event_key,actor,role,category,title,resource,event_at,read_at,action FROM read_log WHERE '
            +' AND '.join(clauses)+' ORDER BY id DESC LIMIT ?',(*params,limit+1)).fetchall()
    records=[dict(id=r[0],key=r[1],actor=r[2],role=r[3],category=r[4],title=r[5],resource=r[6],
                  event_at_utc=r[7],read_at_utc=datetime.fromtimestamp(r[8],timezone.utc).isoformat(),action=r[9])
             for r in rows[:limit]]
    return {'schema':'NETLAB360_NOTIFICATION_READ_LOG_V1','scope':scope,'records':records,
            'next_before':records[-1]['id'] if len(rows)>limit else None,
            'retention_days':RETENTION//86400,'legacy_metadata_reconstructed':False,
            'network_mutations_authorized':False}


def mark(directory, identity, key, action, *, actor=None, kind=None, row=None):
    """Guardar únicamente una marca autorizada y acotada; los hechos de red no cambian."""
    if not KEY.fullmatch(identity) or not KEY.fullmatch(key) or action not in ('read','acknowledge'):
        raise ValueError('NOTIFICATION_ACTION')
    now = int(time.time())
    metadata=None if actor is None else _log_values(identity,key,action,actor,kind,row,now)
    # La marca compartida y su primer actor se confirman en una sola transacción; una lectura repetida no crea otro registro.
    with database(directory, write=True) as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('DELETE FROM preferences WHERE read_at<?', (now-RETENTION,))
        db.execute('DELETE FROM read_log WHERE read_at<?',(now-RETENTION,))
        already_read=db.execute('SELECT 1 FROM preferences WHERE event_key=?',(key,)).fetchone()
        if action=='read' and already_read:
            db.commit()
            return
        exists = db.execute('SELECT 1 FROM preferences WHERE owner=? AND event_key=?',(identity,key)).fetchone()
        # Los límites por identidad y global se aplican a registros nuevos, no a una marca ya existente.
        if not exists and (db.execute('SELECT count(*) FROM preferences WHERE owner=?',(identity,)).fetchone()[0]>=5000
                           or db.execute('SELECT count(*) FROM preferences').fetchone()[0]>=100000):
            raise ValueError('NOTIFICATION_PREFERENCES_LIMIT')
        db.execute('INSERT INTO preferences VALUES (?,?,?,?) ON CONFLICT(owner,event_key) DO UPDATE SET '
                   'acknowledged_at=COALESCE(preferences.acknowledged_at,excluded.acknowledged_at)',
                   (identity,key,now,now if action=='acknowledge' else None))
        # Una lectura y su registro se confirman en la misma transacción; no se cambia el primer actor.
        if metadata is not None and not already_read:
            db.execute('INSERT INTO read_log(event_key,owner,actor,role,category,title,resource,event_at,read_at,action) VALUES (?,?,?,?,?,?,?,?,?,?)',metadata)
        db.commit()

# El máximo corresponde a 200 alertas, 200 recepciones y veinte páginas de cien avisos de seguridad.
MAX_BULK = 2400


def mark_many(directory, identity, actor, events):
    """Confirmamos las primeras lecturas autorizadas en una sola transacción, sin tocar reconocimiento ni atención."""
    if not KEY.fullmatch(identity) or not isinstance(events, list) or len(events)>MAX_BULK:
        raise ValueError('NOTIFICATION_BULK_LIMIT')
    now=int(time.time())
    # Validamos la totalidad de los eventos antes de adquirir el bloqueo de escritura; agrupamos claves repetidas.
    entries={}
    for kind,row in events:
        role=actor['role']
        if (kind=='security' and role not in ('MASTER','ADMIN','AUDITOR')) or (kind!='security' and role=='ADMIN'):
            raise ValueError('NOTIFICATION_BULK_SCOPE')
        key=event_key(kind,row)
        metadata=_log_values(identity,key,'read',actor,kind,row,now)
        entries.setdefault(key,metadata)
    if not entries:
        return {'selected_count':0,'marked_count':0}
    with database(directory,write=True) as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('DELETE FROM preferences WHERE read_at<?',(now-RETENTION,))
        db.execute('DELETE FROM read_log WHERE read_at<?',(now-RETENTION,))
        # Recalculamos lecturas bajo el mismo bloqueo SQLite; dos actores no pueden apropiarse del mismo primer registro.
        existing=set()
        keys=list(entries)
        for offset in range(0,len(keys),500):
            part=keys[offset:offset+500]
            existing.update(r[0] for r in db.execute('SELECT DISTINCT event_key FROM preferences WHERE event_key IN ('+
                            ','.join('?' for _ in part)+')',part))
        fresh=[(key,metadata) for key,metadata in entries.items() if key not in existing]
        own=db.execute('SELECT count(*) FROM preferences WHERE owner=?',(identity,)).fetchone()[0]
        total=db.execute('SELECT count(*) FROM preferences').fetchone()[0]
        if own+len(fresh)>5000 or total+len(fresh)>100000:
            raise ValueError('NOTIFICATION_PREFERENCES_LIMIT')
        # Si falla cualquier inserción, el cierre de la conexión revierte todas las marcas y registros del lote.
        db.executemany('INSERT INTO preferences VALUES (?,?,?,NULL)',[(identity,key,now) for key,_ in fresh])
        db.executemany('INSERT INTO read_log(event_key,owner,actor,role,category,title,resource,event_at,read_at,action) VALUES (?,?,?,?,?,?,?,?,?,?)',
                       [metadata for _,metadata in fresh])
        db.commit()
    return {'selected_count':len(entries),'marked_count':len(fresh)}
