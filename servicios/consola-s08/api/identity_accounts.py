"""Operaciones candidatas de cuentas con reautenticación dentro de la transacción."""
import json
import secrets
from dataclasses import dataclass, field

from . import identity_mfa as mfa, identity_policy as policy, identity_storage as persistence
from . import identity_totp as totp, identity_passwords as passwords, security


def _account(db, username):
    """Leer el rol efectivo y el estado MFA; el rol legado nunca autoriza esta capa."""
    security.validate_username(username)
    if persistence.is_archived(db, username):
        return None
    return db.execute('SELECT u.password_salt,u.password_digest,u.enabled,r.application_role,'
                      'm.encrypted_seed,m.confirmed,m.last_counter,m.pending_until '
                      'FROM users u JOIN identity_roles r USING(username) '
                      'LEFT JOIN identity_mfa m USING(username) WHERE u.username=?', (username,)).fetchone()


def _audit(db, kind, actor, target):
    """Registrar identificadores y resultado, sin datos personales ni factores."""
    db.execute('INSERT INTO audit_events(event_type,observed_at_utc,details_json) VALUES (?,?,?)',
               (kind, persistence._stamp(), json.dumps({'actor': actor, 'target': target})))


def _reauth(db, actor, password, code, key, permission):
    """Comprobar credenciales actuales y consumir TOTP dentro de la misma escritura."""
    row = _account(db, actor)
    now = mfa._now()
    if row is None or not row[2] or not mfa._attempt(db, actor, now):
        return None
    verified = mfa._verified_password(row, password)
    # Una cuenta con MFA confirmado no puede sustituir el TOTP por recuperación en cambios sensibles.
    factor = False
    if verified and row[5]:
        counter = totp.matching_counter(mfa.unseal(key, actor, row[4]), code, now=now, last_counter=row[6])
        if counter is not None:
            db.execute('UPDATE identity_mfa SET last_counter=? WHERE username=?', (counter, actor))
            factor = True
    if (not verified or (row[5] and not factor) or
            not policy.allows(row[3], permission, mfa_verified=factor)):
        _audit(db, 'REAUTH_FAILED', actor, actor)
        return None
    # Una contraseña temporal solo permite sustituir la propia contraseña.
    if permission != 'password:change:self' and db.execute(
            'SELECT 1 FROM identity_password_changes WHERE username=?', (actor,)).fetchone():
        _audit(db, 'REAUTH_CHANGE_REQUIRED', actor, actor)
        return None
    db.execute('DELETE FROM identity_attempts WHERE username=?', (actor,))
    return row[3]


def _verifier(password, username, *, temporary=False):
    """Permitir una excepción inicial acotada; scrypt conserva sus parámetros."""
    passwords.validate_input(password)
    if not temporary:
        passwords.require_permanent(username, password)
    salt = secrets.token_bytes(16)
    return salt, security.derive(password, salt, enrollment=not temporary)


def _legacy(role):
    """Conservar compatibilidad estructural sin convertir ADMIN o MASTER en OPERATOR."""
    return 'OPERATOR' if role == 'OPERATOR' else 'VIEWER'


def _require_change(db, username):
    """Persistir la obligación de cambiar una contraseña entregada administrativamente."""
    db.execute('INSERT OR IGNORE INTO identity_password_changes VALUES (?)', (username,))


def _allowed_target(actor_role, target_role):
    """La delegación se evalúa solo después de reautenticar al actor."""
    return policy.may_manage(actor_role, target_role, mfa_verified=True, reauthenticated=True)


@dataclass(frozen=True)
class ProvisionResult:
    """El secreto generado se entrega una vez; repr no lo incluye."""
    username: str
    role: str
    must_change: bool
    generated_password: str | None = field(default=None, repr=False)


def _session_bound(db, actor, permission, binding):
    """Revalidar sesión y CSRF dentro de la escritura; el CLI conserva su contrato local."""
    if binding is None:
        return True
    from . import identity_sessions as sessions
    token, csrf = binding
    identity = sessions.authorized(db, token, permission, csrf=csrf, require_csrf=True)
    return identity is not None and identity['username'] == actor


def provision_account(directory, actor, password, code, key, username, role, *,
                      mode, initial_password=None, force_change=False, _binding=None):
    """Alta delegada: aleatoria temporal o manual; los privilegios exigen MFA."""
    security.validate_username(username)
    if type(role) is not str or role not in policy.ROLES or role == 'MASTER':
        raise ValueError('INVALID_ROLE')
    if type(force_change) is not bool or mode not in ('random', 'manual'):
        raise ValueError('INVALID_PASSWORD_MODE')
    if mode == 'random':
        if initial_password is not None:
            raise ValueError('INVALID_PASSWORD_MODE')
    else:
        passwords.validate_input(initial_password)
        if role in policy.PRIVILEGED:
            passwords.require_permanent(username, initial_password)
    # Vinculamos la creación de cuenta a la sesión autorizada y a la reautenticación del actor dentro de la escritura.
    with mfa.transaction(directory) as db:
        if not _session_bound(db, actor, 'accounts:create', _binding):
            return None
        actor_role = _reauth(db, actor, password, code, key, 'accounts:create')
        from . import identity_names
        # Reservamos los alias previos para que una nueva generación no herede historia ni marcas.
        if (not _allowed_target(actor_role, role) or identity_names.reserved(db, username) or
                db.execute('SELECT 1 FROM users WHERE username=?', (username,)).fetchone()):
            return None
        # Generamos solo tras autorizar. Una excepción manual débil siempre caduca al primer acceso.
        generated = passwords.generate() if mode == 'random' else None
        chosen = generated if generated is not None else initial_password
        compliant = passwords.meets_policy(username, chosen)
        must_change = mode == 'random' or force_change or not compliant
        salt, digest = _verifier(chosen, username, temporary=must_change and role in policy.ORDINARY)
        stamp = persistence._stamp()
        db.execute('INSERT INTO users VALUES (?,?,?,?,?,?)',
                   (username, _legacy(role), salt, digest, int(role not in policy.PRIVILEGED), stamp))
        db.execute('INSERT INTO identity_roles VALUES (?,?,?)', (username, role, stamp))
        if must_change:
            _require_change(db, username)
        if role == 'ADMIN':
            db.execute('INSERT INTO identity_admin_enrollment VALUES (?)', (username,))
        # El tipo de alta y la obligación son auditables sin registrar el secreto elegido.
        kind = ('ACCOUNT_CREATED_RANDOM' if mode == 'random' else
                'ACCOUNT_CREATED_MANUAL_TEMPORARY' if must_change else 'ACCOUNT_CREATED_MANUAL')
        _audit(db, kind, actor, username)
        if not compliant:
            _audit(db, 'PASSWORD_INITIAL_EXCEPTION', actor, username)
        result = ProvisionResult(username, role, must_change, generated)
    return result


def create_account(directory, actor, password, code, key, username, role, temporary_password):
    """Conservar el contrato previo de alta manual temporal para sus consumidores."""
    passwords.require_permanent(username, temporary_password)
    return provision_account(directory, actor, password, code, key, username, role,
                             mode='manual', initial_password=temporary_password,
                             force_change=True) is not None


def set_account_enabled(directory, actor, password, code, key, target, enabled, *, _binding=None):
    """No eliminar identidades ni bloquear MASTER; exigir MFA confirmado al habilitar ADMIN."""
    if type(enabled) is not bool:
        raise ValueError('INVALID_ENABLED')
    # La habilitación o deshabilitación requiere permiso vigente y reautenticación antes de modificar la cuenta objetivo.
    with mfa.transaction(directory) as db:
        if not _session_bound(db, actor, 'accounts:enable', _binding):
            return False
        role = _reauth(db, actor, password, code, key, 'accounts:enable')
        row = _account(db, target)
        if row is None or actor == target or not _allowed_target(role, row[3]):
            return False
        if enabled and row[3] in policy.PRIVILEGED and not row[5]:
            return False
        if not enabled and row[3] in policy.PRIVILEGED and not _another_admin(db, target):
            return False
        db.execute('UPDATE users SET enabled=? WHERE username=?', (int(enabled), target))
        if not enabled:
            db.execute('DELETE FROM identity_admin_enrollment WHERE username=?', (target,))
            db.execute('DELETE FROM identity_mfa WHERE username=? AND confirmed=0', (target,))
        mfa.revoke(db, target)
        _audit(db, 'ACCOUNT_ENABLED' if enabled else 'ACCOUNT_DISABLED', actor, target)
        return True


def _another_admin(db, target):
    """Contar administradores efectivos, no cuentas pendientes o sin MFA."""
    return db.execute('SELECT 1 FROM users u JOIN identity_roles r USING(username) '
                      'JOIN identity_mfa m USING(username) WHERE u.username<>? AND u.enabled=1 '
                      "AND r.application_role IN ('MASTER','ADMIN') AND m.confirmed=1 "
                      "AND NOT EXISTS (SELECT 1 FROM identity_password_changes p WHERE p.username=u.username) LIMIT 1", (target,)).fetchone() is not None


def assign_role(directory, actor, password, code, key, target, new_role, *, _binding=None):
    """Revisar origen y destino; rechazar promoción a ADMIN sin MFA confirmado."""
    if type(new_role) is not str or new_role not in policy.ROLES:
        raise ValueError('INVALID_ROLE')
    # La asignación de rol se revalida dentro de la transacción para impedir que un permiso anterior autorice el cambio.
    with mfa.transaction(directory) as db:
        if not _session_bound(db, actor, 'accounts:assign', _binding):
            return False
        role = _reauth(db, actor, password, code, key, 'accounts:assign')
        row = _account(db, target)
        if row is None or actor == target or not policy.may_transition(
                role, row[3], new_role, mfa_verified=True, reauthenticated=True):
            return False
        if row[3] in policy.PRIVILEGED and new_role not in policy.PRIVILEGED and not _another_admin(db, target):
            return False
        if new_role in policy.PRIVILEGED and (not row[5] or db.execute(
                'SELECT 1 FROM identity_password_changes WHERE username=?', (target,)).fetchone()):
            return False
        enabled = row[2]
        db.execute('DELETE FROM identity_admin_enrollment WHERE username=?', (target,))
        db.execute('DELETE FROM identity_mfa WHERE username=? AND confirmed=0', (target,))
        db.execute('UPDATE users SET role=?,enabled=? WHERE username=?', (_legacy(new_role), enabled, target))
        db.execute('UPDATE identity_roles SET application_role=?,assigned_at_utc=? WHERE username=?',
                   (new_role, persistence._stamp(), target))
        mfa.revoke(db, target)
        _audit(db, 'ACCOUNT_ROLE_CHANGED', actor, target)
        return True


def _change_password(db, actor, password, code, key, new_password):
    """Reautenticar y modificar dentro de la transacción que autorizó al actor."""
    if _reauth(db, actor, password, code, key, 'password:change:self') is None:
        return False
    if password == new_password:
        return False
    salt, digest = _verifier(new_password, actor)
    db.execute('UPDATE users SET password_salt=?,password_digest=? WHERE username=?', (salt, digest, actor))
    db.execute('DELETE FROM identity_password_changes WHERE username=?', (actor,))
    mfa.revoke(db, actor)
    _audit(db, 'PASSWORD_CHANGED', actor, actor)
    return True


def change_password(directory, actor, password, code, key, new_password):
    """Conservar el contrato local; HTTP utiliza la variante vinculada a la sesión."""
    with mfa.transaction(directory) as db:
        return _change_password(db, actor, password, code, key, new_password)


def change_session_password(directory, token, csrf, password, code, key, new_password):
    """Verificar CSRF y vigencia en la misma transacción que cambia la contraseña."""
    from . import identity_sessions as sessions
    with mfa.transaction(directory) as db:
        actor = sessions.authorized(db, token, 'password:change:self', csrf=csrf, require_csrf=True)
        if actor is None:
            return False
        return _change_password(db, actor['username'], password, code, key, new_password)


def reset_with_mode(directory, actor, password, code, key, target, *, mode,
                    initial_password=None, acknowledge_exception=False, force_change=True, _binding=None):
    """Restablecer credenciales delegables con advertencia explícita y entrega única.

    La excepción de MASTER sobre ADMIN no cambia su factor confirmado. Las
    cuentas ordinarias con contraseña débil conservan el cambio obligatorio.
    """
    if (mode not in ('manual', 'random') or type(force_change) is not bool or
            type(acknowledge_exception) is not bool):
        raise ValueError('INVALID_PASSWORD_MODE')
    if mode == 'random':
        if initial_password is not None:
            raise ValueError('INVALID_PASSWORD_MODE')
    else:
        passwords.validate_input(initial_password)
    # La recuperación administrativa exige autorización de la sesión y del actor antes de preparar el factor de la cuenta objetivo.
    with mfa.transaction(directory) as db:
        if not _session_bound(db, actor, 'accounts:recover', _binding):
            return None
        role = _reauth(db, actor, password, code, key, 'accounts:recover')
        row = _account(db, target)
        if row is None or actor == target or not _allowed_target(role, row[3]):
            return None
        # Solo se genera el secreto después de verificar el actor y el destino.
        generated = passwords.generate() if mode == 'random' else None
        chosen = generated if generated is not None else initial_password
        compliant = passwords.meets_policy(target, chosen)
        if not compliant and not acknowledge_exception:
            _audit(db, 'PASSWORD_EXCEPTION_CONFIRMATION_REQUIRED', actor, target)
            return None
        privileged_exception = role == 'MASTER' and row[3] == 'ADMIN'
        if not compliant and row[3] in policy.PRIVILEGED and not privileged_exception:
            return None
        # Una contraseña aleatoria nunca concede una sesión de uso normal.
        # Las excepciones débiles se mantienen temporales incluso para ADMIN.
        must_change = mode == 'random' or force_change or not compliant
        salt, digest = _verifier(chosen, target, temporary=not compliant)
        db.execute('UPDATE users SET password_salt=?,password_digest=? WHERE username=?', (salt, digest, target))
        if must_change:
            _require_change(db, target)
        else:
            db.execute('DELETE FROM identity_password_changes WHERE username=?', (target,))
        mfa.revoke(db, target)
        # Los enrolamientos incompletos no sobreviven al cambio de credenciales.
        db.execute('DELETE FROM identity_mfa WHERE username=? AND confirmed=0', (target,))
        _audit(db, 'PASSWORD_RESET_RANDOM' if mode == 'random' else 'PASSWORD_RESET', actor, target)
        if not compliant:
            _audit(db, 'PASSWORD_RESET_EXCEPTION', actor, target)
        result = ProvisionResult(target, row[3], must_change, generated)
    return result


def reset_password(directory, actor, password, code, key, target, temporary_password):
    """Conservar el contrato de recuperación anterior: contraseña conforme y temporal."""
    passwords.require_permanent(target, temporary_password)
    return reset_with_mode(directory, actor, password, code, key, target,
                           mode='manual', initial_password=temporary_password) is not None


def _can_enroll(db, username, row):
    """Una cuenta deshabilitada solo puede enrolarse por alta ADMIN explícita pendiente."""
    return bool(row[2] or (row[3] == 'ADMIN' and db.execute(
        'SELECT 1 FROM identity_admin_enrollment WHERE username=?', (username,)).fetchone()))


def start_enrollment(directory, username, password, key):
    """Entregar una semilla al titular; no reemplazar MFA confirmado ni reabrir MASTER por esta vía."""
    # La preparación de MFA comprueba la cuenta, su estado y la autorización de enrolamiento antes de entregar el candidato.
    with mfa.transaction(directory) as db:
        row = _account(db, username)
        now = mfa._now()
        if (row is None or row[3] == 'MASTER' or row[5] or
                not _can_enroll(db, username, row) or
                (row[7] is not None and now < row[7]) or not mfa._attempt(db, username, now)):
            return None
        if not mfa._verified_password(row, password):
            _audit(db, 'MFA_ENROLL_FAILED', username, username)
            return None
        seed = totp.new_seed()
        db.execute('DELETE FROM identity_mfa WHERE username=?', (username,))
        db.execute('INSERT INTO identity_mfa VALUES (?,?,?,?,?)',
                   (username, mfa.seal(key, username, seed), 0, -1, now+mfa.ENROLL_TTL))
        _audit(db, 'MFA_ENROLL_PENDING', username, username)
        return seed


def confirm_enrollment(directory, username, password, code, key):
    """Confirmar un enrolamiento no maestro con TOTP y entregar recuperación una vez."""
    # La confirmación de enrolamiento rechaza cuentas no elegibles antes de validar y activar el factor pendiente.
    with mfa.transaction(directory) as db:
        row = _account(db, username)
        now = mfa._now()
        if (row is None or row[3] == 'MASTER' or row[4] is None or row[5] or
                not _can_enroll(db, username, row) or now >= row[7] or not mfa._attempt(db, username, now)):
            return None
        counter = None
        if mfa._verified_password(row, password):
            counter = totp.matching_counter(mfa.unseal(key, username, row[4]), code, now=now, last_counter=row[6])
        if counter is None:
            _audit(db, 'MFA_CONFIRM_FAILED', username, username)
            return None
        db.execute('UPDATE identity_mfa SET confirmed=1,last_counter=?,pending_until=0 WHERE username=?', (counter, username))
        db.execute('UPDATE users SET enabled=1 WHERE username=?', (username,))
        db.execute('DELETE FROM identity_admin_enrollment WHERE username=?', (username,))
        codes = mfa._recovery_codes(db, username)
        db.execute('DELETE FROM identity_attempts WHERE username=?', (username,))
        mfa.revoke(db, username)
        _audit(db, 'MFA_CONFIRMED', username, username)
        return codes


def revoke_sessions(directory, actor, password, code, key, target, *, _binding=None):
    """Revocar todas las sesiones propias o de una cuenta expresamente delegable."""
    with mfa.transaction(directory) as db:
        if not _session_bound(db, actor, 'sessions:revoke:others', _binding):
            return False
        own = actor == target
        role = _reauth(db, actor, password, code, key, 'sessions:manage:self' if own else 'sessions:revoke:others')
        row = _account(db, target)
        if role is None or row is None or (not own and not _allowed_target(role, row[3])):
            return False
        mfa.revoke(db, target)
        _audit(db, 'SESSIONS_REVOKED', actor, target)
        return True
