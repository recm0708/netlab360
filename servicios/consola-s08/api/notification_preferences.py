"""Preferencias personales; nunca modificamos Prometheus, Alertmanager o la red."""
from contextlib import closing, contextmanager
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


def digest(parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def owner(directory, actor):
    """Distinguir generaciones de cuenta y no almacenar nombres en la base auxiliar."""
    path = storage._directory(directory, create=False)
    with closing(storage._connect(path, readonly=True)) as db:
        row = db.execute('SELECT created_at_utc FROM users WHERE username=? AND enabled=1',
                         (actor['username'],)).fetchone()
    if row is None:
        raise ValueError('NOTIFICATION_IDENTITY_CHANGED')
    return digest([actor['username'], row[0]])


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
        if (db.execute('PRAGMA application_id').fetchone()[0] != APP_ID
                or db.execute('PRAGMA user_version').fetchone()[0] != 1
                or db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall() != [('preferences',)]):
            raise ValueError('NOTIFICATION_PREFERENCES_SCHEMA')
        yield db


def personalize(directory, identity, role, data):
    """Calcular no leídas solo sobre un conjunto completo de fuentes autorizadas."""
    now = int(time.time())
    with database(directory) as db:
        marks = {} if db is None else {k: (r, a) for k,r,a in db.execute(
            'SELECT event_key,read_at,acknowledged_at FROM preferences WHERE owner=? AND read_at>=?',
            (identity, now-RETENTION))}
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
            row.update(key=key, read=read is not None, acknowledged=ack is not None,
                       can_acknowledge=kind=='current' and row.get('state')=='firing' and role in ACK_ROLES)
            count += read is None
    data.update(unread_count=count if complete else None,
                acknowledgement_available='current' in data and role in ACK_ROLES,
                unread_scope=('VISIBLE_CATALOG_SECURITY' if 'current' not in data else
                              'VISIBLE_CATALOG_CURRENT_RECEPTIONS_AND_SECURITY' if 'security' in data else
                              'VISIBLE_CATALOG_CURRENT_AND_RECEPTIONS'))
    return data


def mark(directory, identity, key, action):
    """Guardar únicamente una marca autorizada y acotada; los hechos de red no cambian."""
    if not KEY.fullmatch(key) or action not in ('read','acknowledge'):
        raise ValueError('NOTIFICATION_ACTION')
    now = int(time.time())
    with database(directory, write=True) as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('DELETE FROM preferences WHERE read_at<?', (now-RETENTION,))
        exists = db.execute('SELECT 1 FROM preferences WHERE owner=? AND event_key=?',(identity,key)).fetchone()
        # Los límites por identidad y global se aplican a registros nuevos, no a una marca ya existente.
        if not exists and (db.execute('SELECT count(*) FROM preferences WHERE owner=?',(identity,)).fetchone()[0]>=5000
                           or db.execute('SELECT count(*) FROM preferences').fetchone()[0]>=100000):
            raise ValueError('NOTIFICATION_PREFERENCES_LIMIT')
        db.execute('INSERT INTO preferences VALUES (?,?,?,?) ON CONFLICT(owner,event_key) DO UPDATE SET '
                   'acknowledged_at=COALESCE(preferences.acknowledged_at,excluded.acknowledged_at)',
                   (identity,key,now,now if action=='acknowledge' else None))
        db.commit()
