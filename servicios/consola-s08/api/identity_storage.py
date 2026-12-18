"""Migración candidata v4: asignaciones explícitas sin modificar la autorización activa."""
from contextlib import closing
from datetime import datetime, timezone

from . import storage

VERSION = 4
SUPPORTED_VERSIONS = (4, 5, 6, 7)
SECURITY_TABLES = ("identity_mfa_rotation", "identity_session_context", "identity_profile_options", "identity_password_changes", "identity_admin_enrollment", "identity_recovery", "identity_attempts", "identity_mfa")
TABLES = storage.TABLES_V3 | {"identity_roles", *SECURITY_TABLES}
# No alteramos las restricciones del rol legado ni sus consumidores protegidos.
# La tabla nueva no es una fuente de autorización hasta integrar la autenticación v4.
DDL = (
    "ALTER TABLE schema_migrations RENAME TO schema_migrations_v3",
    """CREATE TABLE schema_migrations (
        version INTEGER PRIMARY KEY CHECK(version BETWEEN 1 AND 4),
        applied_at_utc TEXT NOT NULL)""",
    "INSERT INTO schema_migrations SELECT * FROM schema_migrations_v3",
    "DROP TABLE schema_migrations_v3",
    """CREATE TABLE identity_roles (
        username TEXT PRIMARY KEY NOT NULL REFERENCES users(username) ON DELETE CASCADE,
        application_role TEXT NOT NULL CHECK(application_role IN
            ('VIEWER','OPERATOR','SUPPORT','AUDITOR','ADMIN','MASTER')),
        assigned_at_utc TEXT NOT NULL)""",
    # Custodiamos solo ciphertext autenticado, verificadores y contadores de seguridad.
    """CREATE TABLE identity_mfa (
        username TEXT PRIMARY KEY NOT NULL REFERENCES users(username) ON DELETE CASCADE,
        encrypted_seed BLOB NOT NULL CHECK(length(encrypted_seed)=48),
        confirmed INTEGER NOT NULL CHECK(confirmed IN (0,1)),
        last_counter INTEGER NOT NULL CHECK(last_counter>=-1),
        pending_until INTEGER NOT NULL CHECK(pending_until>=0),
        CHECK((confirmed=0 AND last_counter=-1 AND pending_until>0) OR
              (confirmed=1 AND last_counter>=0 AND pending_until=0)))""",
    """CREATE TABLE identity_attempts (
        username TEXT PRIMARY KEY NOT NULL REFERENCES users(username) ON DELETE CASCADE,
        window_start INTEGER NOT NULL CHECK(window_start>=0),
        attempts INTEGER NOT NULL CHECK(attempts BETWEEN 1 AND 5))""",
    """CREATE TABLE identity_recovery (
        username TEXT NOT NULL REFERENCES identity_mfa(username) ON DELETE CASCADE,
        digest BLOB NOT NULL CHECK(length(digest)=32),
        PRIMARY KEY(username,digest))""",
    # Vinculamos la evidencia de autenticación al token, sin duplicar secretos.
    """CREATE TABLE identity_session_context (
        token_digest BLOB PRIMARY KEY NOT NULL REFERENCES sessions(token_digest) ON DELETE CASCADE,
        factor TEXT NOT NULL CHECK(factor IN ('password','totp','recovery')))""",
    # El candidato de renovación queda ligado a la sesión iniciadora; revocarla cancela el alta.
    """CREATE TABLE identity_mfa_rotation (
        username TEXT PRIMARY KEY NOT NULL REFERENCES users(username) ON DELETE CASCADE,
        token_digest BLOB NOT NULL REFERENCES sessions(token_digest) ON DELETE CASCADE,
        encrypted_seed BLOB NOT NULL CHECK(length(encrypted_seed)=48),
        expires_at INTEGER NOT NULL CHECK(expires_at>0))""",
    # La foto se reconstruye como PNG acotado y permanece fuera del repositorio.
    """CREATE TABLE identity_profile_options (
        username TEXT PRIMARY KEY NOT NULL REFERENCES users(username) ON DELETE CASCADE,
        theme TEXT NOT NULL DEFAULT 'system' CHECK(theme IN ('system','light','dark')),
        photo BLOB CHECK(photo IS NULL OR length(photo) BETWEEN 1 AND 300000))""",
    # Las restricciones de acceso temporal se conservan fuera de los verificadores.
    """CREATE TABLE identity_password_changes (
        username TEXT PRIMARY KEY NOT NULL REFERENCES users(username) ON DELETE CASCADE)""",
    """CREATE TABLE identity_admin_enrollment (
        username TEXT PRIMARY KEY NOT NULL REFERENCES users(username) ON DELETE CASCADE)""",
)


def _stamp():
    """Mantener marcas UTC coherentes con la persistencia existente."""
    return datetime.now(timezone.utc).isoformat()


def _validate(db, version):
    """Comprobar identidad, esquema exacto, integridad, claves e historial en transacción."""
    if (db.execute("PRAGMA application_id").fetchone()[0] != storage.APPLICATION_ID
            or db.execute("PRAGMA user_version").fetchone()[0] != version):
        raise ValueError("IDENTITY_SCHEMA_REQUIRED")
    tables = {r[0] for r in db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    if tables != (TABLES if version == VERSION else storage.TABLES_V3):
        raise ValueError("IDENTITY_TABLES_INVALID")
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("IDENTITY_INTEGRITY_ERROR")
    if db.execute("PRAGMA foreign_key_check").fetchall():
        raise ValueError("IDENTITY_FOREIGN_KEY_ERROR")
    if db.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall() != [
            (v,) for v in range(1, version + 1)]:
        raise ValueError("IDENTITY_MIGRATION_HISTORY_INVALID")
    if version == VERSION and db.execute(
            "SELECT 1 FROM users u LEFT JOIN identity_roles r USING(username) "
            "WHERE r.username IS NULL LIMIT 1").fetchone():
        raise ValueError("IDENTITY_ASSIGNMENT_MISSING")


def current_version(db):
    """Reconocer únicamente los esquemas de identidad admitidos."""
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version not in SUPPORTED_VERSIONS or db.execute("PRAGMA application_id").fetchone()[0] != storage.APPLICATION_ID:
        raise ValueError("IDENTITY_SCHEMA_REQUIRED")
    return version


def validate_current(db):
    """Mantener la migración v4 histórica y validar v5 mediante su contrato."""
    version = current_version(db)
    if version == 4:
        _validate(db, 4)
    else:
        from . import identity_archive
        identity_archive.validate(db)
    return version


def is_archived(db, username):
    """Excluir identidades retiradas sin consultar tablas inexistentes en v4."""
    return current_version(db) in (5, 6, 7) and db.execute(
        "SELECT 1 FROM identity_archive WHERE username=?", (username,)).fetchone() is not None


def inspect(directory):
    """Devolver únicamente cantidades de una base candidata; nunca datos personales."""
    with closing(storage._connect(storage._directory(directory, create=False), readonly=True)) as db:
        db.execute("BEGIN")
        version = validate_current(db)
        counts = {role: number for role, number in db.execute(
            "SELECT application_role, count(*) FROM identity_roles GROUP BY application_role")}
        return {"schema_version": version, "roles": counts,
                "users": db.execute("SELECT count(*) FROM users").fetchone()[0],
                "network_mutations_authorized": False}


def migrate_v4(directory):
    """Migrar explícitamente una base aislada; conservar filas y evitar promociones."""
    path = storage._directory(directory, create=False)
    # La migración v4 conserva los roles previos y confirma el nuevo esquema únicamente tras validarlo.
    with closing(storage._connect(path, readonly=False)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == VERSION:
                _validate(db, VERSION)
            else:
                _validate(db, 3)
                # Copiamos exclusivamente los roles existentes, incluso de cuentas deshabilitadas.
                for statement in DDL:
                    db.execute(statement)
                stamp = _stamp()
                db.execute("INSERT INTO identity_roles SELECT username,role,? FROM users", (stamp,))
                db.execute("INSERT INTO schema_migrations VALUES (4,?)", (stamp,))
                db.execute("INSERT INTO audit_events(event_type,observed_at_utc,details_json) "
                           "VALUES (?,?,?)", ("STORAGE_MIGRATED", stamp, '{"schema_version":4}'))
                db.execute("PRAGMA user_version=4")
                _validate(db, VERSION)
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
    return inspect(directory)


def rollback_v4(directory):
    """Revertir solo asignaciones idénticas al legado; conservar la auditoría de la transición."""
    path = storage._directory(directory, create=False)
    with closing(storage._connect(path, readonly=False)) as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            _validate(db, VERSION)
            # Impedimos degradar cuentas nuevas o perder permisos distintos del esquema v3.
            if db.execute("SELECT 1 FROM identity_roles r JOIN users u USING(username) "
                          "WHERE r.application_role != u.role LIMIT 1").fetchone():
                raise ValueError("IDENTITY_ROLLBACK_REQUIRES_RESTORE")
            # Una reversión lógica jamás descarta material de autenticación o intentos.
            if any(db.execute("SELECT 1 FROM " + table + " LIMIT 1").fetchone()
                   for table in SECURITY_TABLES):
                raise ValueError("IDENTITY_ROLLBACK_REQUIRES_RESTORE")
            for table in SECURITY_TABLES:
                db.execute("DROP TABLE " + table)
            db.execute("DROP TABLE identity_roles")
            db.execute("ALTER TABLE schema_migrations RENAME TO schema_migrations_v4")
            db.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY "
                       "CHECK(version BETWEEN 1 AND 3), applied_at_utc TEXT NOT NULL)")
            db.execute("INSERT INTO schema_migrations SELECT * FROM schema_migrations_v4 WHERE version<=3")
            db.execute("DROP TABLE schema_migrations_v4")
            db.execute("INSERT INTO audit_events(event_type,observed_at_utc,details_json) "
                       "VALUES (?,?,?)", ("STORAGE_ROLLED_BACK", _stamp(), '{"schema_version":3}'))
            db.execute("PRAGMA user_version=3")
            _validate(db, 3)
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
    return storage.inspect(directory)
