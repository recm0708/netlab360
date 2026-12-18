"""Integración HTTP optativa de trabajos, sin instalar ni activar el servicio web."""
import json
import logging
import uuid

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from . import jobs, sessions, identity_access
from .auth_http import COOKIE, MAX_BODY, require_origin
from .job_contract import catalog, select
from .probe_broker import unique_object
from .stream_protocol import STREAM_ACTIONS

LOG = logging.getLogger(__name__)


def dispatch(directory, job_id, transport, stream_transport=None, *, auth=None):
    """Ejecutar una sola vez; conservar la reserva si no hay confirmación de limpieza."""
    try:
        job = (jobs.claim(directory, job_id, auth=auth) if auth is not None
               else jobs.claim(directory, job_id))
        if job is None:
            return
    except (ValueError, OSError):
        LOG.warning("No se pudo reclamar el trabajo %s", job_id)
        return
    # Seleccionamos el transporte de streaming solo si está configurado y el trabajo lo autoriza.
    try:
        if job["data"].get("stream_enabled") is True:
            if stream_transport is None:
                raise ValueError("STREAM_NOT_CONFIGURED")
            reply = stream_transport(job["data"]["selection"],
                lambda event: jobs.append_progress(directory, job_id, event),
                lambda: jobs.cancellation_requested(directory, job_id))
            if reply.get("kind") != "final" or reply.get("cleanup_verified") is not True:
                jobs.note_uncertain(directory, job_id, "BROKER_UNCONFIRMED")
                return
            if reply.get("status") == "CANCELLED":
                jobs.finish_cancelled(directory, job_id, cleanup_verified=True)
                return
            reply = dict(reply, schema="NETLAB360_S08_BROKER_V1")
        else:
            reply = transport(job["data"]["selection"])
        if (reply.get("schema") != "NETLAB360_S08_BROKER_V1"
                or reply.get("status") != "OK"
                or type(reply.get("result")) is not dict):
            jobs.note_uncertain(directory, job_id, "BROKER_UNCONFIRMED")
            return
        result = reply["result"]
        if result.get("transport") != "OK":
            jobs.note_uncertain(directory, job_id, "EXECUTION_UNCONFIRMED")
            return
        jobs.finish(directory, job_id, result, cleanup_verified=True)
    except Exception:
        # No liberar ni reintentar una ejecución cuyo resultado se desconoce.
        LOG.warning("Resultado no confirmado del trabajo %s", job_id)
        try:
            jobs.note_uncertain(directory, job_id, "EXECUTION_UNCONFIRMED")
        except Exception:
            LOG.error("No se pudo registrar incertidumbre del trabajo %s", job_id)


def identifier(value):
    try:
        if str(uuid.UUID(value)) != value:
            raise ValueError()
    except (ValueError, AttributeError):
        raise HTTPException(404) from None
    return value


def translate(exc):
    codes = {"OPERATOR_REQUIRED": 403, "JOB_NOT_FOUND": 404, "JOB_BUSY": 409,
             "INVALID_JOB_TRANSITION": 409, "JOB_SCHEMA_UNSUPPORTED": 404}
    return HTTPException(codes.get(str(exc), 400))


async def payload(request):
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(415)
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_BODY:
            raise HTTPException(413)
        raw.extend(chunk)
    try:
        body = json.loads(bytes(raw), object_pairs_hook=unique_object)
        return select(body).parameters()
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise HTTPException(400) from None


def register_jobs(app: FastAPI, directory, transport, stream_transport=None):
    """Registrar exclusivamente con transporte explícito; no hay activación implícita."""
    def credentials(request):
        """Pasar el comprobante v4 solo en memoria al consumidor transaccional."""
        if not identity_access.v4_enabled(request):
            return {}
        return {'auth': (identity_access.session_cookie(request), request.headers.get('x-csrf-token'))}

    async def operator(request, *, write=False):
        # El segundo permiso solo se admite en v4; no proyectamos SUPPORT a OPERATOR.
        try:
            return await run_in_threadpool(identity_access.authorize, request, directory,
                                           'probes:execute', legacy_roles=('OPERATOR',), write=write)
        except HTTPException as exc:
            if exc.status_code != 403 or not identity_access.v4_enabled(request):
                raise
            return await run_in_threadpool(identity_access.authorize, request, directory,
                                           'probes:limited', write=write)

    @app.get("/api/v1/jobs/catalog")
    async def job_catalog(request: Request):
        actor = await operator(request)
        rows = [dict(row, execution_enabled=True,
                     live_progress=stream_transport is not None and row["action"] in STREAM_ACTIONS,
                     active_cancel=stream_transport is not None and row["action"] in STREAM_ACTIONS)
                for row in catalog() if actor["role"] != "SUPPORT" or jobs.limited_selection(row)]
        return {"selections": rows, "transport_configured": True,
                "network_mutations_authorized": False}

    @app.get("/api/v1/jobs")
    async def job_history(request: Request):
        actor = await operator(request)
        try:
            rows = await run_in_threadpool(jobs.history, directory, actor["username"], **credentials(request))
        except ValueError as exc:
            raise translate(exc) from None
        return {"jobs": rows, "limit": 50}

    @app.post("/api/v1/jobs", status_code=202)
    async def submit(request: Request, background: BackgroundTasks):
        actor = await operator(request, write=True)
        selection = await payload(request)
        if actor["role"] == "SUPPORT" and not jobs.limited_selection(selection):
            raise HTTPException(403)
        try:
            job = await run_in_threadpool(jobs.enqueue, directory, actor["username"], selection,
                                          stream_enabled=stream_transport is not None, **credentials(request))
        except ValueError as exc:
            raise translate(exc) from None
        background.add_task(dispatch, directory, job["job_id"], transport, stream_transport, **credentials(request))
        return job

    @app.get("/api/v1/jobs/{job_id}")
    async def read_job(job_id: str, request: Request):
        actor = await operator(request)
        try:
            return await run_in_threadpool(jobs.get, directory, actor["username"], identifier(job_id), **credentials(request))
        except ValueError as exc:
            raise translate(exc) from None

    @app.post("/api/v1/jobs/{job_id}/cancel")
    async def cancel(job_id: str, request: Request):
        actor = await operator(request, write=True)
        try:
            return await run_in_threadpool(jobs.request_cancel, directory, actor["username"], identifier(job_id), **credentials(request))
        except ValueError as exc:
            raise translate(exc) from None
