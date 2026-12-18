"""Identidad persistente v7: conservamos generaciones, alias y factores; migración explícita."""
from contextlib import closing
import json

from . import identity_accounts as accounts, identity_archive as archive
from . import identity_custody as custody, identity_idle as idle
from . import identity_mfa as mfa, identity_passwords as passwords
from . import identity_sessions as sessions, identity_storage as persistence
from . import security, storage

VERSION = 7
TABLE = 'identity_names'
# El nombre inicial y la generación conservan la clave histórica de notificaciones.
# Reservamos también los alias anteriores; nunca se asignan a otra cuenta.
DDL = (
    'ALTER TABLE schema_migrations RENAME TO schema_migrations_v6',
    'CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY CHECK(version BETWEEN 1 AND 7), applied_at_utc TEXT NOT NULL)',
    'INSERT INTO schema_migrations SELECT * FROM schema_migrations_v6',
    'DROP TABLE schema_migrations_v6',
    """CREATE TABLE identity_names (
        username TEXT PRIMARY KEY NOT NULL,
        origin_username TEXT NOT NULL REFERENCES identity_names(username) DEFERRABLE INITIALLY DEFERRED,
        created_at_utc TEXT NOT NULL)""",
    'CREATE INDEX identity_names_origin ON identity_names(origin_username)',
    'INSERT INTO identity_names SELECT username,username,created_at_utc FROM users',
)
GUARDS = (
    """CREATE TRIGGER names_user_insert BEFORE INSERT ON users
        WHEN EXISTS(SELECT 1 FROM identity_names WHERE username=NEW.username)
        BEGIN SELECT RAISE(ABORT,'IDENTITY_NAME_RESERVED'); END""",
    """CREATE TRIGGER names_user_register AFTER INSERT ON users
        BEGIN INSERT INTO identity_names VALUES(NEW.username,NEW.username,NEW.created_at_utc); END""",
    """CREATE TRIGGER names_user_generation BEFORE UPDATE OF created_at_utc ON users
        WHEN OLD.created_at_utc!=NEW.created_at_utc
        BEGIN SELECT RAISE(ABORT,'IDENTITY_GENERATION_IMMUTABLE'); END""",
    """CREATE TRIGGER names_user_rename BEFORE UPDATE OF username ON users
        WHEN OLD.username!=NEW.username AND (
            NOT EXISTS(SELECT 1 FROM identity_names WHERE username=OLD.username)
            OR EXISTS(SELECT 1 FROM identity_names n WHERE n.username=NEW.username
                AND n.origin_username!=(SELECT origin_username FROM identity_names WHERE username=OLD.username)))
        BEGIN SELECT RAISE(ABORT,'IDENTITY_NAME_RESERVED'); END""",
    """CREATE TRIGGER names_user_alias AFTER UPDATE OF username ON users
        WHEN OLD.username!=NEW.username
        BEGIN INSERT INTO identity_names(username,origin_username,created_at_utc)
            SELECT NEW.username,origin_username,created_at_utc FROM identity_names WHERE username=OLD.username
            AND NOT EXISTS(SELECT 1 FROM identity_names WHERE username=NEW.username); END""",
    """CREATE TRIGGER names_user_delete BEFORE DELETE ON users
        BEGIN SELECT RAISE(ABORT,'IDENTITY_ARCHIVE_REQUIRED'); END""",
    """CREATE TRIGGER names_record_update BEFORE UPDATE ON identity_names
        BEGIN SELECT RAISE(ABORT,'IDENTITY_ALIAS_IMMUTABLE'); END""",
    """CREATE TRIGGER names_record_delete BEFORE DELETE ON identity_names
        BEGIN SELECT RAISE(ABORT,'IDENTITY_ALIAS_IMMUTABLE'); END""",
)
# Actualizamos únicamente las referencias acreditadas por el inventario v6; la historia no se reescribe.
USER_REFS = frozenset({'identity_admin_enrollment','identity_archive','identity_attempts',
    'identity_idle_policy','identity_mfa','identity_mfa_rotation','identity_password_changes',
    'identity_profile_options','identity_roles','profiles','sessions'})
MOVE = ('identity_roles','profiles','identity_profile_options','identity_password_changes',
        'identity_admin_enrollment','identity_idle_policy','identity_attempts','identity_recovery')


def version(db):
    """Reconocemos la versión a partir de SQLite, no de valores proporcionados por un cliente."""
    return db.execute('PRAGMA user_version').fetchone()[0]


def validate_rows(db):
    """Verificamos guardas y que cada generación tenga exactamente una cuenta actual o archivada."""
    expected = {s.split()[2] for s in GUARDS}
    actual = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
    if not expected <= actual:
        raise ValueError('IDENTITY_NAME_GUARDS_MISSING')
    # Un alias raíz debe existir, apuntar a sí mismo y conservar la misma generación en todos sus alias.
    if db.execute("""SELECT 1 FROM identity_names n LEFT JOIN identity_names o ON o.username=n.origin_username
        WHERE o.username IS NULL OR o.origin_username!=o.username OR o.created_at_utc!=n.created_at_utc LIMIT 1""").fetchone():
        raise ValueError('IDENTITY_ALIAS_INVALID')
    if db.execute("""SELECT 1 FROM users u LEFT JOIN identity_names n USING(username)
        WHERE n.username IS NULL OR n.created_at_utc!=u.created_at_utc LIMIT 1""").fetchone():
        raise ValueError('IDENTITY_GENERATION_INVALID')
    if db.execute("""SELECT n.origin_username FROM identity_names n LEFT JOIN users u USING(username)
        GROUP BY n.origin_username HAVING count(u.username)!=1 LIMIT 1""").fetchone():
        raise ValueError('IDENTITY_PRINCIPAL_INVALID')
    for username, origin in db.execute('SELECT username,origin_username FROM identity_names'):
        security.validate_username(username)
        security.validate_username(origin)


def migrate_v7(directory, key):
    """Migramos únicamente una base v6 verificada y comprobamos todos los factores antes de confirmar."""
    path = storage._directory(directory, create=False)
    # Ejecutamos la migración dentro de una transacción exclusiva y
    # preservamos la integridad de los factores autenticadores.
    with closing(storage._connect(path, readonly=False)) as db:
        db.execute('BEGIN IMMEDIATE')
        # Verificamos esquema, archivo e integridad MFA antes de confirmar la
        # nueva versión; revertimos ante cualquier fallo.
        try:
            before = version(db)
            if before not in (6, VERSION):
                raise ValueError('IDENTITY_NAMES_REQUIRES_V6')
            archive.validate(db)
            factors = custody.verify_material(db,key)
            if before == 6:
                for sql in (*DDL,*GUARDS):
                    db.execute(sql)
                stamp = persistence._stamp()
                db.execute('INSERT INTO schema_migrations VALUES (?,?)',(VERSION,stamp))
                db.execute('INSERT INTO audit_events(event_type,observed_at_utc,details_json) VALUES (?,?,?)',
                           ('STORAGE_MIGRATED',stamp,json.dumps({'schema_version':VERSION})))
                db.execute('PRAGMA user_version=7')
            archive.validate(db)
            if custody.verify_material(db,key)!=factors:
                raise ValueError('IDENTITY_FACTOR_COUNT_CHANGED')
            count = db.execute('SELECT count(*) FROM identity_names').fetchone()[0]
            db.execute('COMMIT')
        except BaseException:
            db.execute('ROLLBACK')
            raise
    return {'schema_version':VERSION,'aliases':count,'factors_verified':factors}


def principal(db, username):
    """Devolvemos la identidad estable compatible con la clave previa, solo para cuentas actuales."""
    row = db.execute('SELECT created_at_utc FROM users WHERE username=?',(username,)).fetchone()
    if row is None:
        raise ValueError('IDENTITY_PRINCIPAL_UNKNOWN')
    if version(db)<VERSION:
        return username,row[0]
    found = db.execute('SELECT origin_username,created_at_utc FROM identity_names WHERE username=?',(username,)).fetchone()
    if found is None or found[1]!=row[0]:
        raise ValueError('IDENTITY_PRINCIPAL_INVALID')
    return tuple(found)


def aliases(db, username):
    """Conservamos la pertenencia del historial sin modificar el nombre registrado en cada evento."""
    origin, stamp = principal(db,username)
    if version(db)<VERSION:
        return (username,)
    return tuple(r[0] for r in db.execute('SELECT username FROM identity_names WHERE origin_username=? AND created_at_utc=? ORDER BY username',(origin,stamp)))


def reserved(db, username):
    """La creación de cuentas no puede tomar un alias de una generación previa."""
    if version(db)<VERSION:
        return False
    return db.execute('SELECT 1 FROM identity_names WHERE username=?',(username,)).fetchone() is not None


def _check_references(db):
    """Bloqueamos referencias nuevas o desconocidas antes de cambiar una clave primaria."""
    actual=set()
    mfa_refs=set()
    for table, in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
        quoted='"'+table.replace('"','""')+'"'
        for fk in db.execute('PRAGMA foreign_key_list('+quoted+')'):
            if fk[2]=='users':
                if fk[3:5]!=('username','username'):
                    raise ValueError('IDENTITY_FOREIGN_KEY_UNKNOWN')
                actual.add(table)
            if fk[2]=='identity_mfa':
                if table!='identity_recovery' or fk[3:5]!=('username','username'):
                    raise ValueError('IDENTITY_MFA_REFERENCE_UNKNOWN')
                mfa_refs.add(table)
    if actual!=USER_REFS or mfa_refs!={'identity_recovery'}:
        raise ValueError('IDENTITY_FOREIGN_KEY_INVENTORY_CHANGED')


def rename_self(directory, token, csrf, password, code, key, new_username):
    """Núcleo privado de cambio propio: revalidamos sesión, factor y referencias en una sola escritura.

    No registramos todavía una ruta HTTP: la coordinación de ejecutores externos se integra aparte.
    """
    security.validate_username(new_username)
    # Validamos sesión, titularidad, unicidad y trabajos pendientes antes de
    # autorizar el cambio de nombre de la identidad.
    with mfa.transaction(directory) as db:
        if version(db)!=VERSION:
            return False
        actor = sessions.authorized(db,token,'profile:write:self',csrf=csrf,require_csrf=True)
        if actor is None:
            return False
        old = actor['username']
        if old==new_username or not passwords.meets_policy(new_username,password):
            return False
        origin, stamp = principal(db,old)
        prior = db.execute('SELECT origin_username,created_at_utc FROM identity_names WHERE username=?',(new_username,)).fetchone()
        if (prior is not None and tuple(prior)!=(origin,stamp)) or db.execute('SELECT 1 FROM users WHERE username=?',(new_username,)).fetchone():
            return False
        # No cambiamos el titular de trabajos locales que siguen ejecutándose.
        names = aliases(db,old)
        if db.execute('SELECT 1 FROM jobs WHERE actor_id IN ('+','.join('?' for _ in names)+") AND status IN ('QUEUED','RUNNING') LIMIT 1",names).fetchone():
            return False
        archive.validate(db)
        _check_references(db)
        if accounts._reauth(db,old,password,code,key,'profile:write:self')!=actor['role']:
            return False
        # Revocamos sesiones y renovaciones pendientes. Las semillas confirmadas se recifran con el nuevo AAD.
        encrypted = db.execute('SELECT encrypted_seed FROM identity_mfa WHERE username=?',(old,)).fetchone()
        resealed = mfa.seal(key,new_username,mfa.unseal(key,old,encrypted[0])) if encrypted else None
        mfa.revoke(db,old)
        if db.execute('SELECT 1 FROM identity_mfa_rotation WHERE username=?',(old,)).fetchone():
            raise ValueError('IDENTITY_ROTATION_NOT_REVOKED')
        # Las referencias NO ACTION se difieren solo hasta confirmar esta transacción; nunca desactivamos FK.
        db.execute('PRAGMA defer_foreign_keys=ON')
        db.execute('UPDATE users SET username=? WHERE username=?',(new_username,old))
        if encrypted:
            db.execute('UPDATE identity_mfa SET username=?,encrypted_seed=? WHERE username=?',(new_username,resealed,old))
        for table in MOVE:
            db.execute('UPDATE '+table+' SET username=? WHERE username=?',(new_username,old))
        if principal(db,new_username)!=(origin,stamp):
            raise ValueError('IDENTITY_PRINCIPAL_CHANGED')
        db.execute('INSERT INTO audit_events(event_type,observed_at_utc,details_json) VALUES (?,?,?)',
                   ('ACCOUNT_USERNAME_CHANGED',persistence._stamp(),json.dumps({'actor':old,'target':new_username})))
        archive.validate(db)
        custody.verify_material(db,key)
        return True
