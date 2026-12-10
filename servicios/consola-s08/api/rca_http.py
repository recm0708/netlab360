"""Ruta RCA de solo lectura protegida mediante sesión local."""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import rca_reader, sessions
from .auth_http import COOKIE
from .models import PublicModel


class RcaResponse(PublicModel):
    """Resultado de diagnóstico con vigencia y autoridad explícitas."""

    schema_id: Literal[
        "NETLAB360_S08_RCA_RESPONSE_V1"
    ] = Field(alias="schema")

    mode: Literal["READ_ONLY_ADVISORY"]

    transport: Literal[
        "OK", "INVALID", "NOT_STARTED", "UNAVAILABLE"
    ]

    status: Literal[
        "RECENT_WINDOW",
        "HISTORICAL",
        "ABSTAIN_WINDOW",
        "FUTURE",
        "INVALID",
        "NOT_STARTED",
        "UNAVAILABLE",
    ]

    checked_at_utc: str

    usable_as_current: bool

    freshness: dict[str, Any] | None

    snapshot: dict[str, Any] | None

    current_diagnosis: dict[str, Any] | None

    infrastructure_state: Literal["UNKNOWN"]

    ground_truth: Literal["UNKNOWN"]

    root_cause: Literal[None]

    confirmed_incidents: Literal[0]

    authorization_evidence: Literal[False]

    network_mutations_authorized: Literal[False]


def register_rca(app: FastAPI, directory):
    """Registrar una consulta fija sin parámetros ni acciones activas."""

    gate = asyncio.Lock()

    # Exigimos sesión vigente y rol permitido antes de acceder a la fuente RCA.
    async def authorize(request):

        identity = await run_in_threadpool(
            sessions.resolve,
            directory,
            request.cookies.get(COOKIE),
        )

        if identity is None:

            raise HTTPException(401)

        if identity["role"] not in (
            "VIEWER", "OPERATOR"
        ):

            raise HTTPException(403)

        return identity

    # Limitamos la concurrencia y saneamos errores del proveedor; no entregamos resultados a una sesión sustituida.
    @app.get(
        "/api/v1/rca",
        response_model=RcaResponse,
        summary="Consultar diagnóstico operacional",
        responses={
            400: {"description": "Parámetros no admitidos"},
            429: {"description": "Consulta en curso"},
            503: {"description": "Consulta no disponible"},
        }
    )
    async def read_rca(request: Request) -> RcaResponse:

        actor = await authorize(request)

        if request.query_params:

            raise HTTPException(400)

        if gate.locked():

            raise HTTPException(
                429,
                headers={"Retry-After": "3"}
            )

        async with gate:

            try:

                result = await run_in_threadpool(
                    rca_reader.collect
                )

                response = RcaResponse(**result)

            except Exception:

                raise HTTPException(503) from None

            current = await authorize(request)

            if current != actor:

                raise HTTPException(403)

            return response
