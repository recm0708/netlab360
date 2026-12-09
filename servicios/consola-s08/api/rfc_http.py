"""Exponemos únicamente catálogo y vista previa de RFC autenticadas."""
import json
from fastapi import FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from . import sessions
from .auth_http import COOKIE, MAX_BODY, require_origin
from .rfc_contract import catalog, preview


def unique_object(pairs):
    """Rechazar claves duplicadas en vez de aceptar el último valor."""
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("DUPLICATE_KEY")
        out[key] = value
    return out


def register_rfc(app: FastAPI, directory):
    """No registramos rutas de aprobación, consumo ni ejecución."""
    async def identity(request, *, operator=False, csrf=False):
        token = request.cookies.get(COOKIE)
        actor = await run_in_threadpool(sessions.resolve, directory, token)
        if actor is None:
            raise HTTPException(401)
        if actor["role"] not in ("VIEWER", "OPERATOR") or (operator and actor["role"] != "OPERATOR"):
            raise HTTPException(403)
        if csrf:
            require_origin(request)
            verified = await run_in_threadpool(sessions.resolve, directory, token,
                csrf=request.headers.get("x-csrf-token"), require_csrf=True)
            if verified != actor:
                raise HTTPException(403)
        return actor

    @app.get("/api/v1/rfcs/catalog", summary="Consultar catálogo de intervenciones supervisadas")
    async def read_catalog(request: Request):
        await identity(request)
        if request.query_params:
            raise HTTPException(400)
        return {"schema": "NETLAB360_S08_RFC_CATALOG_V1", "mode": "PREVIEW_ONLY",
                "scenarios": catalog(), "approval_granted": False,
                "network_mutations_authorized": False}

    @app.post("/api/v1/rfcs/preview", summary="Previsualizar una intervención sin autorizarla")
    async def read_preview(request: Request):
        actor = await identity(request, operator=True, csrf=True)
        if request.query_params:
            raise HTTPException(400)
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            raise HTTPException(415)
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > MAX_BODY:
                raise HTTPException(413)
            raw.extend(chunk)
        try:
            result = preview(json.loads(bytes(raw), object_pairs_hook=unique_object))
        except (ValueError, TypeError, RecursionError, UnicodeError):
            raise HTTPException(400) from None
        if await identity(request, operator=True, csrf=True) != actor:
            raise HTTPException(403)
        return result
