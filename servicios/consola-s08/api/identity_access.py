"""Autorización de lectura: adaptador explícito entre sesiones legadas y granularidad v4."""
from fastapi import HTTPException
from . import sessions
from .auth_http import COOKIE, require_origin


def v4_enabled(request):
    """Activar exclusivamente por decisión explícita del ensamblador de la aplicación."""
    return getattr(request.app.state, 'identity_v4_enabled', False) is True


def session_cookie(request):
    """No aceptar la cookie legada en modo v4 ni la nueva en modo legado."""
    if v4_enabled(request):
        from .identity_http import COOKIE as identity_cookie
        return request.cookies.get(identity_cookie)
    return request.cookies.get(COOKIE)


def authorize(request, directory, permission, *, legacy_roles=None, write=False):
    """Resolver permisos sin proyectar MASTER o SUPPORT sobre OPERATOR legado."""
    token = session_cookie(request)
    csrf = request.headers.get('x-csrf-token')
    if v4_enabled(request):
        from . import identity_sessions
        # Exigimos alcance FULL y permiso de recurso; la escritura requiere origen y CSRF.
        if write:
            require_origin(request)
        actor = identity_sessions.resolve(directory, token, permission,
                                          csrf=csrf, require_csrf=write)
        if actor is None:
            raise HTTPException(401 if identity_sessions.resume(directory, token) is None else 403)
        # Las comparaciones posteriores a una adquisición deben ignorar el reloj y el CSRF.
        return {'username': actor['username'], 'role': actor['role'],
                'network_mutations_authorized': False}
    # Conservamos el contrato legado sin mezclar los tokens de las dos generaciones.
    actor = sessions.resolve(directory, token)
    if actor is None:
        raise HTTPException(401)
    if legacy_roles is not None and actor['role'] not in legacy_roles:
        raise HTTPException(403)
    if write:
        require_origin(request)
        checked = sessions.resolve(directory, token, csrf=csrf, require_csrf=True)
        if checked != actor:
            raise HTTPException(403)
    return actor
