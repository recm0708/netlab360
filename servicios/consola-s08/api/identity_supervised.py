"""Recuperación MFA local, supervisada y sin rutas HTTP ni secretos persistidos de ensayo."""
from dataclasses import dataclass, field

from . import identity_accounts as accounts, identity_mfa as mfa, identity_totp as totp
from . import security

SUPERVISOR = 'local-supervisor'


@dataclass
class Recovery:
    """La preparación vive exclusivamente en memoria del proceso supervisor."""
    username: str
    expires_at: int
    seed: bytes = field(repr=False)
    binding: tuple = field(repr=False)
    used: bool = field(default=False, repr=False)


def _binding(db, username):
    """Limitar recuperación a cuentas con factor confirmado o alta privilegiada pendiente."""
    row = accounts._account(db, username)
    if row is None:
        return None
    pending = bool(db.execute('SELECT 1 FROM identity_admin_enrollment WHERE username=?', (username,)).fetchone())
    temporary = bool(db.execute('SELECT 1 FROM identity_password_changes WHERE username=?', (username,)).fetchone())
    eligible = (row[2] and row[5]) or (not row[2] and (
        (row[3] == 'MASTER' and row[4] is not None and not row[5]) or
        (row[3] == 'ADMIN' and pending)))
    return (row, pending, temporary) if eligible else None


def prepare(directory, username, password, key):
    """Verificar contraseña vigente y generar un factor candidato sin invalidar el anterior."""
    security.validate_username(username)
    mfa._cipher(key)
    with mfa.transaction(directory) as db:
        binding = _binding(db, username)
        now = mfa._now()
        if binding is None or not mfa._attempt(db, username, now):
            return None
        if not mfa._verified_password(binding[0], password):
            accounts._audit(db, 'MFA_SUPERVISED_FAILED', SUPERVISOR, username)
            return None
        # La clave debe poder abrir el factor anterior; no simulamos recuperar una clave perdida.
        if binding[0][4] is not None:
            mfa.unseal(key, username, binding[0][4])
        accounts._audit(db, 'MFA_SUPERVISED_STARTED', SUPERVISOR, username)
        return Recovery(username, now+mfa.ENROLL_TTL, totp.new_seed(), binding)


def confirm(directory, pending, password, code, key):
    """Sustituir MFA y códigos solo después de un TOTP nuevo y revalidación de la cuenta."""
    if type(pending) is not Recovery or pending.used:
        return None
    username = pending.username
    # La recuperación supervisada contrasta la vinculación vigente, el plazo y los factores sin cambiar rol ni contraseña.
    with mfa.transaction(directory) as db:
        now = mfa._now()
        binding = _binding(db, username)
        if binding is None or binding != pending.binding or now >= pending.expires_at or not mfa._attempt(db, username, now):
            return None
        if binding[0][4] is not None:
            mfa.unseal(key, username, binding[0][4])
        counter = None
        if mfa._verified_password(binding[0], password):
            counter = totp.matching_counter(pending.seed, code, now=now)
        if counter is None:
            accounts._audit(db, 'MFA_SUPERVISED_FAILED', SUPERVISOR, username)
            return None
        # Conservamos rol y contraseña, incluida cualquier obligación de sustitución.
        db.execute('INSERT INTO identity_mfa VALUES (?,?,1,?,0) ON CONFLICT(username) DO UPDATE SET '
                   'encrypted_seed=excluded.encrypted_seed,confirmed=1,last_counter=excluded.last_counter,pending_until=0',
                   (username, mfa.seal(key, username, pending.seed), counter))
        db.execute('UPDATE users SET enabled=1 WHERE username=?', (username,))
        db.execute('DELETE FROM identity_admin_enrollment WHERE username=?', (username,))
        db.execute('DELETE FROM identity_attempts WHERE username=?', (username,))
        codes = mfa._recovery_codes(db, username)
        mfa.revoke(db, username)
        accounts._audit(db, 'MFA_SUPERVISED_CONFIRMED', SUPERVISOR, username)
    pending.used = True
    return codes


def cancel(directory, pending):
    """Registrar la cancelación local; la semilla candidata nunca llegó a SQLite."""
    if type(pending) is not Recovery or pending.used:
        return
    pending.used = True
    with mfa.transaction(directory) as db:
        accounts._audit(db, 'MFA_SUPERVISED_CANCELLED', SUPERVISOR, pending.username)
