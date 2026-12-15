"""Proyección paginada de eventos de identidad sin exponer detalles JSON originales."""
from contextlib import closing
import json

from . import identity_sessions as sessions, security

# Solo exponemos eventos conocidos de identidad; no volcamos registros operacionales ni secretos.
EVENTS = frozenset('''USER_CREATED PROFILE_UPDATED PROFILE_NAME_UPDATED PROFILE_EMAIL_UPDATED PROFILE_THEME_UPDATED PROFILE_PHOTO_UPDATED PROFILE_PHOTO_REMOVED
MASTER_BOOTSTRAP_PENDING MASTER_MFA_CONFIRMED MFA_CONFIRM_FAILED MFA_VERIFIED MFA_FAILED
RECOVERY_CODE_CONSUMED REAUTH_FAILED REAUTH_CHANGE_REQUIRED ACCOUNT_CREATED ACCOUNT_CREATED_RANDOM
ACCOUNT_CREATED_MANUAL ACCOUNT_CREATED_MANUAL_TEMPORARY ACCOUNT_ENABLED ACCOUNT_DISABLED ACCOUNT_ARCHIVED ACCOUNT_ROLE_CHANGED ACCOUNT_USERNAME_CHANGED PASSWORD_CHANGED
PASSWORD_RESET PASSWORD_RESET_RANDOM PASSWORD_RESET_EXCEPTION PASSWORD_INITIAL_EXCEPTION
PASSWORD_EXCEPTION_CONFIRMATION_REQUIRED MFA_ENROLL_FAILED MFA_ENROLL_PENDING MFA_CONFIRMED
SESSIONS_REVOKED SESSION_IDLE_POLICY_CHANGED LOGIN_FAILED LOGIN_ACCEPTED LOGIN_RECOVERY_RESTRICTED SESSION_LOGOUT
MFA_ROTATION_STARTED MFA_ROTATION_EXPIRED MFA_ROTATION_FAILED MFA_ROTATION_CONFIRMED MFA_ROTATION_CANCELLED MFA_SUPERVISED_STARTED MFA_SUPERVISED_FAILED MFA_SUPERVISED_CONFIRMED MFA_SUPERVISED_CANCELLED'''.split())


def _identifier(value):
    """Aceptar solo identificadores válidos; descartar campos históricos inesperados."""
    try:
        security.validate_username(value)
    except (ValueError, TypeError):
        return None
    return value


def read(directory, token, *, global_view=False, before=None, limit=50):
    """Permitir historial propio y vista global exclusivamente a roles autorizados."""
    if type(global_view) is not bool or type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('AUDIT_QUERY_INVALID')
    if before is not None and (type(before) is not int or not 1 <= before <= 2**63-1):
        raise ValueError('AUDIT_QUERY_INVALID')
    permission = 'security:audit' if global_view else 'profile:read:self'
    # La lectura de auditoría aplica autorización y alcance dentro de la misma instantánea de SQLite.
    with closing(sessions._read(directory)) as db:
        db.execute('BEGIN')
        actor = sessions.authorized(db, token, permission)
        if actor is None:
            return None
        username = actor['username']
        from . import identity_names
        owned = set(identity_names.aliases(db,username))
        rows = []
        # Filtramos la pertenencia en Python sobre eventos conocidos, sin devolver el JSON de origen.
        sql = ('SELECT event_id,event_type,observed_at_utc,details_json FROM audit_events '
               'WHERE event_id < ? AND event_type IN (' + ','.join('?' for _ in EVENTS) + ') ORDER BY event_id DESC')
        for eid, kind, stamp, raw in db.execute(sql, (before or 2**63-1, *sorted(EVENTS))):
            try:
                data = json.loads(raw)
            except (TypeError, ValueError):
                continue
            if type(data) is not dict:
                continue
            source = _identifier(data.get('actor', data.get('username')))
            target = _identifier(data.get('target', data.get('username')))
            # La supervisión local no representa una cuenta de aplicación; solo el titular puede verla en su historial.
            local = kind.startswith('MFA_SUPERVISED_') and source == 'local-supervisor'
            if not source or not target or (not global_view and (target not in owned if local else not owned.intersection((source,target)))):
                continue
            # Ocultamos la identidad de terceros en la vista personal; la global requiere autorización.
            rows.append({'id': eid, 'event': kind, 'observed_at_utc': stamp,
                         'actor': ('supervision-local' if global_view else 'administracion') if local else (source if global_view or source in owned else 'administracion'),
                         'target': target if global_view or target in owned else 'tercero'})
            if kind == 'SESSION_IDLE_POLICY_CHANGED':
                from . import identity_idle as idle
                old, new = data.get('previous_idle_seconds'), data.get('idle_seconds')
                if idle.valid(old) and idle.valid(new):
                    rows[-1].update(previous_idle_seconds=old,idle_seconds=new)
            if len(rows) == limit:
                break
        return rows
