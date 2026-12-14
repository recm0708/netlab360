"""Alertas, marcas y fuentes con autorización independiente; sin acciones correctivas."""
import asyncio
import sqlite3
import time

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool
from . import identity_access, notification_center as C, notification_preferences as P
from . import notification_context as X, sessions
from . import notification_attention as T


# Registramos rutas de lectura y marcas con compuertas independientes para las consultas de contexto.
def register_notification_center(app, directory, rfc_transport=None):
    gate = asyncio.Lock()
    context_gate = asyncio.Lock()
    last = float('-inf')
    context_last = float('-inf')

    async def authorize(request, write=False, permission='alerts:read'):
        # La auditoría de seguridad no admite el modo de identidades anterior al contrato v4.
        if permission=='security:audit' and not identity_access.v4_enabled(request):
            raise HTTPException(403)
        actor = await run_in_threadpool(identity_access.authorize, request, directory, permission,
                                       legacy_roles=('VIEWER','OPERATOR'), write=write)
        try:
            identity = await run_in_threadpool(P.owner, directory, actor)
        except (ValueError, OSError, sqlite3.Error):
            raise HTTPException(403) from None
        return actor, identity

    # Obtenemos las fuentes autorizadas y volvemos a comprobar identidad y permisos antes y después de personalizarlas.
    async def acquire(request, before, write=False, security_only=False):
        actor, identity = before
        permission='security:audit' if security_only else 'alerts:read'
        result = {'schema':C.SCHEMA,'network_mutations_authorized':False} if security_only else await run_in_threadpool(C.collect)
        # La fuente de seguridad se añade solo cuando la identidad posee su ámbito independiente.
        security=identity_access.v4_enabled(request) and actor['role'] in X.SECURITY_ROLES
        if security:
            if await authorize(request,write,'security:audit')!=before:
                raise HTTPException(403)
            result['security']=await run_in_threadpool(X.collect_security,directory,identity_access.session_cookie(request))
            if await authorize(request,write,'security:audit')!=before:
                raise HTTPException(403)
        if await authorize(request,write,permission)!=before:
            raise HTTPException(403)
        try:
            # Las marcas personales y la coordinación se proyectan sin cambiar los hechos adquiridos.
            result=await run_in_threadpool(P.personalize,directory,identity,actor['role'],result)
            result=await run_in_threadpool(T.decorate,directory,identity,actor['role'],result)
        except (ValueError,OSError,KeyError,TypeError,sqlite3.Error):
            raise HTTPException(503) from None
        if await authorize(request,write,permission)!=before:
            raise HTTPException(403)
        return result

    async def read(request,security_only=False):
        nonlocal last
        permission='security:audit' if security_only else 'alerts:read'
        before=await authorize(request,permission=permission)
        if request.query_params:
            raise HTTPException(400)
        if gate.locked() or time.monotonic()-last<2:
            raise HTTPException(429,headers={'Retry-After':'2'})
        async with gate:
            last=time.monotonic()
            return await acquire(request,before,security_only=security_only)

    @app.get('/api/v1/notification-center')
    async def center(request: Request):
        return await read(request)

    @app.get('/api/v1/notification-security')
    async def security_center(request: Request):
        return await read(request,True)

    # Verificamos que el evento siga visible y que la acción sea compatible con el rol antes de escribir sus marcas o atención.
    async def mark(request,key,action,security_only=False):
        nonlocal last
        permission='security:audit' if security_only else 'alerts:read'
        before=await authorize(request,True,permission)
        actor,identity=before
        if request.query_params or not P.KEY.fullmatch(key) or action not in ({'read','acknowledge'} | T.ACTIONS):
            raise HTTPException(400)
        if action!='read' and (security_only or actor['role'] not in P.ACK_ROLES):
            raise HTTPException(403)
        if gate.locked() or time.monotonic()-last<2:
            raise HTTPException(429,headers={'Retry-After':'2'})
        async with gate:
            last=time.monotonic()
            result=await acquire(request,before,True,security_only)
            # La escritura se vincula a un único registro de una fuente válida en el corte recién adquirido.
            rows=[row for kind in ('current','history','security') if kind in result and result[kind]['transport']=='OK'
                  for row in result[kind]['records'] if row['key']==key]
            if len(rows)!=1:
                raise HTTPException(404)
            # Las acciones distintas de lectura exigen una alerta activa y permiso operacional aplicable.
            if action!='read' and not rows[0]['can_acknowledge']:
                raise HTTPException(409)
            if await authorize(request,True,permission)!=before:
                raise HTTPException(403)
            try:
                # Separamos las transacciones de atención compartida de las marcas personales.
                if action in T.ACTIONS:
                    await run_in_threadpool(T.change,directory,identity,actor['role'],key,action)
                else:
                    await run_in_threadpool(P.mark,directory,identity,key,action)
                # Las marcas personales y la coordinación se proyectan sin cambiar los hechos adquiridos.
                result=await run_in_threadpool(P.personalize,directory,identity,actor['role'],result)
                result=await run_in_threadpool(T.decorate,directory,identity,actor['role'],result)
            except T.Conflict:
                raise HTTPException(409) from None
            except (ValueError,OSError,sqlite3.Error):
                raise HTTPException(503) from None
            if await authorize(request,True,permission)!=before:
                raise HTTPException(403)
            return result

    @app.post('/api/v1/notification-center/{key}/{action}')
    async def center_mark(request:Request,key:str,action:str):
        return await mark(request,key,action)

    @app.post('/api/v1/notification-security/{key}/read')
    async def security_mark(request:Request,key:str):
        return await mark(request,key,'read',True)

    # Separamos el sondeo contextual de la campana y consultamos únicamente fuentes permitidas para la sesión vigente.
    @app.get('/api/v1/notification-center/context')
    async def context(request:Request):
        nonlocal context_last
        before=await authorize(request)
        if request.query_params:
            raise HTTPException(400)
        if context_gate.locked() or time.monotonic()-context_last<2:
            raise HTTPException(429,headers={'Retry-After':'2'})
        actor,_=before
        async def source(permission,fn,*args):
            # Los permisos se verifican antes y después de cada fuente, no solo por rol visual.
            if await authorize(request,permission=permission)!=before:
                raise HTTPException(403)
            result=await run_in_threadpool(fn,*args)
            if await authorize(request,permission=permission)!=before:
                raise HTTPException(403)
            return result
        async with context_gate:
            context_last=time.monotonic()
            sources={'services':await source('network:read',X.collect_services)}
            v4=identity_access.v4_enabled(request)
            if not v4 or actor['role'] in ('MASTER','OPERATOR','SUPPORT','AUDITOR'):
                sources['advisory']=await source('rca:read',X.collect_advisory)
            # La consulta RFC utiliza el alcance autorizado y el digest de la sesión, sin exponer el token.
            rfc=X.rfc_permission(actor['role']) if v4 else None
            if rfc:
                permission,scope=rfc
                token=sessions.digest(identity_access.session_cookie(request))
                if token is None:
                    raise HTTPException(401)
                sources['rfc']=await source(permission,X.collect_rfc,rfc_transport,actor['username'],token.hex(),scope)
            if await authorize(request)!=before:
                raise HTTPException(403)
            return {'schema':X.SCHEMA,'sources':sources,'network_mutations_authorized':False}
