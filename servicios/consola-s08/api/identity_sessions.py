"""Sesiones candidatas v4: emisión atómica y autorización por alcance efectivo."""
from contextlib import closing
import base64
import hashlib
import hmac
import re
import secrets

from . import identity_mfa as mfa, identity_policy as policy, identity_totp as totp
from . import identity_accounts as accounts, identity_storage as persistence, security, storage

TTL, IDLE, GRACE = 8 * 3600, 300, 60
RESTRICTED_TTL = 600
TOKEN = re.compile(r'[A-Za-z0-9_-]{43}\Z')


def digest(value):
    """Aceptar únicamente comprobantes opacos de longitud canónica."""
    return hashlib.sha256(value.encode('ascii')).digest() if type(value) is str and TOKEN.fullmatch(value) else None


def csrf_for(token):
    """Separar el comprobante de escritura del token de sesión mediante HMAC."""
    return base64.urlsafe_b64encode(hmac.digest(token.encode('ascii'), b'NETLAB360/session-csrf/v4', 'sha256')).decode('ascii').rstrip('=')


def _read(directory):
    """Abrir una conexión de lectura para verificar el estado vigente sin renovar actividad."""
    return storage._connect(storage._directory(directory, create=False), readonly=True)


def _scope(db, row):
    """Calcular el alcance en cada consulta; nunca confiar en el rol legado."""
    username, role, factor, confirmed = row
    if role not in policy.ROLES or (role in policy.PRIVILEGED and not confirmed):
        return None
    if confirmed and factor not in ('totp', 'recovery'):
        return None
    if not confirmed and factor != 'password':
        return None
    # La recuperación no concede permisos normales, aunque también exista cambio obligatorio.
    if factor == 'recovery':
        return 'RECOVERY_REQUIRED'
    if db.execute('SELECT 1 FROM identity_password_changes WHERE username=?', (username,)).fetchone():
        return 'PASSWORD_CHANGE_REQUIRED'
    return 'FULL'


def _lookup(db, token, now):
    """Exigir una sesión v4, cuenta habilitada, MFA vigente y plazos coherentes."""
    if db.execute('PRAGMA user_version').fetchone()[0] != persistence.VERSION or db.execute('PRAGMA application_id').fetchone()[0] != storage.APPLICATION_ID:
        raise ValueError('IDENTITY_SCHEMA_REQUIRED')
    key = digest(token)
    if key is None:
        return None
    row = db.execute('SELECT s.username,r.application_role,x.factor,COALESCE(m.confirmed,0),'
                     's.csrf_digest,s.created_at,s.expires_at FROM sessions s '
                     'JOIN identity_session_context x USING(token_digest) JOIN users u USING(username) '
                     'JOIN identity_roles r USING(username) LEFT JOIN identity_mfa m USING(username) '
                     'WHERE s.token_digest=? AND u.enabled=1 AND s.created_at<=? AND s.expires_at>?',
                     (key, now, now)).fetchone()
    # Las filas heredadas no cuentan con contexto v4 y no son autenticación válida.
    if row is None or not hmac.compare_digest(digest(csrf_for(token)), row[4]):
        return None
    scope = _scope(db, row[:4])
    if scope is None or row[6] > row[5] + (TTL if scope == 'FULL' else RESTRICTED_TTL):
        return None
    return row, scope


def _snapshot(found, token, now):
    """Exponer estado mínimo, sin verificadores, semillas ni identidad Unix."""
    row, scope = found
    limit = TTL if scope == 'FULL' else RESTRICTED_TTL
    return {'username': row[0], 'role': row[1], 'scope': scope,
            'mfa_verified': row[2] == 'totp', 'csrf_token': csrf_for(token),
            'expires_at': row[6], 'warning_at': max(row[5], row[6]-GRACE),
            'absolute_expires_at': row[5]+limit, 'server_now': now,
            'network_mutations_authorized': False}


def login(directory, username, password, code, key, *, recovery=False):
    """Verificar contraseña y factor, consumirlo y emitir sesión en una sola transacción."""
    if type(recovery) is not bool:
        return None
    try:
        security.validate_username(username)
    except (TypeError, ValueError):
        return None
    now = mfa._now()
    with mfa.transaction(directory) as db:
        row = accounts._account(db, username)
        if row is None:
            # Conservamos un coste comparable para identificadores desconocidos.
            mfa._verified_password((b'\0'*16, b'\0'*32), password)
            return None
        if not mfa._attempt(db, username, now):
            return None
        valid = mfa._verified_password(row, password)
        factor = 'password'
        # No habilitamos cuentas pendientes desde login ni consumimos un factor sin contraseña.
        if valid and row[2] and row[3] in policy.ROLES:
            if row[5]:
                valid = False
                if recovery:
                    candidate = mfa._recovery_digest(code)
                    if candidate is not None:
                        valid = db.execute('DELETE FROM identity_recovery WHERE username=? AND digest=?', (username, candidate)).rowcount == 1
                        factor = 'recovery'
                else:
                    counter = totp.matching_counter(mfa.unseal(key, username, row[4]), code, now=now, last_counter=row[6])
                    if counter is not None:
                        db.execute('UPDATE identity_mfa SET last_counter=? WHERE username=?', (counter, username))
                        valid, factor = True, 'totp'
            elif recovery or code not in (None, '') or row[3] in policy.PRIVILEGED:
                valid = False
        else:
            valid = False
        if not valid:
            mfa.event(db, 'LOGIN_FAILED', username)
            return None
        scope = _scope(db, (username, row[3], factor, bool(row[5])))
        if scope is None:
            return None
        # Una sola sesión por cuenta; los contextos se eliminan por FK al revocar.
        token = secrets.token_urlsafe(32)
        expiry = now + (IDLE+GRACE if scope == 'FULL' else RESTRICTED_TTL)
        db.execute('DELETE FROM sessions WHERE expires_at<=? OR username=?', (now, username))
        db.execute('INSERT INTO sessions VALUES (?,?,?,?,?)', (digest(token), username, digest(csrf_for(token)), now, expiry))
        db.execute('INSERT INTO identity_session_context VALUES (?,?)', (digest(token), factor))
        db.execute('DELETE FROM identity_attempts WHERE username=?', (username,))
        mfa.event(db, 'LOGIN_RECOVERY_RESTRICTED' if factor == 'recovery' else 'LOGIN_ACCEPTED', username)
        found = _lookup(db, token, now)
        if found is None:
            raise RuntimeError('SESSION_POSTCONDITION')
        return {'token': token, **_snapshot(found, token, now)}


def resume(directory, token):
    """Consultar estado para reanudación sin prolongar vigencia ni ampliar alcance."""
    now = mfa._now()
    with closing(_read(directory)) as db:
        db.execute('BEGIN')
        found = _lookup(db, token, now)
        return _snapshot(found, token, now) if found else None


def authorized(db, token, permission, *, csrf=None, require_csrf=False):
    """Comprobar permiso dentro de la transacción del consumidor, con denegación por defecto."""
    now = mfa._now()
    found = _lookup(db, token, now)
    if found is None:
        return None
    row, scope = found
    if require_csrf and (digest(csrf) is None or not hmac.compare_digest(digest(csrf), row[4])):
        return None
    if scope == 'RECOVERY_REQUIRED' or (scope != 'FULL' and permission != 'password:change:self'):
        return None
    if not policy.allows(row[1], permission, mfa_verified=row[2] == 'totp'):
        return None
    return _snapshot(found, token, now)


def resolve(directory, token, permission, *, csrf=None, require_csrf=False):
    """Resolver una autorización explícita; no existe permiso operacional por defecto."""
    with closing(_read(directory)) as db:
        db.execute('BEGIN')
        return authorized(db, token, permission, csrf=csrf, require_csrf=require_csrf)


def touch(directory, token, csrf, *, confirmed=False):
    """Renovar solo sesiones completas; conservar aviso y límite absoluto."""
    now = mfa._now()
    with mfa.transaction(directory) as db:
        found = _lookup(db, token, now)
        if found is None or digest(csrf) is None or not hmac.compare_digest(digest(csrf), found[0][4]):
            return None
        row, scope = found
        if scope == 'FULL' and (confirmed is True or now < row[6]-GRACE):
            expiry = min(row[5]+TTL, max(row[6], now+IDLE+GRACE))
            db.execute('UPDATE sessions SET expires_at=? WHERE token_digest=?', (expiry, digest(token)))
        return _snapshot(_lookup(db, token, now), token, now)


def logout(directory, token, csrf):
    """Permitir cerrar cualquier alcance autenticado con su comprobante CSRF."""
    with mfa.transaction(directory) as db:
        found = _lookup(db, token, mfa._now())
        if found is None or digest(csrf) is None or not hmac.compare_digest(digest(csrf), found[0][4]):
            return False
        db.execute('DELETE FROM sessions WHERE token_digest=?', (digest(token),))
        mfa.event(db, 'SESSION_LOGOUT', found[0][0])
        return True


def list_self(directory, token):
    """Exponer únicamente metadatos de sesión propia; nunca su token ni digest."""
    with closing(_read(directory)) as db:
        db.execute('BEGIN')
        actor = authorized(db, token, 'sessions:manage:self')
        if actor is None:
            return None
        return [{'current': True, 'created_at': actor['absolute_expires_at']-TTL,
                 'expires_at': actor['expires_at'], 'mfa_verified': actor['mfa_verified']}]
