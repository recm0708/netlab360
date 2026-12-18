"""Navegación operacional v4 basada en permisos y recursos locales explícitos."""
from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from . import identity_policy as policy, identity_sessions as sessions
from .identity_http import COOKIE
from .ui_http import UI, PAGES, HTML_CSP, DEBUG_CSP, PLOT_CSP, plotly_asset, render_product_version

# Vinculamos cada página con los permisos del dominio. La sección personal usa su propia ruta.
PAGE_PERMISSIONS = {
    '/home': ('network:read',), '/topology': ('network:read',),
    '/wan': ('network:read',), '/lan': ('network:read',),
    '/services': ('network:read',), '/lacp': ('network:read',),
    '/sdn': ('network:read',), '/diagnostics': ('probes:execute', 'probes:limited'),
    '/rfcs': ('network:read',), '/observability': ('history:read',),
    '/intelligence': ('rca:read',), '/incidents': ('rca:read',),
    '/copilot': ('rag:query',), '/system': ('evidence:export', 'evidence:export:limited'),
    '/debug': ('debug:read',), '/administration': ('profile:read:self',),
}
ASSETS = ('app.js', 'jobs.js', 'rfcs.js', 'history.js', 'topology.js',
          'observation.js', 'rca.js', 'aiops.js', 'ui-polish.js')


def allowed_pages(grant):
    """Denegar sesiones restringidas y derivar la navegación de los permisos efectivos."""
    if not grant or grant['scope'] != 'FULL':
        return ()
    return tuple(path for path, permissions in PAGE_PERMISSIONS.items()
                 if any(policy.allows(grant['role'], permission,
                                      mfa_verified=grant['mfa_verified'])
                        for permission in permissions))


def register_navigation(app, directory):
    """Publicar las vistas existentes sin registrar de nuevo el acceso legado."""
    if set(PAGES) != set(PAGE_PERMISSIONS):
        raise ValueError('NAVIGATION_CONTRACT_MISMATCH')

    async def grant_for(request):
        return await run_in_threadpool(sessions.resume, directory, request.cookies.get(COOKIE))

    async def console(request: Request):
        # La página no contiene información privada; verificamos el alcance antes de entregarla.
        grant = await grant_for(request)
        if grant is None:
            return RedirectResponse('/login', status_code=303)
        if grant['scope'] != 'FULL':
            return RedirectResponse('/identity-access', status_code=303)
        paths = allowed_pages(grant)
        if request.url.path not in paths:
            if request.url.path == '/home' and '/administration' in paths:
                return RedirectResponse('/administration', status_code=303)
            raise HTTPException(403)
        # Solo insertamos enumeraciones del servidor; no nombres, tokens ni datos de perfil.
        source = (UI / 'index.html').read_text(encoding='utf-8')
        source = render_product_version(source)
        anchor = '<html lang="es">'
        if source.count(anchor) != 1:
            raise ValueError('NAVIGATION_HTML_CONTRACT')
        marker = ('<html lang="es" data-identity-mode="v4" data-identity-role="'
                  + grant['role'] + '" data-allowed-pages="' + ' '.join(paths) + '">')
        csp = {'/observability': PLOT_CSP, '/debug': DEBUG_CSP}.get(request.url.path, HTML_CSP)
        return Response(source.replace(anchor, marker, 1), media_type='text/html',
                        headers={'Content-Security-Policy': csp, 'Cache-Control': 'no-store'})

    for path in PAGES:
        if path != '/administration':
            app.add_api_route(path, console, methods=['GET'], include_in_schema=False)

    def resource(name):
        # Cerramos el conjunto de archivos; no resolvemos rutas aportadas por el navegador.
        def static():
            return Response((UI / 'static' / name).read_text(encoding='utf-8'),
                            media_type='text/javascript', headers={'Cache-Control': 'no-store'})
        return static

    for name in ASSETS:
        app.add_api_route('/ui/static/' + name, resource(name), methods=['GET'], include_in_schema=False)

    @app.get('/ui/static/plotly.js', include_in_schema=False)
    async def plotly(request: Request):
        grant = await grant_for(request)
        if grant is None:
            raise HTTPException(401)
        if '/observability' not in allowed_pages(grant):
            raise HTTPException(403)
        try:
            content = await run_in_threadpool(plotly_asset)
        except (ImportError, OSError, ValueError):
            raise HTTPException(503) from None
        return Response(content, media_type='text/javascript', headers={'Cache-Control': 'no-store'})
