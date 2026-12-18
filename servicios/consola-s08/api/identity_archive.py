"""Núcleo de archivado v5; migración explícita y sin registro HTTP en esta etapa."""
from contextlib import closing
import json
import secrets

from . import identity_accounts as accounts, identity_storage as previous, security, storage

VERSION = 5
TABLE = 'identity_archive'
AUTH_TABLES = ('identity_mfa_rotation', 'identity_admin_enrollment',
               'identity_password_changes', 'identity_attempts', 'identity_mfa',
               'identity_profile_options', 'sessions')


def _triggers():
    """Impedimos reutilizar una identidad archivada incluso por escrituras legadas."""
    yield """CREATE TRIGGER archive_user_update BEFORE UPDATE ON users
        WHEN EXISTS(SELECT 1 FROM identity_archive WHERE username=OLD.username)
        BEGIN SELECT RAISE(ABORT,'ARCHIVED_IDENTITY'); END"""
    yield """CREATE TRIGGER archive_user_delete BEFORE DELETE ON users
        WHEN EXISTS(SELECT 1 FROM identity_archive WHERE username=OLD.username)
        BEGIN SELECT RAISE(ABORT,'ARCHIVED_IDENTITY'); END"""
    for table in ('identity_roles', 'profiles'):
        for op in ('UPDATE', 'DELETE'):
            yield f"""CREATE TRIGGER archive_{table}_{op.lower()} BEFORE {op} ON {table}
                WHEN EXISTS(SELECT 1 FROM identity_archive WHERE username=OLD.username)
                BEGIN SELECT RAISE(ABORT,'ARCHIVED_IDENTITY'); END"""
    for table in AUTH_TABLES:
        for op in ('INSERT', 'UPDATE'):
            yield f"""CREATE TRIGGER archive_{table}_{op.lower()} BEFORE {op} ON {table}
                WHEN EXISTS(SELECT 1 FROM identity_archive WHERE username=NEW.username)
                BEGIN SELECT RAISE(ABORT,'ARCHIVED_IDENTITY'); END"""
    for op in ('UPDATE', 'DELETE'):
        yield f"""CREATE TRIGGER archive_record_{op.lower()} BEFORE {op} ON identity_archive
            BEGIN SELECT RAISE(ABORT,'ARCHIVE_IMMUTABLE'); END"""


DDL = (
    "ALTER TABLE schema_migrations RENAME TO schema_migrations_v4",
    """CREATE TABLE schema_migrations (
        version INTEGER PRIMARY KEY CHECK(version BETWEEN 1 AND 5),
        applied_at_utc TEXT NOT NULL)""",
    "INSERT INTO schema_migrations SELECT * FROM schema_migrations_v4",
    "DROP TABLE schema_migrations_v4",
    """CREATE TABLE identity_archive (
        username TEXT PRIMARY KEY NOT NULL REFERENCES users(username) ON DELETE RESTRICT,
        role TEXT NOT NULL CHECK(role IN ('VIEWER','OPERATOR','SUPPORT','AUDITOR','ADMIN')),
        created_at_utc TEXT NOT NULL,
        archived_at_utc TEXT NOT NULL,
        actor TEXT NOT NULL)""",
    *_triggers(),
)


def validate(db):
    """Validamos versión, tablas, guardas e invariantes sin exponer verificadores."""
    version = db.execute('PRAGMA user_version').fetchone()[0]
    if (db.execute('PRAGMA application_id').fetchone()[0] != storage.APPLICATION_ID or
            version not in (VERSION, 6, 7)):
        raise ValueError('ARCHIVE_SCHEMA_REQUIRED')
    tables = {r[0] for r in db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    expected_tables = previous.TABLES | {TABLE}
    if version >= 6:
        from . import identity_idle
        expected_tables |= identity_idle.TABLES
    if version == 7:
        from . import identity_names
        expected_tables |= {identity_names.TABLE}
    if tables != expected_tables:
        raise ValueError('ARCHIVE_TABLES_INVALID')
    expected = {statement.split()[2] for statement in _triggers()}
    actual = {r[0] for r in db.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger'")}
    if not expected <= actual:
        raise ValueError('ARCHIVE_GUARDS_MISSING')
    if (db.execute('PRAGMA integrity_check').fetchall() != [('ok',)] or
            db.execute('PRAGMA foreign_key_check').fetchall() or
            db.execute('SELECT version FROM schema_migrations ORDER BY version').fetchall() !=
            [(n,) for n in range(1, version + 1)]):
        raise ValueError('ARCHIVE_INTEGRITY_INVALID')
    if db.execute("""SELECT 1 FROM users u LEFT JOIN identity_roles r USING(username)
                    WHERE r.username IS NULL LIMIT 1""").fetchone():
        raise ValueError('ARCHIVE_ROLE_MISSING')
    if db.execute("""SELECT 1 FROM identity_archive a JOIN users u USING(username)
                    JOIN identity_roles r USING(username)
                    LEFT JOIN profiles p USING(username)
                    WHERE u.enabled!=0 OR a.role!=r.application_role
                       OR a.created_at_utc!=u.created_at_utc
                       OR p.username IS NULL OR p.display_name!='' OR p.email!=''
                    LIMIT 1""").fetchone():
        raise ValueError('ARCHIVE_STATE_INVALID')
    for table in AUTH_TABLES:
        if db.execute(f'SELECT 1 FROM {table} JOIN identity_archive USING(username) LIMIT 1').fetchone():
            raise ValueError('ARCHIVE_AUTH_MATERIAL_PRESENT')
    if version >= 6:
        identity_idle.validate_rows(db)
    if version == 7:
        identity_names.validate_rows(db)


def migrate_v5(directory):
    """Creamos el esquema sin archivar automáticamente ninguna identidad."""
    path = storage._directory(directory, create=False)
    # La migración de archivado usa una transacción exclusiva de escritura para validar versión y esquema antes de confirmar.
    with closing(storage._connect(path, readonly=False)) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version != VERSION:
                previous._validate(db, 4)
                for statement in DDL:
                    db.execute(statement)
                stamp = previous._stamp()
                db.execute('INSERT INTO schema_migrations VALUES (?,?)', (VERSION, stamp))
                db.execute('INSERT INTO audit_events(event_type,observed_at_utc,details_json) VALUES (?,?,?)',
                           ('STORAGE_MIGRATED', stamp, json.dumps({'schema_version': VERSION})))
                db.execute('PRAGMA user_version=5')
            validate(db)
            count = db.execute('SELECT count(*) FROM identity_archive').fetchone()[0]
            db.execute('COMMIT')
            return {'schema_version': VERSION, 'archived': count}
        except BaseException:
            db.execute('ROLLBACK')
            raise


def _archive(db, actor, actor_role, target):
    """Aplicar el retiro tras reautenticar al actor en la misma transacción."""
    if not db.in_transaction:
        raise ValueError('ARCHIVE_TRANSACTION_REQUIRED')
    version = previous.current_version(db)
    if version not in (VERSION, 6, 7):
        raise ValueError('ARCHIVE_SCHEMA_REQUIRED')
    security.validate_username(target)
    row = db.execute("""SELECT u.created_at_utc,r.application_role
                        FROM users u JOIN identity_roles r USING(username)
                        WHERE u.username=?""", (target,)).fetchone()
    if (row is None or actor == target or not accounts._allowed_target(actor_role, row[1]) or
            db.execute('SELECT 1 FROM identity_archive WHERE username=?', (target,)).fetchone()):
        return False
    if row[1] == 'ADMIN' and not accounts._another_admin(db, target):
        return False
    if db.execute("SELECT 1 FROM jobs WHERE actor_id=? AND status IN ('QUEUED','RUNNING')",
                  (target,)).fetchone():
        return False
    stamp = previous._stamp()
    # Sobrescribimos verificadores por valores aleatorios sin contraseña recuperable.
    db.execute('UPDATE users SET enabled=0,password_salt=?,password_digest=? WHERE username=?',
               (secrets.token_bytes(16), secrets.token_bytes(32), target))
    for table in AUTH_TABLES:
        db.execute(f'DELETE FROM {table} WHERE username=?', (target,))
    db.execute("UPDATE profiles SET display_name='',email='',updated_at_utc=? WHERE username=?",
               (stamp, target))
    if version >= 6:
        db.execute('DELETE FROM identity_idle_policy WHERE username=?',(target,))
    db.execute('INSERT INTO identity_archive VALUES (?,?,?,?,?)',
               (target, row[1], row[0], stamp, actor))
    db.execute('INSERT INTO audit_events(event_type,observed_at_utc,details_json) VALUES (?,?,?)',
               ('ACCOUNT_ARCHIVED', stamp, json.dumps({'actor': actor, 'target': target})))
    return True


def archive_account(directory, actor, password, code, key, target, *, _binding=None):
    """Retirar de forma irreversible con revalidación de sesión y MFA en la escritura."""
    path = storage._directory(directory, create=False)
    # La operación de archivado habilita borrado seguro y comprueba el esquema admitido antes de modificar los registros.
    with closing(storage._connect(path, readonly=False)) as db:
        db.execute('PRAGMA secure_delete=ON')
        db.execute('BEGIN IMMEDIATE')
        try:
            if previous.current_version(db) not in (VERSION, 6, 7) or not accounts._session_bound(db, actor, 'accounts:enable', _binding):
                db.execute('ROLLBACK')
                return False
            validate(db)
            role = accounts._reauth(db, actor, password, code, key, 'accounts:enable')
            result = _archive(db, actor, role, target)
            validate(db)
            db.execute('COMMIT')
            return result
        except BaseException:
            db.execute('ROLLBACK')
            raise
