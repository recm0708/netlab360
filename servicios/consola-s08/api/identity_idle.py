"""Política de inactividad por cuenta y metadatos de actividad v6, sin cambios de red."""
from contextlib import closing
import json

from . import identity_accounts as accounts, identity_archive as archive
from . import identity_mfa as mfa, identity_storage as persistence, security, storage

VERSION = 6
DEFAULT, MINIMUM, MAXIMUM, STEP = 240, 120, 1800, 60
TABLES = {'identity_idle_policy', 'identity_last_activity'}
TRIGGERS = {'idle_archived_insert', 'idle_archived_update'}
DDL = (
    'ALTER TABLE schema_migrations RENAME TO schema_migrations_v5',
    'CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY CHECK(version BETWEEN 1 AND 6), applied_at_utc TEXT NOT NULL)',
    'INSERT INTO schema_migrations SELECT * FROM schema_migrations_v5',
    'DROP TABLE schema_migrations_v5',
    """CREATE TABLE identity_idle_policy (
        username TEXT PRIMARY KEY REFERENCES users(username) ON DELETE CASCADE,
        idle_seconds INTEGER NOT NULL CHECK(idle_seconds BETWEEN 120 AND 1800 AND idle_seconds%60=0))""",
    """CREATE TABLE identity_last_activity (
        token_digest BLOB PRIMARY KEY REFERENCES identity_session_context(token_digest) ON DELETE CASCADE,
        last_at INTEGER NOT NULL CHECK(last_at>=0))""",
    """CREATE TRIGGER idle_archived_insert BEFORE INSERT ON identity_idle_policy
        WHEN EXISTS(SELECT 1 FROM identity_archive WHERE username=NEW.username)
        BEGIN SELECT RAISE(ABORT,'ARCHIVED_IDENTITY'); END""",
    """CREATE TRIGGER idle_archived_update BEFORE UPDATE ON identity_idle_policy
        WHEN EXISTS(SELECT 1 FROM identity_archive WHERE username=NEW.username)
        BEGIN SELECT RAISE(ABORT,'ARCHIVED_IDENTITY'); END""",
)


def valid(value):
    """No aceptar booleanos, coerciones ni tiempos fuera del intervalo declarado."""
    return type(value) is int and MINIMUM <= value <= MAXIMUM and value % STEP == 0


def seconds(db, username):
    """Los esquemas históricos conservan el plazo anterior; v6 usa la política de cuenta."""
    if persistence.current_version(db) not in (VERSION, 7):
        return DEFAULT
    row = db.execute('SELECT idle_seconds FROM identity_idle_policy WHERE username=?', (username,)).fetchone()
    if row is None:
        return DEFAULT
    if not valid(row[0]):
        raise ValueError('INVALID_IDLE_POLICY')
    return row[0]


def validate_rows(db):
    """Comprobar que ninguna sesión v6 carezca de reloj y que no persistan políticas archivadas."""
    triggers = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
    if not TRIGGERS <= triggers:
        raise ValueError('IDLE_GUARDS_MISSING')
    if db.execute('SELECT 1 FROM identity_idle_policy JOIN identity_archive USING(username) LIMIT 1').fetchone():
        raise ValueError('IDLE_ARCHIVED_POLICY')
    if db.execute("""SELECT 1 FROM identity_session_context x JOIN sessions s USING(token_digest)
                    LEFT JOIN identity_last_activity a USING(token_digest)
                    WHERE a.last_at IS NULL OR a.last_at<s.created_at OR a.last_at>s.expires_at LIMIT 1""").fetchone():
        raise ValueError('IDLE_ACTIVITY_INVALID')
    if any(not valid(row[0]) for row in db.execute('SELECT idle_seconds FROM identity_idle_policy')):
        raise ValueError('INVALID_IDLE_POLICY')


def migrate_v6(directory):
    """Migrar explícitamente desde v5 sin prolongar sesiones ni cambiar credenciales."""
    from . import identity_sessions as sessions
    path = storage._directory(directory, create=False)
    # La migración de inactividad usa una transacción inmediata y valida la versión anterior antes de crear su tabla.
    with closing(storage._connect(path, readonly=False)) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            version = persistence.current_version(db)
            if version == 5:
                archive.validate(db)
                for statement in DDL:
                    db.execute(statement)
                # El historial anterior no distingue actividad cuando el plazo absoluto limita
                # la sesión. Usamos una cota conservadora y preservamos el vencimiento existente.
                db.execute("""INSERT INTO identity_last_activity
                    SELECT s.token_digest,MAX(s.created_at,s.expires_at-?)
                    FROM sessions s JOIN identity_session_context x USING(token_digest)""",
                           (DEFAULT+sessions.GRACE,))
                stamp = persistence._stamp()
                db.execute('INSERT INTO schema_migrations VALUES (?,?)', (VERSION,stamp))
                db.execute('INSERT INTO audit_events(event_type,observed_at_utc,details_json) VALUES (?,?,?)',
                           ('STORAGE_MIGRATED',stamp,json.dumps({'schema_version':VERSION})))
                db.execute('PRAGMA user_version=6')
            elif version != VERSION:
                raise ValueError('IDLE_REQUIRES_V5')
            archive.validate(db)
            db.execute('COMMIT')
        except BaseException:
            db.execute('ROLLBACK')
            raise
    return persistence.inspect(directory)


def set_policy(directory, actor, password, code, key, target, value, *, _binding):
    """Reautenticar al administrador y recalcular solo sesiones completas todavía vigentes."""
    from . import identity_sessions as sessions
    security.validate_username(target)
    if not valid(value) or _binding is None:
        return False
    # La modificación de inactividad exige esquema v6, sesión vinculada y reautenticación antes de ajustar los plazos.
    with mfa.transaction(directory) as db:
        if persistence.current_version(db) not in (VERSION, 7) or not accounts._session_bound(db, actor, 'accounts:assign', _binding):
            return False
        target_row = accounts._account(db,target)
        actor_row = accounts._account(db,actor)
        if target_row is None or actor_row is None:
            return False
        # MASTER puede administrarse a sí mismo; ADMIN no puede gestionar MASTER.
        permitted = actor_row[3]=='MASTER' or (actor_row[3]=='ADMIN' and (actor==target or target_row[3] in sessions.policy.ORDINARY))
        if not permitted:
            return False
        role = accounts._reauth(db,actor,password,code,key,'accounts:assign')
        if role != actor_row[3] or role not in ('MASTER','ADMIN'):
            return False
        old = seconds(db,target)
        if old == value:
            return True
        now = mfa._now()
        db.execute('INSERT INTO identity_idle_policy VALUES (?,?) ON CONFLICT(username) DO UPDATE SET idle_seconds=excluded.idle_seconds', (target,value))
        # Nunca reactivamos una sesión caducada. Conservamos alcance temporal y límite absoluto.
        rows = db.execute("""SELECT s.token_digest,s.created_at,s.expires_at,x.factor,a.last_at
            FROM sessions s JOIN identity_session_context x USING(token_digest)
            JOIN identity_last_activity a USING(token_digest)
            WHERE s.username=? AND s.created_at<=? AND s.expires_at>?""", (target,now,now)).fetchall()
        for digest, created, expires, factor, last in rows:
            if sessions._scope(db,(target,target_row[3],factor,bool(target_row[5]))) != 'FULL':
                continue
            deadline = min(created+sessions.TTL,last+value+sessions.GRACE)
            if deadline <= now:
                db.execute('DELETE FROM sessions WHERE token_digest=?',(digest,))
            else:
                db.execute('UPDATE sessions SET expires_at=? WHERE token_digest=?',(deadline,digest))
        db.execute('INSERT INTO audit_events(event_type,observed_at_utc,details_json) VALUES (?,?,?)',
                   ('SESSION_IDLE_POLICY_CHANGED',persistence._stamp(),json.dumps({'actor':actor,'target':target,'previous_idle_seconds':old,'idle_seconds':value})))
        return True
