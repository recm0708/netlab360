"""Custodiamos la clave MFA y ensayamos respaldos sin reemplazar la base activa."""
from contextlib import closing
import os
from pathlib import Path
import secrets
import sqlite3
import stat

from . import identity_mfa as mfa, identity_storage as persistence, storage

KEY_NAME = 'mfa.key'


def _key_path(directory):
    """Exigir un directorio privado, absoluto y sin componentes simbólicos."""
    storage._directory(directory, create=False)
    if directory.resolve(strict=True) != directory:
        raise ValueError('UNSAFE_MFA_KEY_PATH')
    return directory / KEY_NAME


def load_key(directory):
    """Leer exactamente 32 bytes de un archivo exclusivo del usuario de servicio."""
    path = _key_path(directory)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1 or info.st_size != 32):
            raise ValueError('UNSAFE_MFA_KEY')
        key = stream.read(33)
        if len(key) != 32:
            raise ValueError('MFA_KEY_INVALID')
        return key


def initialize_key(directory):
    """Crear una clave una sola vez; impedir reemplazar una clave perdida con MFA existente."""
    path = _key_path(directory)
    # La custodia verifica el esquema y que no existan registros MFA incompatibles antes de inicializar el procedimiento.
    with mfa.transaction(directory) as db:
        persistence.validate_current(db)
        if any(db.execute('SELECT 1 FROM '+table+' LIMIT 1').fetchone()
               for table in ('identity_mfa', 'identity_mfa_rotation')):
            raise ValueError('MFA_KEY_RECOVERY_REQUIRED')
        # O_EXCL impide sobrescribir una clave válida o un enlace preexistente.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(secrets.token_bytes(32))
            stream.flush()
            os.fsync(stream.fileno())
        dirfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(dirfd)
        finally:
            os.close(dirfd)
    return load_key(directory)


def verify_material(db, key):
    """Validar ciphertext de cada factor confirmado o pendiente sin devolver semillas."""
    mfa._cipher(key)
    count = 0
    for table in ('identity_mfa', 'identity_mfa_rotation'):
        for username, payload in db.execute('SELECT username,encrypted_seed FROM '+table):
            mfa.unseal(key, username, payload)
            count += 1
    return count


def snapshot(directory, destination, key):
    """Crear una copia SQLite consistente en una carpeta nueva; no copiar la clave."""
    source = storage._directory(directory, create=False)
    if (not destination.is_absolute() or destination.parent.resolve(strict=True) != destination.parent
            or destination == directory or directory in destination.parents):
        raise ValueError('UNSAFE_BACKUP_DESTINATION')
    storage._owned_directory(destination.parent, private=False)
    destination.mkdir(mode=0o700)
    target = destination / storage.DB_NAME
    # Reservamos el archivo sin sobrescritura; SQLite conserva las páginas mediante backup.
    fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    with closing(storage._connect(source, readonly=True)) as origin, closing(sqlite3.connect(target)) as copy:
        origin.backup(copy)
        version = persistence.validate_current(copy)
        factors = verify_material(copy, key)
    storage._owned_database(target)
    return {'schema_version': version, 'factors_verified': factors, 'key_copied': False}


def rehearse_restore(backup, destination, key):
    """Restaurar solo a otra carpeta y retirar sesiones y códigos de recuperación restaurados."""
    result = snapshot(backup, destination, key)
    with mfa.transaction(destination) as db:
        # No aceptamos tokens, códigos consumibles ni candidatos de renovación de una copia antigua.
        sessions = db.execute('DELETE FROM sessions').rowcount
        recovery = db.execute('DELETE FROM identity_recovery').rowcount
        persistence.validate_current(db)
        verify_material(db, key)
    return {**result, 'sessions_revoked': sessions, 'recovery_codes_invalidated': recovery,
            'operational_restore': False}
