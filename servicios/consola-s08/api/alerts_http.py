"""Consulta autenticada de alertas y transiciones históricas, sin destinos libres."""
import asyncio
import time

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from . import alerts_reader, notification_reader, sessions
from . import identity_access
from .auth_http import COOKIE


# Compartimos una guarda de adquisición y resolvemos la sesión antes de consultar las alertas.
def register_alerts(app, directory):
    gate = asyncio.Lock()
    last = float("-inf")

    async def actor(request):
        return await run_in_threadpool(identity_access.authorize, request, directory, 'alerts:read')

    @app.get("/api/v1/alerts")
    async def alerts(request: Request):
        nonlocal last
        identity = await actor(request)
        if request.query_params:
            raise HTTPException(400)
        if gate.locked() or time.monotonic() - last < 2:
            raise HTTPException(429, headers={"Retry-After": "2"})
        async with gate:
            last = time.monotonic()
            result = await run_in_threadpool(alerts_reader.collect, directory)
            if await actor(request) != identity:
                raise HTTPException(403)
        return result


    notification_gate = asyncio.Lock()
    notification_last = float("-inf")

    # La consulta de notificaciones valida el alcance solicitado y aplica autorización antes de acceder a la fuente correspondiente.
    @app.get("/api/v1/alerts/notifications/{scope}")
    async def notifications(request: Request, scope: str):
        nonlocal notification_last
        identity = await actor(request)
        if request.query_params or scope not in (*notification_reader.SCOPES, "all"):
            raise HTTPException(400)
        if scope in ("validation", "all"):
            # La validación no se concede por acceso general a las alertas.
            if identity_access.v4_enabled(request):
                await run_in_threadpool(identity_access.authorize, request, directory, 'probes:execute')
            elif identity["role"] != "OPERATOR":
                raise HTTPException(403)
        if notification_gate.locked() or time.monotonic() - notification_last < 2:
            raise HTTPException(429, headers={"Retry-After": "2"})
        async with notification_gate:
            notification_last = time.monotonic()
            # Aplicamos a la consulta conjunta la autorización de ambos ámbitos.
            if scope == "all":
                result = await run_in_threadpool(notification_reader.collect_all)
            else:
                result = await run_in_threadpool(notification_reader.collect, scope)
            if scope in ('validation', 'all') and identity_access.v4_enabled(request):
                await run_in_threadpool(identity_access.authorize, request, directory, 'probes:execute')
            if await actor(request) != identity:
                raise HTTPException(403)
        return result
