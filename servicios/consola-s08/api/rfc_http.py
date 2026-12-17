"""Exponemos únicamente catálogo y vista previa de RFC autenticadas."""
import json
import re
from fastapi import FastAPI, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from . import sessions, identity_access, rfc_trace
from .auth_http import COOKIE, MAX_BODY, require_origin
from .rfc_contract import catalog, preview, supervised_catalog, supervised_preview
from . import resilience_catalog

from .rfc_web_approval import EXECUTABLE_ACTIONS


def unique_object(pairs):
    """Rechazar claves duplicadas en vez de aceptar el último valor."""
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("DUPLICATE_KEY")
        out[key] = value
    return out


def register_rfc(app: FastAPI, directory, transport=None, approval_transport=None):
    """Registramos solicitudes y aprobación mediante transportes separados."""
    async def identity(request, *, operator=False, csrf=False):
        # Conservamos catálogo de lectura y solicitudes propias, sin proyectar roles efectivos.
        permission = "rfcs:create" if operator else "network:read"
        legacy = ("OPERATOR",) if operator else ("VIEWER", "OPERATOR")
        return await run_in_threadpool(identity_access.authorize, request, directory, permission,
                                       legacy_roles=legacy, write=csrf)

    @app.get("/api/v1/rfcs/catalog", summary="Consultar catálogo de intervenciones supervisadas")
    async def read_catalog(request: Request):
        actor = await identity(request)
        if request.query_params:
            raise HTTPException(400)
        return {"schema": "NETLAB360_S08_RFC_CATALOG_V1", "mode": "PREVIEW_ONLY",
                "scenarios": supervised_catalog() if transport is not None else catalog(), "resilience": resilience_catalog.project(supervised=transport is not None), "supervised_requests_enabled": transport is not None and (not identity_access.v4_enabled(request) or actor["role"] in ("OPERATOR", "MASTER")), "approval_granted": False,
                "web_executable_actions": sorted(EXECUTABLE_ACTIONS) if approval_transport is not None else [],
                "web_approval_enabled": approval_transport is not None and identity_access.v4_enabled(request) and actor["role"] == "MASTER",
                "network_mutations_authorized": False}

    # Exigimos operador, CSRF y una solicitud JSON válida para la vista previa sin ejecución.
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
            selector = supervised_preview if transport is not None else preview
            result = selector(json.loads(bytes(raw), object_pairs_hook=unique_object))
        except (ValueError, TypeError, RecursionError, UnicodeError):
            raise HTTPException(400) from None
        if await identity(request, operator=True, csrf=True) != actor:
            raise HTTPException(403)
        return result

    if transport is None:
        return

    @app.get('/api/v1/rfcs/audit',summary='Consultar trazabilidad autorizada de intervenciones')
    async def audit_trace(request: Request):
        """Solo lectura v4; el broker vuelve a verificar sesión y alcance de datos."""
        if not identity_access.v4_enabled(request):
            raise HTTPException(404)
        actor=await identity(request)
        role=actor['role']
        if role not in ('MASTER','AUDITOR','SUPPORT'):
            raise HTTPException(403)
        scope='summary' if role=='SUPPORT' else 'full'
        params=list(request.query_params.multi_items())
        if ('scope','approval') in params:
            if role!='MASTER' or approval_transport is None:
                raise HTTPException(403)
            scope='approval'
            params.remove(('scope','approval'))
        permission='rfcs:read:limited' if scope=='summary' else 'rfcs:audit'
        async def authorized():
            return await run_in_threadpool(identity_access.authorize,request,directory,permission)
        if await authorized()!=actor:
            raise HTTPException(403)
        if params and (len(params)!=1 or params[0][0]!='offset' or not re.fullmatch(r'[0-9]{1,5}',params[0][1])):
            raise HTTPException(400)
        offset=int(params[0][1]) if params else 0
        if not rfc_trace.valid_page(offset):
            raise HTTPException(400)
        key=sessions.digest(identity_access.session_cookie(request))
        if key is None:
            raise HTTPException(401)
        try:
            result=await run_in_threadpool(transport,{'op':'supervised_audit','actor':actor['username'],'session':key.hex(),'scope':scope,'offset':offset})
            if type(result) is not dict or result.get('schema')!='NETLAB360_S08_RFC_SUPERVISED_V1' or result.get('ok') is not True or any(result.get(k) is not False for k in ('approval_granted','execution_enabled','network_mutations_authorized')):
                raise ValueError('TRACE_UNAVAILABLE')
            data=rfc_trace.projection(result,scope,offset)
        except (OSError,ValueError,TypeError,KeyError):
            raise HTTPException(503) from None
        if await authorized()!=actor:
            raise HTTPException(403)
        return data

    async def own(request, *, write=False):
        actor=await identity(request,operator=True,csrf=write)
        if request.query_params:
            raise HTTPException(400)
        key=sessions.digest(identity_access.session_cookie(request))
        if key is None:
            raise HTTPException(401)
        return {'actor':actor['username'],'session':key.hex()}

    async def body(request):
        if request.headers.get('content-type','').split(';',1)[0].strip().lower()!='application/json':
            raise HTTPException(415)
        raw=bytearray()
        async for chunk in request.stream():
            if len(raw)+len(chunk)>MAX_BODY: raise HTTPException(413)
            raw.extend(chunk)
        try:
            result=json.loads(bytes(raw),object_pairs_hook=unique_object)
            if type(result) is not dict: raise ValueError('INVALID_BODY')
            return result
        except (ValueError,TypeError,UnicodeError,RecursionError):
            raise HTTPException(400) from None

    async def send(request, owner, op, *, write=False, **fields):
        if await own(request,write=write)!=owner: raise HTTPException(403)
        try:
            reply=await run_in_threadpool(transport,dict(owner,op='supervised_'+op,**fields))
        except (OSError,ValueError,TypeError):
            raise HTTPException(503) from None
        if await own(request,write=write)!=owner: raise HTTPException(403)
        if (type(reply) is not dict or reply.get('schema')!='NETLAB360_S08_RFC_SUPERVISED_V1'
                or type(reply.get('ok')) is not bool or any(reply.get(k) is not False for k in ('approval_granted','execution_enabled','network_mutations_authorized'))):
            raise HTTPException(503)
        if not reply['ok']:
            raise HTTPException({'NOT_FOUND':404,'ROLE_DENIED':403,'REQUEST_BUSY':409,'NOT_PENDING':409,'ID_CONFLICT':409,'CAPACITY':503}.get(reply.get('reason'),400))
        return reply

    @app.get('/api/v1/rfcs/requests',summary='Consultar solicitudes de la sesión actual')
    async def request_list(request:Request):
        return await send(request,await own(request),'list')

    @app.post('/api/v1/rfcs/requests',status_code=202,summary='Registrar solicitud sin autorizar actuación')
    async def create_request(request:Request):
        owner=await own(request,write=True)
        data=await body(request)
        if set(data)!={'id','action'} or type(data['id']) is not str or not re.fullmatch(r'[0-9a-f]{32}',data['id']): raise HTTPException(400)
        try: supervised_preview({'action':data['action']})
        except ValueError: raise HTTPException(400) from None
        return await send(request,owner,'request',write=True,id=data['id'],action=data['action'])

    @app.get('/api/v1/rfcs/requests/{rid}',summary='Consultar una solicitud propia')
    async def get_request(rid:str,request:Request):
        owner=await own(request)
        if not re.fullmatch(r'[0-9a-f]{32}',rid): raise HTTPException(404)
        return await send(request,owner,'get',id=rid)

    @app.post('/api/v1/rfcs/requests/{rid}/cancel',summary='Cancelar una solicitud propia pendiente')
    async def cancel_request(rid:str,request:Request):
        owner=await own(request,write=True)
        if not re.fullmatch(r'[0-9a-f]{32}',rid): raise HTTPException(404)
        if await body(request)!={}: raise HTTPException(400)
        return await send(request,owner,'cancel',write=True,id=rid)


    if approval_transport is None:
        return

    @app.post(
        "/api/v1/rfcs/requests/{rid}/approve",
        summary="Autorizar intervención supervisada mediante MFA",
    )
    async def approve_request(rid: str, request: Request):
        """Delegamos la aprobación vinculada sin ejecutar comandos en FastAPI."""
        from .rfc_web_approval import validate

        if not identity_access.v4_enabled(request):
            raise HTTPException(404)

        actor = await run_in_threadpool(
            identity_access.authorize,
            request, directory, "rfcs:audit", write=True,
        )

        if actor.get("role") != "MASTER":
            raise HTTPException(403)

        if request.query_params or not re.fullmatch(
            r"[0-9a-f]{32}", rid
        ):
            raise HTTPException(400)

        data = await body(request)

        if set(data) != {"digest", "password", "code"}:
            raise HTTPException(400)

        payload = dict(
            data,
            id=rid,
            token=identity_access.session_cookie(request),
            csrf=request.headers.get("X-CSRF-Token"),
        )

        try:
            validate(payload)
        except (ValueError, TypeError, UnicodeError):
            raise HTTPException(400) from None

        try:
            state = await run_in_threadpool(
                approval_transport, payload
            )
        except (OSError, ValueError, TypeError):
            # Una respuesta perdida no permite repetir automáticamente.
            raise HTTPException(503, "RESULT_UNCONFIRMED") from None
        finally:
            payload.clear()
            data.clear()

        if state == "DENIED":
            raise HTTPException(403)

        if state not in (
            "VERIFIED", "FAILED_NO_STIMULUS", "REVIEW_REQUIRED"
        ):
            raise HTTPException(503, "RESULT_UNCONFIRMED")

        current = await run_in_threadpool(
            identity_access.authorize,
            request, directory, "rfcs:audit",
        )

        if current != actor:
            raise HTTPException(403)

        return {
            "id": rid,
            "state": state,
            "restoration_verified": state == "VERIFIED",
            "network_mutations_authorized": False,
        }

