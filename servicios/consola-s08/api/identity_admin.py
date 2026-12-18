"""Inventario mínimo de cuentas y autorización delegada para consumidores HTTP."""
from contextlib import closing

from . import identity_policy as policy, identity_sessions as sessions, identity_storage as persistence
from . import identity_idle as idle


def list_accounts(directory, token, *, after='', limit=50, state='all'):
    """Proyectar únicamente datos de seguridad necesarios, con paginación y alcance por rol."""
    if type(limit) is not int or not 1 <= limit <= 100 or not isinstance(after, str) or len(after) > 32:
        raise ValueError('INVALID_PAGE')
    if state not in ('all', 'active', 'disabled', 'archived'):
        raise ValueError('INVALID_PAGE')
    pending_sql = 'EXISTS(SELECT 1 FROM identity_admin_enrollment e WHERE e.username=u.username)'
    # El inventario administrativo se obtiene dentro de una lectura coherente con la autorización de la sesión.
    with closing(sessions._read(directory)) as db:
        db.execute('BEGIN')
        actor = sessions.authorized(db, token, 'accounts:read')
        if actor is None:
            return None
        version = persistence.current_version(db)
        archive_supported = version in (5, 6, 7)
        idle_supported = version in (idle.VERSION, 7)
        archived_sql = 'EXISTS(SELECT 1 FROM identity_archive a WHERE a.username=u.username)' if archive_supported else '0'
        stamp_sql = '(SELECT archived_at_utc FROM identity_archive a WHERE a.username=u.username)' if archive_supported else 'NULL'
        state_sql = {'all': '', 'active': ' AND NOT '+archived_sql+' AND (u.enabled=1 OR '+pending_sql+')',
                     'disabled': ' AND NOT '+archived_sql+' AND u.enabled=0 AND NOT '+pending_sql,
                     'archived': ' AND '+archived_sql}[state]
        # ADMIN no obtiene datos de MASTER ni de otros ADMIN. El titular puede verse a sí mismo.
        restriction = " AND (r.application_role IN ('VIEWER','OPERATOR','SUPPORT','AUDITOR') OR u.username=?)" if actor['role'] == 'ADMIN' else ''
        args = (after, actor['username'], limit + 1) if restriction else (after, limit + 1)
        rows = db.execute('SELECT u.username,r.application_role,u.enabled,coalesce(m.confirmed,0),'
                          'EXISTS(SELECT 1 FROM identity_password_changes p WHERE p.username=u.username),'
                          'EXISTS(SELECT 1 FROM identity_admin_enrollment e WHERE e.username=u.username),'+archived_sql+','+stamp_sql+' '
                          'FROM users u JOIN identity_roles r USING(username) LEFT JOIN identity_mfa m USING(username) '
                          'WHERE u.username>?'+restriction+state_sql+' ORDER BY u.username LIMIT ?', args).fetchall()
        items = []
        for username, role, enabled, confirmed, temporary, pending, archived, archived_at in rows[:limit]:
            items.append({'username': username, 'role': role, 'enabled': bool(enabled),
                          'mfa_confirmed': bool(confirmed), 'mfa_required': role in policy.PRIVILEGED,
                          'must_change': bool(temporary), 'enrollment_pending': bool(pending),
                          'archived': bool(archived), 'archived_at_utc': archived_at,
                          'idle_seconds': idle.seconds(db,username) if not archived else None,
                          'idle_manageable': idle_supported and not archived and (actor['role']=='MASTER' or (actor['role']=='ADMIN' and (username==actor['username'] or role in policy.ORDINARY))),
                          'manageable': not archived and username != actor['username'] and policy.may_manage(
                              actor['role'], role, mfa_verified=True, reauthenticated=True)})
        return {'accounts': items, 'archive_supported': archive_supported, 'next_after': items[-1]['username'] if len(rows)>limit else None}
