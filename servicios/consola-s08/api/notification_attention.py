"""Coordinación de atención de alertas vigentes; no autoriza, resuelve ni ejecuta RFC."""
from contextlib import closing, contextmanager
import os
import sqlite3
import time

from . import storage, notification_preferences as P

NAME = 'notificaciones-atencion.sqlite3'
APP_ID = 0x4E4C4154
LEASE = 1800
RETENTION = 90 * 86400
ACTIONS = frozenset({'request-attention','claim-attention','release-attention'})
DDL = (
    '''CREATE TABLE attention (
        event_key TEXT PRIMARY KEY CHECK(length(event_key)=64),
        requested_by TEXT NOT NULL CHECK(length(requested_by)=64),
        requested_at INTEGER NOT NULL,
        claimant TEXT, claim_until INTEGER,
        CHECK((claimant IS NULL AND claim_until IS NULL) OR
              (length(claimant)=64 AND claim_until>=requested_at))
    ) WITHOUT ROWID''',
    '''CREATE TABLE attention_events (
        id INTEGER PRIMARY KEY, event_key TEXT NOT NULL REFERENCES attention(event_key) ON DELETE CASCADE,
        actor TEXT NOT NULL CHECK(length(actor)=64), role TEXT NOT NULL,
        action TEXT NOT NULL CHECK(action IN ('request-attention','claim-attention','release-attention')),
        observed_at INTEGER NOT NULL
    )''',
)


class Conflict(ValueError):
    """La solicitud cambió, caducó o pertenece a otra identidad."""


# Abrimos la persistencia privada de atención sin crearla al leer; al escribir comprobamos propiedad, versión y tablas.
@contextmanager
def database(directory, *, write=False):
    path=storage._directory(directory,create=False).with_name(NAME)
    try:
        storage._owned_database(path)
    # Una consulta de solo lectura sobre una instalación nueva no crea archivos de persistencia.
    except FileNotFoundError:
        if not write:
            yield None
            return
        try:
            fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
            with closing(storage._connect(path,readonly=False)) as db:
                # Adquirimos la transacción de escritura antes de inicializar el esquema o modificar la coordinación.
                db.execute('BEGIN IMMEDIATE')
                for ddl in DDL:
                    db.execute(ddl)
                db.execute(f'PRAGMA application_id={APP_ID}')
                db.execute('PRAGMA user_version=1')
                db.commit()
    with closing(storage._connect(path,readonly=not write)) as db:
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        if (db.execute('PRAGMA application_id').fetchone()[0]!=APP_ID or
                db.execute('PRAGMA user_version').fetchone()[0]!=1 or tables!={'attention','attention_events'}):
            raise ValueError('ATTENTION_SCHEMA')
        yield db


def state(row, identity, now):
    if row is None or row[1]<now-RETENTION:
        return 'NONE'
    _, requested, claimant, deadline=row
    if requested>now:
        raise ValueError('ATTENTION_CLOCK')
    if claimant is None or deadline<=now:
        return 'QUEUED'
    if deadline>now+LEASE:
        raise ValueError('ATTENTION_CLOCK')
    return 'OWNED' if claimant==identity else 'ASSIGNED'


def decorate(directory, identity, role, data):
    """Solo proyectamos atención sobre alertas activas del catálogo autorizado."""
    if 'current' not in data:
        return data
    current=data['current']
    if current['transport']!='OK':
        return data
    now=int(time.time())
    allowed=role in P.ACK_ROLES
    with database(directory) as db:
        for row in current['records']:
            if row.get('state')!='firing':
                continue
            key=row['key']
            saved=None if db is None else db.execute('SELECT requested_by,requested_at,claimant,claim_until FROM attention WHERE event_key=?',(key,)).fetchone()
            status=state(saved,identity,now)
            row.update(attention_state=status,can_request_attention=allowed and status=='NONE',
                       can_claim_attention=allowed and status=='QUEUED',can_release_attention=allowed and status=='OWNED')
    return data


def change(directory, identity, role, key, action):
    """Persistir la solicitud y su asignación temporal de forma transaccional."""
    if role not in P.ACK_ROLES or not P.KEY.fullmatch(identity) or not P.KEY.fullmatch(key) or action not in ACTIONS:
        raise ValueError('ATTENTION_ACTION')
    now=int(time.time())
    with database(directory,write=True) as db:
        # Adquirimos la transacción de escritura antes de inicializar el esquema o modificar la coordinación.
        db.execute('BEGIN IMMEDIATE')
        db.execute('DELETE FROM attention WHERE requested_at<?',(now-RETENTION,))
        row=db.execute('SELECT requested_by,requested_at,claimant,claim_until FROM attention WHERE event_key=?',(key,)).fetchone()
        status=state(row,identity,now)
        # Las solicitudes existentes se conservan; una nueva queda en espera sin asignación automática.
        if action=='request-attention':
            if status!='NONE':
                db.commit(); return
            if db.execute('SELECT count(*) FROM attention').fetchone()[0]>=5000:
                raise ValueError('ATTENTION_CAPACITY')
            db.execute('INSERT INTO attention VALUES (?,?,?,NULL,NULL)',(key,identity,now))
        # La toma se limita a una solicitud disponible y caduca mediante una concesión temporal.
        elif action=='claim-attention':
            if status=='OWNED':
                db.commit(); return
            if status!='QUEUED':
                raise Conflict('ATTENTION_NOT_QUEUED')
            db.execute('UPDATE attention SET claimant=?,claim_until=? WHERE event_key=?',(identity,now+LEASE,key))
        else:
            if status!='OWNED':
                raise Conflict('ATTENTION_NOT_OWNED')
            db.execute('UPDATE attention SET claimant=NULL,claim_until=NULL WHERE event_key=?',(key,))
        # La trazabilidad y su límite se verifican dentro de la misma transacción que modifica la solicitud.
        if db.execute('SELECT count(*) FROM attention_events').fetchone()[0]>=50000:
            raise ValueError('ATTENTION_EVENT_CAPACITY')
        db.execute('INSERT INTO attention_events(event_key,actor,role,action,observed_at) VALUES (?,?,?,?,?)',(key,identity,role,action,now))
        db.commit()
