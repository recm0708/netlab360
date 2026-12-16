"""Documentación OpenAPI de operador y recursos Swagger locales."""
from copy import deepcopy

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from pathlib import Path

from .history_reader import GROUPS, WINDOWS
from .debug_http import CATALOG
from . import sessions, swagger_assets
from . import identity_access
from .auth_http import COOKIE
from .ui_http import PRODUCT_VERSION

CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "connect-src 'self'; img-src data:; font-src 'self' data:; "
       "base-uri 'none'; form-action 'none'; frame-ancestors 'self'; object-src 'none'")

PAGE = """<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>NETLAB360 | Documentación API</title>
<link rel="stylesheet" href="/ui/static/styles.css">
<link rel="stylesheet" href="/docs/assets/swagger-ui.css">
<link rel="stylesheet" href="/docs/theme.css">
</head><body>
<header class="docs-heading"><strong>Documentación interactiva</strong>
<p>Sesión autorizada. No necesita introducir una clave adicional. Expanda una consulta GET, pulse Probar consulta y Ejecutar. Las operaciones de escritura se documentan sin ejecutarlas aquí.</p></header>
<div id="swagger-ui"></div>
<script src="/docs/assets/swagger-ui-bundle.js"></script>
<script src="/docs/init.js"></script>
</body></html>"""

INIT = """/* Inicialización local de Swagger UI: sin destinos ni escrituras libres. */
if (window.parent !== window) {
  try {
    const theme = window.parent.document.documentElement.dataset.theme;
    if (["light", "dark"].includes(theme)) document.documentElement.dataset.theme = theme;
  } catch { /* El marco conserva la paleta predeterminada. */ }
}
SwaggerUIBundle({
  url: "/openapi.json",
  dom_id: "#swagger-ui",
  deepLinking: true,
  validatorUrl: null,
  queryConfigEnabled: false,
  persistAuthorization: false,
  withCredentials: true,
  showMutatedRequest: false,
  docExpansion: "list",
  supportedSubmitMethods: ["get"],
  tryItOutEnabled: false,
  requestInterceptor: request => {
    const url = new URL(request.url, location.origin);
    if (url.origin !== location.origin || url.username || url.password ||
        (request.method || "GET").toUpperCase() !== "GET") {
      throw new Error("Consulta no autorizada");
    }
    request.credentials = "same-origin";
    return request;
  }
});
"""


# Catálogo cerrado: cada operación publicada tiene un resumen revisado en español.
OPERATION_SUMMARIES = {
    ('get', '/healthz'): 'Consultar disponibilidad de la API',
    ('get', '/api/v1/capabilities'): 'Consultar capacidades de la plataforma',
    ('post', '/api/v1/auth/login'): 'Iniciar sesión',
    ('get', '/api/v1/auth/me'): 'Consultar identidad actual',
    ('post', '/api/v1/auth/resume'): 'Reanudar sesión',
    ('post', '/api/v1/auth/activity'): 'Registrar actividad',
    ('post', '/api/v1/auth/continue'): 'Continuar sesión',
    ('get', '/api/v1/auth/operator-check'): 'Verificar rol de operador',
    ('post', '/api/v1/auth/logout'): 'Cerrar sesión',
    ('post', '/api/v1/identity/login/start'): 'Verificar credenciales',
    ('post', '/api/v1/identity/login/verify'): 'Verificar segundo factor',
    ('post', '/api/v1/identity/login/cancel'): 'Cancelar autenticación',
    ('post', '/api/v1/identity/login'): 'Iniciar sesión',
    ('get', '/api/v1/identity/me'): 'Consultar identidad actual',
    ('post', '/api/v1/identity/resume'): 'Reanudar sesión',
    ('post', '/api/v1/identity/activity'): 'Registrar actividad',
    ('post', '/api/v1/identity/continue'): 'Continuar sesión',
    ('post', '/api/v1/identity/logout'): 'Cerrar sesión',
    ('post', '/api/v1/identity/password'): 'Cambiar contraseña',
    ('get', '/api/v1/identity/username-change'): 'Consultar disponibilidad de cambio de usuario',
    ('post', '/api/v1/identity/username-change'): 'Modificar nombre de usuario propio',
    ('get', '/api/v1/identity/profile'): 'Consultar perfil',
    ('put', '/api/v1/identity/profile'): 'Actualizar perfil',
    ('get', '/api/v1/identity/photo'): 'Consultar fotografía',
    ('put', '/api/v1/identity/photo'): 'Actualizar fotografía',
    ('delete', '/api/v1/identity/photo'): 'Eliminar fotografía',
    ('get', '/api/v1/identity/sessions'): 'Consultar sesiones propias',
    ('get', '/api/v1/identity/audit'): 'Consultar auditoría autorizada',
    ('post', '/api/v1/identity/mfa/rotation/start'): 'Iniciar renovación MFA',
    ('post', '/api/v1/identity/mfa/rotation/confirm'): 'Confirmar renovación MFA',
    ('post', '/api/v1/identity/mfa/rotation/cancel'): 'Cancelar renovación MFA',
    ('post', '/api/v1/identity/mfa/enrollment/start'): 'Iniciar enrolamiento MFA',
    ('post', '/api/v1/identity/mfa/enrollment/confirm'): 'Confirmar enrolamiento MFA',
    ('get', '/api/v1/identity/accounts'): 'Consultar cuentas',
    ('post', '/api/v1/identity/accounts'): 'Crear cuenta',
    ('post', '/api/v1/identity/accounts/{target}/password'): 'Restablecer contraseña',
    ('post', '/api/v1/identity/accounts/{target}/enabled'): 'Cambiar estado de cuenta',
    ('post', '/api/v1/identity/accounts/{target}/archive'): 'Archivar cuenta',
    ('post', '/api/v1/identity/accounts/{target}/role'): 'Asignar rol',
    ('post', '/api/v1/identity/accounts/{target}/sessions/revoke'): 'Revocar sesiones de cuenta',
    ('post', '/api/v1/identity/accounts/{target}/idle-policy'): 'Modificar política de inactividad',
    ('get', '/api/v1/operational-health'): 'Consultar salud operacional',
    ('get', '/api/v1/technology'): 'Consultar inventario tecnológico',
    ('get', '/api/v1/sources'): 'Consultar fuentes',
    ('get', '/api/v1/metrics'): 'Consultar métricas',
    ('get', '/api/v1/diagnostics'): 'Consultar diagnóstico de red',
    ('get', '/api/v1/advisory'): 'Consultar diagnóstico asesor',
    ('get', '/api/v1/rca'): 'Consultar diagnóstico operacional',
    ('get', '/api/v1/aiops'): 'Consultar incidentes, recomendaciones e intención',
    ('post', '/api/v1/rag/last'): 'Recuperar historial temporal de consultas autorizadas',
    ('post', '/api/v1/rag/clear'): 'Eliminar historial temporal de consultas',
    ('post', '/api/v1/rag'): 'Consultar copiloto documental',
    ('get', '/api/v1/rfcs/catalog'): 'Consultar catálogo de intervenciones supervisadas',
    ('post', '/api/v1/rfcs/preview'): 'Previsualizar una intervención sin autorizarla',
    ('get', '/api/v1/rfcs/audit'): 'Consultar trazabilidad autorizada de intervenciones',
    ('get', '/api/v1/rfcs/requests'): 'Consultar solicitudes de la sesión actual',
    ('post', '/api/v1/rfcs/requests'): 'Registrar solicitud sin autorizar actuación',
    ('get', '/api/v1/rfcs/requests/{rid}'): 'Consultar una solicitud propia',
    ('post', '/api/v1/rfcs/requests/{rid}/cancel'): 'Cancelar una solicitud propia pendiente',
    ('get', '/api/v1/debug/catalog'): 'Consultar catálogo de diagnóstico',
    ('get', '/api/v1/debug/probe/{key}'): 'Consultar recurso de diagnóstico',
    ('get', '/api/v1/history/{group}/{window}'): 'Consultar históricos de supervisión',
    ('get', '/api/v1/observability/probes'): 'Consultar sondas y objetivos de servicio',
    ('get', '/api/v1/topology'): 'Consultar topología de red',
    ('get', '/api/v1/alerts'): 'Consultar alertas vigentes',
    ('get', '/api/v1/alerts/notifications/{scope}'): 'Consultar recepciones de Alertmanager',
    ('get', '/api/v1/notification-center'): 'Consultar notificaciones',
    ('get', '/api/v1/notification-security'): 'Consultar notificaciones de seguridad',
    ('post', '/api/v1/notification-center/{key}/{action}'): 'Actualizar estado de una notificación',
    ('post', '/api/v1/notification-security/{key}/read'): 'Marcar aviso de seguridad como leído',
    ('get', '/api/v1/notification-center/context'): 'Consultar contexto operacional',
    ('get', '/api/v1/notification-read-log'): 'Consultar registro de lecturas de notificaciones',
    ('post', '/api/v1/notification-center/read-all'): 'Leer todos los avisos autorizados',
    ('post', '/api/v1/notification-security/read-all'): 'Leer todos los avisos de seguridad autorizados',
    ('get', '/api/v1/jobs/catalog'): 'Consultar catálogo de pruebas',
    ('get', '/api/v1/jobs'): 'Consultar historial de pruebas',
    ('post', '/api/v1/jobs'): 'Solicitar prueba autorizada',
    ('get', '/api/v1/jobs/{job_id}'): 'Consultar prueba',
    ('post', '/api/v1/jobs/{job_id}/cancel'): 'Cancelar prueba',
}

def register_docs(app: FastAPI, directory):
    """Mantenemos la documentación deshabilitada en modo de arranque."""
    def authorize(request):
        # El esquema solo describe operaciones; no concede permisos sobre sus recursos.
        return identity_access.authorize(request, directory, 'debug:read',
                                         legacy_roles=('OPERATOR',))

    @app.get("/openapi.json", include_in_schema=False)
    def schema(request: Request):
        actor = authorize(request)
        # El esquema describe las rutas registradas, no concede permisos.
        identity_cookie = COOKIE
        if identity_access.v4_enabled(request):
            from .identity_http import COOKIE as identity_cookie
        data = deepcopy(app.openapi())
        data["info"]["x-netlab360-product-version"] = PRODUCT_VERSION
        data["servers"] = [{"url": "/"}]
        data.setdefault("components", {}).setdefault("securitySchemes", {})["SessionCookie"] = {
            "type": "apiKey", "in": "cookie", "name": (identity_cookie if identity_access.v4_enabled(request) else COOKIE),
            "description": "Sesión iniciada en NETLAB360; el navegador envía su cookie."
        }
        public = {"/healthz", "/api/v1/capabilities", "/api/v1/auth/login"}
        if identity_access.v4_enabled(request):
            public.discard('/api/v1/auth/login')
            public.update(('/api/v1/identity/login', '/api/v1/identity/mfa/enrollment/start',
                           '/api/v1/identity/mfa/enrollment/confirm'))
        if identity_access.v4_enabled(request):
            role = actor["role"]
            for path in list(data["paths"]):
                if (path.startswith("/api/v1/identity/accounts") and role != "MASTER"
                        or path == "/api/v1/rfcs/audit" and role not in ("MASTER", "SUPPORT")
                        or path.startswith("/api/v1/rfcs/requests") and role not in ("MASTER", "OPERATOR")
                        or path.startswith("/api/v1/notification-security") and role not in ("MASTER", "ADMIN", "AUDITOR")):
                    del data["paths"][path]
        else:
            for path in list(data["paths"]):
                if path.startswith("/api/v1/notification-security"):
                    del data["paths"][path]
        # Recorremos operaciones HTTP del esquema para asignar etiquetas y resúmenes sin tratar metadatos de ruta como operaciones.
        for path, operations in data["paths"].items():
            for method, operation in operations.items():
                if method not in ("get", "post", "put", "patch", "delete", "head", "options"):
                    continue
                # Agrupamos las operaciones OpenAPI por dominio funcional sin
                # modificar las autorizaciones aplicadas por el servidor.
                if path.startswith(("/api/v1/auth/", "/api/v1/identity/")):
                    tag = "Identidad y sesión"
                elif path.startswith(("/api/v1/history/", "/api/v1/observability/", "/api/v1/alerts/")) or path in ("/api/v1/metrics", "/api/v1/alerts"):
                    tag = "Observabilidad"
                elif path.startswith("/api/v1/notification-"):
                    tag = "Notificaciones"
                elif path.startswith("/api/v1/rfcs/"):
                    tag = "Intervenciones supervisadas"
                elif path.startswith("/api/v1/debug/"):
                    tag = "Diagnóstico técnico"
                elif path in ("/api/v1/diagnostics", "/api/v1/advisory", "/api/v1/rca", "/api/v1/aiops", "/api/v1/rag", "/api/v1/rag/last", "/api/v1/rag/clear"):
                    tag = "Diagnóstico y consulta asesora"
                elif path in ("/api/v1/topology", "/api/v1/sources"):
                    tag = "Infraestructura"
                else:
                    tag = "Sistema"
                operation["tags"] = [tag]
                # El catálogo define la presentación, nunca la autorización de la operación.
                summary = OPERATION_SUMMARIES.get((method, path))
                if summary is not None:
                    operation["summary"] = summary
                for response in operation.get("responses", {}).values():
                    description = response.get("description")
                    translations = {"Successful Response": "Respuesta exitosa",
                                    "Validation Error": "Error de validación"}
                    if isinstance(description, str) and description in translations:
                        response["description"] = translations[description]
                allowed = {}
                if path == "/api/v1/history/{group}/{window}":
                    allowed = {"group": list(GROUPS), "window": list(WINDOWS)}
                elif path == "/api/v1/debug/probe/{key}":
                    allowed = {"key": [item[0] for item in CATALOG]}
                for parameter in operation.get("parameters", []):
                    if parameter["in"] == "path" and parameter["name"] in allowed:
                        parameter.setdefault("schema", {})["enum"] = allowed[parameter["name"]]
                if path not in public:
                    operation["security"] = [{"SessionCookie": []}]
                    responses = operation.setdefault("responses", {})
                    responses.setdefault("401", {"description": "Sesión no válida"})
                    responses.setdefault("403", {"description": "Permiso insuficiente"})
                if method != "get":
                    operation["description"] = (
                        operation.get("description", "") +
                        "\n\nOperación documentada; no ejecutable desde Swagger UI."
                    ).strip()
        return JSONResponse(data)

    @app.get("/docs", include_in_schema=False)
    def docs(request: Request):
        authorize(request)
        if not request.query_params:
            return RedirectResponse("/debug?tab=docs", status_code=303)
        if list(request.query_params.multi_items()) != [("embedded", "1")]:
            raise HTTPException(400)
        try:
            for name in swagger_assets.ASSETS:
                swagger_assets.asset(directory, name)
        except (OSError, ValueError):
            raise HTTPException(503) from None
        return HTMLResponse(PAGE, headers={"Content-Security-Policy": CSP})

    @app.get("/docs/theme.css", include_in_schema=False)
    def stylesheet(request: Request):
        authorize(request)
        path = Path(__file__).resolve().parents[1] / "ui/static/swagger-theme.css"
        return Response(path.read_text(encoding="utf-8"), media_type="text/css")

    @app.get("/docs/init.js", include_in_schema=False)
    def initializer(request: Request):
        authorize(request)
        return Response(INIT, media_type="text/javascript")

    @app.get("/docs/assets/{name}", include_in_schema=False)
    def resource(request: Request, name: str):
        authorize(request)
        if name not in swagger_assets.ASSETS:
            raise HTTPException(404)
        try:
            content = swagger_assets.asset(directory, name)
        except (OSError, ValueError):
            raise HTTPException(503) from None
        return Response(content, media_type=swagger_assets.ASSETS[name])
