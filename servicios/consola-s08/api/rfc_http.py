"""Exponemos únicamente catálogo y vista previa de RFC autenticadas."""
import json
import re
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


def register_rfc(app: FastAPI, directory, transport=None):
    """Registrar solicitudes solo con transporte explícito; nunca ejecutar por HTTP."""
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
                "scenarios": catalog(), "supervised_requests_enabled": transport is not None, "approval_granted": False,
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
            result = preview(json.loads(bytes(raw), object_pairs_hook=unique_object))
        except (ValueError, TypeError, RecursionError, UnicodeError):
            raise HTTPException(400) from None
        if await identity(request, operator=True, csrf=True) != actor:
            raise HTTPException(403)
        return result

    if transport is None:
        return

    async def own(request, *, write=False):
        actor=await identity(request,operator=True,csrf=write)
        if request.query_params:
            raise HTTPException(400)
        key=sessions.digest(request.cookies.get(COOKIE))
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
        try: preview({'action':data['action']})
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
