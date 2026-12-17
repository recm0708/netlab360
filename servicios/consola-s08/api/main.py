"""Servidor de arranque S08: metadatos públicos, loopback y ninguna mutación."""
from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .models import ApiError, Capabilities, Health
from . import recovery_gate as gate

HOST = "127.0.0.1"
PORT = 9140


def create_app(directory: Path | None = None, *, job_transport=None, job_stream=None, console_port=9140, rfc_transport=None, identity_key=None, identity_rename_enabled=False, rfc_approval_transport=None) -> FastAPI:
    """Crear la API de arranque o habilitar identidades sobre una base v2 explícita."""
    if os.geteuid() == 0:
        raise RuntimeError("S08_ROOT_FORBIDDEN")

    if console_port not in (9140, 9145) or (job_stream is not None and job_transport is None):
        raise ValueError("INVALID_CONSOLE_CONFIGURATION")
    if job_transport is not None and directory is None:
        raise ValueError("JOB_STORAGE_REQUIRED")

    # La clave explícita selecciona v4: nunca activar autenticación nueva por detección implícita.
    if identity_key is not None and directory is None:
        raise ValueError("IDENTITY_STORAGE_REQUIRED")
    # El esquema v7 no habilita cambios de cuenta por sí solo; exigimos una decisión del despliegue dedicado.
    if type(identity_rename_enabled) is not bool or (identity_rename_enabled and (identity_key is None or console_port != 9140)):
        raise ValueError("INVALID_IDENTITY_RENAME_MODE")
    # Solo el despliegue dedicado habilita el transporte de propuestas.
    rfc_flag=os.environ.get("NETLAB360_S08_SUPERVISED_RFC", "0")
    if rfc_flag not in ("0", "1"):
        raise ValueError("INVALID_RFC_MODE")
    if identity_key is None and rfc_transport is None and rfc_flag=="1" and console_port==9140 and directory is not None:
        from .rfc_supervised_client import request as rfc_transport
    if rfc_transport is not None and directory is None:
        raise ValueError("RFC_STORAGE_REQUIRED")

    if rfc_approval_transport is not None and (
        directory is None or identity_key is None
        or rfc_transport is None or console_port != 9140
    ):
        raise ValueError("INVALID_RFC_APPROVAL_CONFIGURATION")

    app = FastAPI(title="NETLAB360 API", version="0.1.0",
                  docs_url=None, redoc_url=None, openapi_url=None)

    app.state.allowed_origins = frozenset(f"http://{host}:{console_port}" for host in ("127.0.0.1", "localhost"))

    @app.middleware("http")
    async def response_headers(request: Request, call_next):
        # Las respuestas no deben quedar en cachés ni interpretarse como HTML.
        # La guarda es adicional a RBAC: durante recuperación no se ejecutan rutas operacionales.
        if gate.enabled() and not gate.allowed(request.method, request.url.path, gate.state()):
            response = JSONResponse({'error':'RECOVERY_NOT_READY'},status_code=503)
        else:
            response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        return response

    # Rechazar Host arbitrario; no confiar en cabeceras de proxy.
    app.add_middleware(TrustedHostMiddleware,
                       allowed_hosts=["127.0.0.1", "localhost"],
                       www_redirect=False)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        code = {400: "BAD_REQUEST", 401: "UNAUTHENTICATED", 403: "FORBIDDEN",
                404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED", 413: "BODY_TOO_LARGE",
                415: "UNSUPPORTED_MEDIA_TYPE", 429: "RATE_LIMITED", 503: "UNAVAILABLE"}.get(
            exc.status_code, "HTTP_ERROR")
        payload = ApiError(error=code)
        return JSONResponse(payload.model_dump(mode="json"),
                            status_code=exc.status_code, headers=exc.headers)

    mode = ("AUTHENTICATED_JOBS" if job_transport is not None else
            "AUTHENTICATED_READ_ONLY" if directory is not None else "BOOTSTRAP_READ_ONLY")

    @app.get("/healthz", response_model=Health)
    async def health() -> Health:
        return Health(generated_at_utc=datetime.now(timezone.utc), mode=mode)

    @app.get("/api/v1/capabilities", response_model=Capabilities)
    async def capabilities() -> Capabilities:
        return Capabilities(mode=mode, persistence_enabled=directory is not None,
                            authentication_enabled=directory is not None,
                            source_readers_enabled=directory is not None,
                            diagnostics_enabled=directory is not None,
                            advisory_enabled=directory is not None,
                            frontend_enabled=directory is not None)

    # El registro de rutas de autenticación selecciona un único esquema según el material de identidad disponible; no mezcla login legado y V4.
    if directory is not None:
        if identity_key is None:
            from .auth_http import register
            register(app, directory)
        else:
            # V4 usa exclusivamente sus rutas, cookies y alcance; nunca se registra el login legado.
            from fastapi.exceptions import RequestValidationError
            from .identity_http import register_identity
            app.state.identity_v4_enabled = True
            register_identity(app, directory, identity_key, rename_enabled=identity_rename_enabled)

            @app.exception_handler(RequestValidationError)
            async def invalid_identity_request(request, exc):
                # No reflejar valores de entrada ni mensajes que puedan incluir secretos.
                return JSONResponse(ApiError(error="BAD_REQUEST").model_dump(mode="json"),status_code=400)
        from .health_http import register_health
        register_health(app, directory)
        from .technology_http import register_technology
        register_technology(app, directory)
        from .source_http import register_sources
        acquire = register_sources(app, directory)
        from .rca_http import register_rca
        register_rca(app, directory)
        from .aiops_http import register_aiops
        register_aiops(app, directory)
        from .rag_http import register_rag
        register_rag(app, directory)
        from .rfc_http import register_rfc
        register_rfc(app, directory, rfc_transport, rfc_approval_transport)
        from .debug_http import register_debug
        register_debug(app, directory, acquire, health, capabilities)
        from .history_http import register_history
        register_history(app, directory)
        from .observability_http import register_observability
        register_observability(app, directory)
        from .topology_http import register_topology
        register_topology(app, directory)
        from .alerts_http import register_alerts
        register_alerts(app, directory)
        from .notification_center_http import register_notification_center
        register_notification_center(app, directory, rfc_transport)
        # Seleccionamos las rutas y navegación correspondientes a la generación de identidad.
        if identity_key is None:
            from .ui_http import register_ui
            register_ui(app, directory)
        else:
            from .identity_ui import register_identity_ui
            register_identity_ui(app, directory)
        from .docs_http import register_docs
        register_docs(app, directory)
        if job_transport is not None:
            from .jobs_http import register_jobs
            register_jobs(app, directory, job_transport, job_stream)

    return app


def main() -> None:
    """Iniciar solo en loopback, sin recarga ni cabeceras de proxy."""
    import uvicorn

    from .storage import default_dir

    flag = os.environ.get("NETLAB360_S08_AUTH", "0")
    if flag not in ("0", "1"):
        raise ValueError("INVALID_AUTH_MODE")
    directory = default_dir() if flag == "1" else None
    uvicorn.run(create_app(directory), host=HOST, port=PORT, reload=False,
                proxy_headers=False, server_header=False, access_log=False)


if __name__ == "__main__":
    main()
