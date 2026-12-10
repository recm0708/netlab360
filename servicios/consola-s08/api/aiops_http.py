"""Consulta AIOps de solo lectura mediante sesión local."""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from . import aiops_reader, sessions
from .auth_http import COOKIE
from .models import PublicModel


class AiopsResponse(PublicModel):
    """Proyección asesora con vigencia separada y sin autoridad."""

    schema_id: Literal[
        "NETLAB360_S08_AIOPS_RESPONSE_V1"
    ] = Field(alias="schema")

    mode: Literal["READ_ONLY_ADVISORY"]
    checked_at_utc: str
    transport: Literal["OK", "NOT_STARTED", "INVALID", "UNAVAILABLE"]

    status: Literal[
        "RECENT_WINDOW", "HISTORICAL", "ABSTAIN_WINDOW",
        "FUTURE", "NOT_STARTED", "INVALID", "UNAVAILABLE"
    ]

    valid_for_ms: int = Field(ge=0, le=60000)
    cut: dict[str, Any] | None

    intent_transport: Literal[
        "OK", "NOT_STARTED", "INVALID", "UNAVAILABLE"
    ]

    intent_status: Literal[
        "RECENT_WINDOW", "HISTORICAL", "FUTURE",
        "NOT_STARTED", "INVALID", "UNAVAILABLE",
        "CUT_MISMATCH", "NO_RCA"
    ]

    intent_valid_for_ms: int = Field(ge=0, le=30000)
    intent: dict[str, Any] | None
    catalog: dict[str, Any]

    root_cause: Literal[None]
    confirmed_incidents: Literal[0]
    ground_truth: Literal["UNKNOWN"]
    authorization_evidence: Literal[False]
    approval_granted: Literal[False]
    network_mutations_authorized: Literal[False]


def register_aiops(app: FastAPI, directory):
    """Registrar una consulta fija sin parámetros ni acciones activas."""

    gate = asyncio.Lock()

    # Resolvemos la sesión antes de consultar AIOps y limitamos la lectura a los roles admitidos.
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

    # Rechazamos parámetros libres y consultas simultáneas; comprobamos de nuevo la identidad al terminar la adquisición.
    @app.get(
        "/api/v1/aiops",
        response_model=AiopsResponse,
        summary="Consultar incidentes, recomendaciones e intención",
        responses={
            400: {"description": "Parámetros no admitidos"},
            429: {"description": "Consulta en curso"},
            503: {"description": "Consulta no disponible"},
        }
    )
    async def read_aiops(request: Request) -> AiopsResponse:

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
                    aiops_reader.collect
                )

                response = AiopsResponse(**result)

            except Exception:

                raise HTTPException(503) from None

            current = await authorize(request)

            if current != actor:

                raise HTTPException(403)

            return response
