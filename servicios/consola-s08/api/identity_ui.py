"""Presentación de identidad v4 y punto de entrada a la navegación autorizada."""
from pathlib import Path

from fastapi import Request
from fastapi.responses import RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from . import identity_sessions as sessions
from .identity_http import COOKIE
from .ui_http import render_product_version

UI = Path(__file__).resolve().parents[1] / 'ui'
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; "
       "img-src 'self' data:; connect-src 'self'; base-uri 'none'; "
       "form-action 'none'; frame-ancestors 'none'; object-src 'none'")


def register_identity_ui(app, directory):
    """Servir exclusivamente el acceso y perfil propios, con rutas fijas y sin datos incrustados."""
    async def active(request):
        return await run_in_threadpool(sessions.resume, directory, request.cookies.get(COOKIE))

    def page(grant=None):
        # Las imágenes QR se reciben por JSON y se muestran como PNG local; no hay scripts en línea.
        from .identity_navigation import allowed_pages
        source = (UI / 'identity-access.html').read_text(encoding='utf-8')
        source = render_product_version(source)
        anchor = '<html lang="es">'
        if source.count(anchor) != 1:
            raise ValueError('IDENTITY_HTML_CONTRACT')
        marker = '<html lang="es" data-allowed-pages="' + ' '.join(allowed_pages(grant)) + '">'
        return Response(source.replace(anchor, marker, 1),
                        media_type='text/html', headers={'Content-Security-Policy': CSP,
                                                        'Cache-Control': 'no-store'})

    @app.get('/', include_in_schema=False)
    async def index(request: Request):
        # Enviamos las sesiones restringidas a seguridad y las completas a su área autorizada.
        grant = await active(request)
        target = '/login' if not grant else '/identity-access' if grant['scope'] != 'FULL' else '/administration' if grant['role'] == 'ADMIN' else '/home'
        return RedirectResponse(target, status_code=303)

    @app.get('/login', include_in_schema=False)
    async def login(request: Request):
        if await active(request):
            return RedirectResponse('/identity-access', status_code=303)
        return page()

    @app.get('/identity-access', include_in_schema=False)
    async def access(request: Request):
        # Todos los alcances pueden cerrar sesión; el backend decide qué operaciones admite cada uno.
        grant = await active(request)
        if not grant:
            return RedirectResponse('/login', status_code=303)
        return page(grant)

    @app.get('/administration', include_in_schema=False)
    async def administration(request: Request):
        # La sección no concede una sesión completa a cuentas temporales o de recuperación.
        grant = await active(request)
        if not grant:
            return RedirectResponse('/login', status_code=303)
        if grant['scope'] != 'FULL':
            return RedirectResponse('/identity-access', status_code=303)
        return page(grant)

    @app.get('/ui/static/styles.css', include_in_schema=False)
    def base_styles():
        return Response((UI / 'static/styles.css').read_text(encoding='utf-8'), media_type='text/css')

    @app.get('/ui/static/identity-access.css', include_in_schema=False)
    def styles():
        return Response((UI / 'static/identity-access.css').read_text(encoding='utf-8'), media_type='text/css')

    @app.get('/ui/static/identity-access.js', include_in_schema=False)
    def script():
        return Response((UI / 'static/identity-access.js').read_text(encoding='utf-8'), media_type='text/javascript')

    # Las vistas operacionales reutilizan los recursos de la consola con guardas v4.
    from .identity_navigation import register_navigation
    register_navigation(app, directory)
