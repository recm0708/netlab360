"""Renovación de TOTP vinculada a la sesión y aprovisionamiento local del autenticador."""
import base64
from dataclasses import dataclass, field
from urllib.parse import quote, urlencode

from . import identity_accounts as accounts, identity_mfa as mfa
from . import identity_sessions as sessions, identity_totp as totp, security


@dataclass(frozen=True)
class Enrollment:
    """El URI es un secreto; excluirlo de repr y de cualquier registro HTTP."""
    uri: str = field(repr=False)
    expires_at: int


def provisioning_uri(username, seed):
    """Construir el URI otpauth para QR local; jamás enviarlo a un proveedor remoto."""
    security.validate_username(username)
    if type(seed) is not bytes or len(seed) != 20:
        raise ValueError('MFA_SEED_INVALID')
    params = {'secret': base64.b32encode(seed).decode('ascii'), 'issuer': 'NETLAB360',
              'algorithm': 'SHA1', 'digits': str(totp.DIGITS), 'period': str(totp.PERIOD)}
    return 'otpauth://totp/' + quote('NETLAB360:' + username, safe=':') + '?' + urlencode(params)


def start(directory, token, csrf, password, current_code, key):
    """Preparar un factor nuevo solo tras reautenticación; conservar el factor vigente."""
    # El factor candidato se vincula a la sesión reautenticada y no reemplaza todavía al factor activo.
    with mfa.transaction(directory) as db:
        actor = sessions.authorized(db, token, 'mfa:manage:self', csrf=csrf, require_csrf=True)
        if actor is None:
            return None
        username = actor['username']
        if accounts._reauth(db, username, password, current_code, key, 'mfa:manage:self') is None:
            return None
        now = mfa._now()
        # El candidato está ligado a la sesión que lo inició y no sustituye al factor activo.
        seed = totp.new_seed()
        encrypted = mfa.seal(key, username, seed)
        db.execute('INSERT INTO identity_mfa_rotation VALUES (?,?,?,?) '
                   'ON CONFLICT(username) DO UPDATE SET token_digest=excluded.token_digest,'
                   'encrypted_seed=excluded.encrypted_seed,expires_at=excluded.expires_at',
                   (username, sessions.digest(token), encrypted, now+mfa.ENROLL_TTL))
        accounts._audit(db, 'MFA_ROTATION_STARTED', username, username)
        return Enrollment(provisioning_uri(username, seed), now+mfa.ENROLL_TTL)


def confirm(directory, token, csrf, password, new_code, key):
    """Confirmar el nuevo TOTP y sustituir factor, recuperación y sesiones atómicamente."""
    # La rotación confirma el factor pendiente de esa sesión, renueva los códigos de recuperación y revoca sesiones previas.
    with mfa.transaction(directory) as db:
        actor = sessions.authorized(db, token, 'mfa:manage:self', csrf=csrf, require_csrf=True)
        if actor is None:
            return None
        username = actor['username']
        now = mfa._now()
        pending = db.execute('SELECT encrypted_seed,expires_at FROM identity_mfa_rotation '
                             'WHERE username=? AND token_digest=?', (username, sessions.digest(token))).fetchone()
        if pending is None:
            return None
        if now >= pending[1]:
            db.execute('DELETE FROM identity_mfa_rotation WHERE username=?', (username,))
            accounts._audit(db, 'MFA_ROTATION_EXPIRED', username, username)
            return None
        if not mfa._attempt(db, username, now):
            return None
        row = accounts._account(db, username)
        counter = None
        if mfa._verified_password(row, password):
            counter = totp.matching_counter(mfa.unseal(key, username, pending[0]), new_code, now=now)
        if counter is None:
            accounts._audit(db, 'MFA_ROTATION_FAILED', username, username)
            return None
        # Una confirmación válida habilita el nuevo factor sin una ventana sin MFA.
        db.execute('INSERT INTO identity_mfa VALUES (?,?,1,?,0) ON CONFLICT(username) '
                   'DO UPDATE SET encrypted_seed=excluded.encrypted_seed,confirmed=1,'
                   'last_counter=excluded.last_counter,pending_until=0', (username, pending[0], counter))
        codes = mfa._recovery_codes(db, username)
        db.execute('DELETE FROM identity_attempts WHERE username=?', (username,))
        db.execute('DELETE FROM identity_mfa_rotation WHERE username=?', (username,))
        mfa.revoke(db, username)
        accounts._audit(db, 'MFA_ROTATION_CONFIRMED', username, username)
        return codes


def cancel(directory, token, csrf):
    """Cancelar únicamente el candidato propio; conservar factor y códigos vigentes."""
    with mfa.transaction(directory) as db:
        actor = sessions.authorized(db, token, 'mfa:manage:self', csrf=csrf, require_csrf=True)
        if actor is None:
            return False
        username = actor['username']
        changed = db.execute('DELETE FROM identity_mfa_rotation WHERE username=? AND token_digest=?',
                             (username, sessions.digest(token))).rowcount
        if changed:
            accounts._audit(db, 'MFA_ROTATION_CANCELLED', username, username)
        return changed == 1
