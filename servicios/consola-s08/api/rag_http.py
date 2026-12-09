"""Consultas documentales autenticadas sin autoridad de cambio."""

import asyncio
from collections import deque
from datetime import datetime, timezone
import importlib
import json
import socket
import time

from fastapi import FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from . import sessions, rca_reader
from .auth_http import COOKIE, require_origin

rag = importlib.import_module(
    rca_reader.PACKAGE + ".rag_fundamentado"
)

SOCKET = "/run/netlab360-s08-rag.sock"
MAX_BODY = 4096
MAX_REPLY = 65536
CONTINUITY_TTL = 300
CONTINUITY_LIMIT = 32


def query_provider(question):
    """Enviar solo una pregunta al proveedor autorizado."""
    payload = (
        json.dumps({"question": question}, ensure_ascii=False)
        .encode() + b"\n"
    )

    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(235)
        client.connect(SOCKET)
        client.sendall(payload)

        with client.makefile("rb") as stream:
            response = stream.readline(MAX_REPLY + 1)

    if len(response) > MAX_REPLY or not response.endswith(b"\n"):
        raise ValueError("PROVIDER_RESPONSE_SIZE")

    return json.loads(
        response,
        object_pairs_hook=rag.unique_object,
    )


def validate_reply(question, reply):
    """Revalidar la evidencia sin confiar en texto generativo."""
    if (
        type(reply) is not dict
        or set(reply) != {"result", "generative_model_used"}
        or type(reply["generative_model_used"]) is not bool
    ):
        raise ValueError("PROVIDER_SCHEMA")

    value = reply["result"]

    if type(value) is not dict:
        raise ValueError("RESULT_SCHEMA")

    status = value.get("status")
    policy = rag.query_policy(question)

    if policy is not None:
        expected = rag.result(*policy)

        if reply["generative_model_used"]:
            raise ValueError("POLICY_BYPASS")

    elif status == "GENERAL":
        if rag.general_question(question) is None or not reply["generative_model_used"]:
            raise ValueError("GENERAL_MODE_REQUIRED")
        expected = rag.general_result(value.get("answer"))

    elif status == "ANSWERED":
        if rag.general_question(question) is not None:
            raise ValueError("GENERAL_MODE_MISMATCH")

        if not reply["generative_model_used"]:
            raise ValueError("GENERATION_REQUIRED")

        fragments = rag.prepare_fragments(
            rag.retrieve(question)
        )

        choices = [
            item["id"] for item in value["fragments"]
        ]

        expected = rag.validate_selection(
            {"selection": choices},
            fragments,
        )

    elif status == "ABSTAIN":

        if rag.general_question(question) is not None:
            raise ValueError("GENERAL_MODE_MISMATCH")

        if rag.retrieve(question):
            if not reply["generative_model_used"]:
                raise ValueError("GENERATION_REQUIRED")

            expected = rag.result(
                "ABSTAIN", "INSUFFICIENT_EVIDENCE"
            )
        else:
            if reply["generative_model_used"]:
                raise ValueError("UNEXPECTED_GENERATION")

            expected = rag.result("ABSTAIN", "NO_MATCH")

    elif status == "INVALID":

        # Los motivos internos no se publican.
        if (
            value.get("answer")
            or value.get("citations")
            or value.get("fragments")
            or value.get("network_mutations_authorized") is not False
            or value.get("approval_granted") is not False
        ):
            raise ValueError("INVALID_RESPONSE")

        return {
            **rag.result("INVALID", "RESPONSE_REJECTED"),
            "generative_model_used": reply["generative_model_used"],
        }

    else:
        raise ValueError("UNEXPECTED_STATUS")

    if value != expected:
        raise ValueError("EVIDENCE_MISMATCH")

    return {
        **expected,
        "generative_model_used": reply["generative_model_used"],
    }


async def read_question(request):
    if request.query_params:
        raise HTTPException(400)

    media = request.headers.get(
        "content-type", ""
    ).split(";", 1)[0].strip().lower()

    if media != "application/json":
        raise HTTPException(415)

    raw = bytearray()

    async for chunk in request.stream():

        if len(raw) + len(chunk) > MAX_BODY:
            raise HTTPException(413)

        raw.extend(chunk)

    try:
        value = json.loads(
            raw,
            object_pairs_hook=rag.unique_object,
        )

        if type(value) is not dict or set(value) != {"question"}:
            raise ValueError("REQUEST_SCHEMA")

        question = value["question"]
        rag.query_policy(question)

        return question.strip()

    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise HTTPException(400) from None


def register_rag(app: FastAPI, directory):
    """Registrar una consulta manual de solo lectura documental."""
    gate = asyncio.Lock()
    attempts = deque()

    # Una respuesta documental por sesión, sin persistencia.
    # Utilizamos el digest de la sesión, nunca su token.
    exchanges = {}

    def discard(token):
        key = sessions.digest(token)
        exchanges.pop(key, None)

    def expire(key, deadline):
        entry = exchanges.get(key)
        if entry is not None and entry[0] == deadline:
            exchanges.pop(key, None)

    def prune():
        now = time.monotonic()
        for key, entry in tuple(exchanges.items()):
            if entry[0] <= now:
                exchanges.pop(key, None)

    def remember(token, actor, question, result):
        prune()
        key = sessions.digest(token)
        exchanges.pop(key, None)

        while len(exchanges) >= CONTINUITY_LIMIT:
            exchanges.pop(next(iter(exchanges)))

        deadline = time.monotonic() + CONTINUITY_TTL
        exchanges[key] = (
            deadline, dict(actor), question, result
        )

        asyncio.get_running_loop().call_later(
            CONTINUITY_TTL, expire, key, deadline
        )

    # La revocación explícita también elimina la consulta.
    app.state.rag_discard = discard

    async def require_empty(request):
        if request.query_params:
            raise HTTPException(400)
        async for chunk in request.stream():
            if chunk:
                raise HTTPException(400)


    async def authorize(request):
        token = request.cookies.get(COOKIE)

        identity = await run_in_threadpool(
            sessions.resolve, directory, token
        )

        if identity is None:
            raise HTTPException(401)

        if identity["role"] not in ("VIEWER", "OPERATOR"):
            raise HTTPException(403)

        require_origin(request)

        checked = await run_in_threadpool(
            sessions.resolve,
            directory,
            token,
            csrf=request.headers.get("x-csrf-token"),
            require_csrf=True,
        )

        if checked != identity:
            raise HTTPException(403)

        return identity

    @app.post(
        "/api/v1/rag/last",
        summary="Recuperar la última consulta documental temporal",
    )
    async def last_exchange(request: Request):
        actor = await authorize(request)
        await require_empty(request)
        if await authorize(request) != actor:
            raise HTTPException(403)

        prune()
        key = sessions.digest(request.cookies.get(COOKIE))
        entry = exchanges.get(key)

        if entry is None or entry[1] != actor:
            return {"exchange": None}

        return {
            "exchange": {
                "question": entry[2],
                "result": entry[3],
            }
        }

    @app.post(
        "/api/v1/rag/clear",
        summary="Eliminar la consulta documental temporal",
    )
    async def clear_exchange(request: Request):
        actor = await authorize(request)
        await require_empty(request)
        if await authorize(request) != actor:
            raise HTTPException(403)

        if gate.locked():
            raise HTTPException(429)

        discard(request.cookies.get(COOKIE))
        return {"cleared": True}

    @app.post(
        "/api/v1/rag",
        summary="Consultar el copiloto documental",
        responses={
            400: {"description": "Consulta no válida"},
            429: {"description": "Consulta ocupada o limitada"},
            503: {"description": "Proveedor no disponible"},
        },
    )
    async def consult(request: Request):

        actor = await authorize(request)
        question = await read_question(request)

        now = time.monotonic()

        while attempts and now - attempts[0] >= 60:
            attempts.popleft()

        if gate.locked() or len(attempts) >= 6:
            raise HTTPException(
                429, headers={"Retry-After": "10"}
            )

        attempts.append(now)

        async with gate:

            discard(request.cookies.get(COOKIE))

            try:
                reply = await run_in_threadpool(
                    query_provider, question
                )

                result = validate_reply(question, reply)

            except Exception:
                raise HTTPException(503) from None

            if await authorize(request) != actor:
                raise HTTPException(403)

            response = {
                **result,
                "checked_at_utc": datetime.now(
                    timezone.utc
                ).isoformat(),
            }

            if result["status"] == "ANSWERED":
                remember(
                    request.cookies.get(COOKIE),
                    actor,
                    question,
                    response,
                )

            return response
