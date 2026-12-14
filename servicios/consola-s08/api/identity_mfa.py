"""Custodia candidata de TOTP, bootstrap local y consumo de recuperación."""
from contextlib import contextmanager, closing
import hashlib
import hmac
import json
import secrets
import time

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import identity_storage, identity_totp, identity_passwords as passwords, security, storage

MAX_ATTEMPTS = 5
WINDOW = 300
ENROLL_TTL = 600
RECOVERY_COUNT = 10


def _now():
    return int(time.time())


def _aad(username):
    """Vincular el ciphertext a la cuenta y al propósito de la clave."""
    security.validate_username(username)
    return b'NETLAB360/mfa/v1/' + username.encode('ascii')


def _cipher(key):
    """Exigir una clave externa de 256 bits; no derivarla de contraseñas."""
    if type(key) is not bytes or len(key) != 32:
        raise ValueError('MFA_KEY_INVALID')
    return AESGCM(key)


def seal(key, username, seed):
    """Proteger la semilla con nonce aleatorio y datos asociados por usuario."""
    if type(seed) is not bytes or len(seed) != 20:
        raise ValueError('MFA_SEED_INVALID')
    nonce = secrets.token_bytes(12)
    return nonce + _cipher(key).encrypt(nonce, seed, _aad(username))


def unseal(key, username, payload):
    """Rechazar ciphertext alterado, clave incorrecta o reasignación de cuenta."""
    if type(payload) is not bytes or len(payload) != 48:
        raise ValueError('MFA_CIPHERTEXT_INVALID')
    try:
        return _cipher(key).decrypt(payload[:12], payload[12:], _aad(username))
    except InvalidTag:
        raise ValueError('MFA_CIPHERTEXT_INVALID') from None


@contextmanager
def transaction(directory):
    """Serializar intentos, consumo y cambios; confirmar fallos de autenticación contabilizados."""
    path = storage._directory(directory, create=False)
    with closing(storage._connect(path, readonly=False)) as db:
        db.execute('BEGIN IMMEDIATE')
        try:
            identity_storage.current_version(db)
            yield db
            db.execute('COMMIT')
        except BaseException:
            db.execute('ROLLBACK')
            raise


def event(db, kind, username):
    """Registrar exclusivamente identificador de cuenta y evento controlado."""
    db.execute('INSERT INTO audit_events(event_type,observed_at_utc,details_json) VALUES (?,?,?)',
               (kind, identity_storage._stamp(), json.dumps({'username': username})))


def revoke(db, username):
    """Revocar sesiones dentro de la misma transacción que el cambio de seguridad."""
    db.execute('DELETE FROM sessions WHERE username=?', (username,))


def bootstrap_master(directory, username, password, key, *, must_change=False):
    """Alta inicial exclusivamente local; devolver semilla al consumidor interactivo una vez.

    No es una ruta HTTP. Una cuenta pendiente permanece deshabilitada. El futuro
    CLI debe verificar la identidad Unix y entregar la semilla sin registros.
    """
    security.validate_username(username)
    if type(must_change) is not bool:
        raise ValueError('INVALID_PASSWORD_MODE')
    passwords.require_permanent(username, password)
    salt = secrets.token_bytes(16)
    verifier = security.derive(password, salt, enrollment=True)
    seed = identity_totp.new_seed()
    encrypted = seal(key, username, seed)
    with transaction(directory) as db:
        # Nunca promover una identidad existente ni crear un segundo MASTER por este camino.
        if db.execute("SELECT 1 FROM identity_roles WHERE application_role='MASTER'").fetchone():
            raise ValueError('MASTER_ALREADY_EXISTS')
        if db.execute('SELECT 1 FROM users WHERE username=?', (username,)).fetchone():
            raise ValueError('USER_EXISTS')
        stamp = identity_storage._stamp()
        db.execute('INSERT INTO users VALUES (?,?,?,?,?,?)', (username, 'VIEWER', salt, verifier, 0, stamp))
        db.execute('INSERT INTO identity_roles VALUES (?,?,?)', (username, 'MASTER', stamp))
        db.execute('INSERT INTO identity_mfa VALUES (?,?,?,?,?)', (username, encrypted, 0, -1, _now()+ENROLL_TTL))
        # El bootstrap aleatorio deja el cambio obligatorio en la misma transacción.
        if must_change:
            db.execute('INSERT INTO identity_password_changes VALUES (?)', (username,))
        event(db, 'MASTER_BOOTSTRAP_PENDING', username)
    return seed


def bootstrap_generated_master(directory, username, key):
    """Preparar el alta local con contraseña aleatoria temporal y semilla única.

    El consumidor interactivo debe mostrar los secretos sin tee, historial ni
    evidencias. Esta función no emite una sesión ni habilita al titular.
    """
    password = passwords.generate()
    seed = bootstrap_master(directory, username, password, key, must_change=True)
    return password, seed


def _attempt(db, username, now):
    """Contabilizar cada intento de una cuenta conocida, incluso tras reiniciar el proceso."""
    row = db.execute('SELECT window_start,attempts FROM identity_attempts WHERE username=?', (username,)).fetchone()
    # Un retroceso del reloj no abre una ventana nueva.
    if row is None or now >= row[0]+WINDOW:
        db.execute('INSERT INTO identity_attempts VALUES (?,?,1) ON CONFLICT(username) DO UPDATE SET window_start=excluded.window_start,attempts=1', (username, now))
        return True
    if row[1] >= MAX_ATTEMPTS:
        return False
    db.execute('UPDATE identity_attempts SET attempts=attempts+1 WHERE username=?', (username,))
    return True


def _verified_password(row, password):
    """Reutilizar scrypt sin aceptar valores no válidos ni reflejar la entrada."""
    try:
        return hmac.compare_digest(security.derive(password, row[0]), row[1])
    except (ValueError, UnicodeError):
        return False


def _recovery_digest(code):
    """Los códigos tienen 128 bits aleatorios; conservar solo SHA-256 con dominio."""
    if type(code) is not str or len(code) != 32 or any(c not in '0123456789abcdef' for c in code):
        return None
    return hashlib.sha256(b'NETLAB360/recovery/v1/' + code.encode('ascii')).digest()


def _recovery_codes(db, username):
    """Generar un conjunto nuevo; los valores en claro solo se devuelven al titular."""
    codes = tuple(secrets.token_hex(16) for _ in range(RECOVERY_COUNT))
    db.execute('DELETE FROM identity_recovery WHERE username=?', (username,))
    db.executemany('INSERT INTO identity_recovery VALUES (?,?)', [(username, _recovery_digest(c)) for c in codes])
    return codes


def confirm_master(directory, username, password, code, key):
    """Confirmar el bootstrap pendiente con contraseña y TOTP; habilitar y revocar atómicamente."""
    security.validate_username(username)
    now = _now()
    # La confirmación de MASTER activa cuenta y factor, emite recuperación y revoca sesiones en la misma transacción.
    with transaction(directory) as db:
        row = db.execute('SELECT u.password_salt,u.password_digest,u.enabled,m.encrypted_seed,m.confirmed,m.last_counter,m.pending_until FROM users u JOIN identity_roles r USING(username) JOIN identity_mfa m USING(username) WHERE u.username=? AND r.application_role=\'MASTER\'', (username,)).fetchone()
        if row is None or row[2] or row[4] or now >= row[6] or not _attempt(db, username, now):
            return None
        counter = None
        if _verified_password(row, password):
            counter = identity_totp.matching_counter(unseal(key, username, row[3]), code, now=now, last_counter=row[5])
        if counter is None:
            event(db, 'MFA_CONFIRM_FAILED', username)
            return None
        db.execute('UPDATE identity_mfa SET confirmed=1,last_counter=?,pending_until=0 WHERE username=?', (counter, username))
        db.execute('UPDATE users SET enabled=1 WHERE username=?', (username,))
        codes = _recovery_codes(db, username)
        revoke(db, username)
        db.execute('DELETE FROM identity_attempts WHERE username=?', (username,))
        event(db, 'MASTER_MFA_CONFIRMED', username)
        return codes


def verify_factor(directory, username, password, code, key, *, recovery=False):
    """Verificar y consumir un segundo factor con contraseña; no emitir sesión ni conceder rol.

    El futuro servicio HTTP deberá unir la emisión de sesión a la verificación
    de credenciales y al estado vigente. Recuperación no sustituye TOTP para
    operaciones administrativas sensibles.
    """
    security.validate_username(username)
    now = _now()
    # La verificación consume el código de recuperación o avanza el contador TOTP en la misma escritura que la auditoría.
    with transaction(directory) as db:
        row = db.execute('SELECT u.password_salt,u.password_digest,m.encrypted_seed,m.last_counter FROM users u JOIN identity_mfa m USING(username) WHERE u.username=? AND u.enabled=1 AND m.confirmed=1', (username,)).fetchone()
        if row is None or not _attempt(db, username, now):
            return False
        verified = False
        if _verified_password(row, password):
            if recovery is True:
                digest = _recovery_digest(code)
                if digest is not None:
                    verified = db.execute('DELETE FROM identity_recovery WHERE username=? AND digest=?', (username, digest)).rowcount == 1
            elif recovery is False:
                counter = identity_totp.matching_counter(unseal(key, username, row[2]), code, now=now, last_counter=row[3])
                if counter is not None:
                    db.execute('UPDATE identity_mfa SET last_counter=? WHERE username=?', (counter, username))
                    verified = True
        if verified:
            db.execute('DELETE FROM identity_attempts WHERE username=?', (username,))
        event(db, ('RECOVERY_CODE_CONSUMED' if recovery else 'MFA_VERIFIED') if verified else 'MFA_FAILED', username)
        return verified
