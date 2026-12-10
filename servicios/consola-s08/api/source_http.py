"""Ruta de observaciones protegida por sesión y adquisición acotada."""
from __future__ import annotations

import asyncio

from fastapi import FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from . import readers, sessions, prometheus_reader, inference_reader, advisory_reader
from . import identity_access
from .auth_http import COOKIE
from .models import SourceBatch, SourceObservation


def register_sources(app: FastAPI, directory):
    """Exponer solo observaciones normalizadas; sin URL ni comandos del cliente."""
    # Un lector lento no impide adquirir otra fuente; máximo cuatro lecturas.
    gates = {name: asyncio.Lock() for name in ("sources", "metrics", "diagnostics", "advisory")}

    async def acquire(request: Request, source: str, collector) -> SourceBatch:
        identity = await run_in_threadpool(identity_access.authorize, request, directory, 'network:read')
        if request.query_params:
            raise HTTPException(400)
        gate = gates[source]
        if gate.locked():
            raise HTTPException(429, headers={"Retry-After": "3"})
        async with gate:
            rows = await run_in_threadpool(collector)
            # No entregamos observaciones v4 a una sesión revocada durante la lectura.
            if identity_access.v4_enabled(request) and await run_in_threadpool(
                    identity_access.authorize, request, directory, 'network:read') != identity:
                raise HTTPException(403)
        return SourceBatch(observations=[SourceObservation(**row) for row in rows])

    @app.get("/api/v1/sources", response_model=SourceBatch)
    async def sources(request: Request) -> SourceBatch:
        return await acquire(request, "sources", readers.collect)

    @app.get("/api/v1/metrics", response_model=SourceBatch)
    async def metrics(request: Request) -> SourceBatch:
        return await acquire(request, "metrics", prometheus_reader.collect)

    @app.get("/api/v1/diagnostics", response_model=SourceBatch)
    async def diagnostics(request: Request) -> SourceBatch:
        return await acquire(request, "diagnostics", inference_reader.collect)

    @app.get("/api/v1/advisory", response_model=SourceBatch)
    async def advisory(request: Request) -> SourceBatch:
        return await acquire(request, "advisory", advisory_reader.collect)

    # Reutilizamos los mismos límites y lectores en el diagnóstico técnico.
    return acquire
