"""Consultas documentales autenticadas sin autoridad de cambio."""

import asyncio
from collections import deque
from datetime import datetime, timezone
import importlib
import json
import re
import socket
import time

from fastapi import FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from . import sessions, rca_reader
from . import identity_access
from .auth_http import COOKIE, require_origin

rag = importlib.import_module(
    rca_reader.PACKAGE + ".rag_fundamentado"
)

SOCKET = "/run/netlab360-s08-rag.sock"
MAX_BODY = 4096
MAX_REPLY = 65536
CONTINUITY_TTL = 300
CONTINUITY_LIMIT = 32
HISTORY_LIMIT = 12
HISTORY_STATUSES = frozenset({"ANSWERED", "GENERAL", "GUIDANCE"})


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

    # La política local tiene precedencia sobre cualquier respuesta generativa y se reconstruye el resultado esperado para detectar suplantaciones.
    if policy is not None:
        expected = rag.result(*policy)

        if reply["generative_model_used"]:
            raise ValueError("POLICY_BYPASS")

    # La respuesta de conocimiento general requiere selección explícita de modalidad y generación acreditada.
    elif status == "GENERAL":
        if rag.general_question(question) is None or not reply["generative_model_used"]:
            raise ValueError("GENERAL_MODE_REQUIRED")
        expected = rag.general_result(value.get("answer"))

    # Para una respuesta documental comprobamos la modalidad y reconstruimos los fragmentos autorizados antes de admitir las citas.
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

    # La abstención debe corresponder a la evidencia disponible y no puede sustituir una consulta general explícita.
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


def documented_ospf_costs(question):
    """Responder preguntas directas sobre el perfil documental, no estado vivo."""
    if rag.query_policy(question) is not None or rag.general_question(question) is not None:
        return None
    normalized = rag.normalized_question(question)
    if re.fullmatch(
        r"(?:cuales son los |cual es el |que )cost(?:os?|es?) ospf(?: de netlab360)?",
        normalized,
    ) is None:
        return None
    # La evidencia procede exclusivamente del índice de identidad verificada.
    fragments = rag.prepare_fragments(rag.retrieve("costos OSPF SoT"))
    selected = [row for row in fragments if row["source_id"] == "COST"
                and re.search(r"\b\d+ principal,\s*\d+ respaldo\b", row["text"])]
    if len(selected) != 1:
        raise ValueError("DOCUMENTED_COST_PROFILE_UNAVAILABLE")
    value = rag.validate_selection({"selection": [selected[0]["id"]]}, fragments)
    return {**value, "generative_model_used": False}


# Limitamos el cuerpo JSON durante la lectura y rechazamos parámetros fuera del contrato.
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

    # La solicitud admite únicamente la pregunta con claves únicas y se valida su política antes de resolver el contexto.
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

    # Historial acotado por sesión, exclusivamente en memoria RAM.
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

    def history(token, actor):
        prune()
        entry = exchanges.get(sessions.digest(token))
        if entry is None or entry[1] != actor:
            return []
        return entry[2]

    def remember(token, actor, question, effective, result):
        records = history(token, actor)[-max(0, HISTORY_LIMIT - 1):] if HISTORY_LIMIT > 1 else []
        records = [*records, {
            "question": question, "effective": effective, "result": result,
        }]
        key = sessions.digest(token)
        exchanges.pop(key, None)
        while len(exchanges) >= CONTINUITY_LIMIT:
            exchanges.pop(next(iter(exchanges)))
        deadline = time.monotonic() + CONTINUITY_TTL
        exchanges[key] = (deadline, dict(actor), records)
        asyncio.get_running_loop().call_later(
            CONTINUITY_TTL, expire, key, deadline
        )

    def resolve_followup(question, token, actor):
        # La consulta original conserva prioridad de seguridad.
        if rag.query_policy(question) is not None:
            return question
        match = re.fullmatch(
            r"\s*(?:continuar\s*:\s*|¿?\s*y\s+)(.+)",
            question, re.I | re.S,
        )
        if match is None:
            return question
        records = history(token, actor)
        if not records or records[-1]["result"]["status"] not in ("ANSWERED", "GENERAL"):
            raise HTTPException(409, "FOLLOWUP_REQUIRES_TOPIC")
        previous = records[-1]["effective"]
        general = rag.general_question(previous)
        current = match.group(1).strip()
        if not current or rag.general_question(current) is not None:
            raise HTTPException(409, "FOLLOWUP_REQUIRES_TOPIC")
        prefix = "Consulta general: " if general is not None else ""
        topic = general if general is not None else previous
        effective = prefix + "Tema anterior: " + topic + "\nPregunta de seguimiento: " + current
        if len(effective) > 300:
            raise HTTPException(409, "FOLLOWUP_REQUIRES_TOPIC")
        # El proveedor y el validador comprueban la pregunta efectiva completa.
        rag.query_policy(effective)
        return effective

    # La revocación explícita también elimina la consulta.
    app.state.rag_discard = discard

    async def require_empty(request):
        if request.query_params:
            raise HTTPException(400)
        async for chunk in request.stream():
            if chunk:
                raise HTTPException(400)


    # Comprobamos la sesión, el rol, el origen y la autorización antes de consultar el proveedor.
    async def authorize(request):
        return await run_in_threadpool(identity_access.authorize, request, directory,
                                       'rag:query', legacy_roles=('VIEWER','OPERATOR'), write=True)

    @app.post(
        "/api/v1/rag/last",
        summary="Recuperar el historial temporal de consultas autorizadas",
    )
    async def last_exchange(request: Request):
        actor = await authorize(request)
        await require_empty(request)
        if await authorize(request) != actor:
            raise HTTPException(403)

        records = [
            {"question": item["question"], "result": item["result"]}
            for item in history(identity_access.session_cookie(request), actor)
        ]
        return {"exchange": records[-1] if records else None, "history": records}

    @app.post(
        "/api/v1/rag/clear",
        summary="Eliminar el historial temporal de consultas",
    )
    async def clear_exchange(request: Request):
        actor = await authorize(request)
        await require_empty(request)
        if await authorize(request) != actor:
            raise HTTPException(403)

        if gate.locked():
            raise HTTPException(429)

        discard(identity_access.session_cookie(request))
        return {"cleared": True}

    # Limitamos consultas simultáneas y frecuencia; la autenticación precede a cualquier trabajo del copiloto.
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

        # Serializamos la resolución contextual y revalidamos la identidad tras consultar el proveedor antes de entregar la respuesta.
        async with gate:
            token = identity_access.session_cookie(request)
            effective = resolve_followup(question, token, actor)

            try:
                result = await run_in_threadpool(documented_ospf_costs, effective)
                if result is None:
                    reply = await run_in_threadpool(query_provider, effective)
                    result = validate_reply(effective, reply)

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

            if result["status"] in HISTORY_STATUSES:
                remember(token, actor, question, effective, response)

            return response
