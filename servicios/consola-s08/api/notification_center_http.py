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

    def present(result):
        # Contamos sobre el catálogo adquirido completo; la página muestra primero avisos pendientes.
        if 'security' in result:
            section=result['security'];rows=section['records']
            ordered=sorted(rows,key=lambda row: row['read'])
            result['security']={**section,'records':ordered[:X.SECURITY_LIMIT],
                                'display_truncated':len(rows)>X.SECURITY_LIMIT}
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
            return present(await acquire(request,before,security_only=security_only))

    @app.get('/api/v1/notification-center', summary='Consultar notificaciones')
    async def center(request: Request):
        return await read(request)

    @app.get('/api/v1/notification-security', summary='Consultar notificaciones de seguridad')
    async def security_center(request: Request):
        return await read(request,True)

    # Verificamos que el evento siga visible y que la acción sea compatible con el rol antes de escribir sus marcas o atención.
    async def mark(request,key,action,security_only=False):
        permission='security:audit' if security_only else 'alerts:read'
        before=await authorize(request,True,permission)
        actor,identity=before
        if request.query_params or not P.KEY.fullmatch(key) or action not in ({'read','acknowledge'} | T.ACTIONS):
            raise HTTPException(400)
        if action!='read' and (security_only or actor['role'] not in P.ACK_ROLES):
            raise HTTPException(403)
        # Solo GET tiene intervalo mínimo. Las escrituras se serializan y revalidan al adquirir la fuente.
        async with gate:
            result=await acquire(request,before,True,security_only)
            # La escritura se vincula a un único registro de una fuente válida en el corte recién adquirido.
            rows=[(kind,row) for kind in ('current','history','security') if kind in result and result[kind]['transport']=='OK'
                  for row in result[kind]['records'] if row['key']==key]
            if len(rows)!=1:
                raise HTTPException(404)
            # Las acciones distintas de lectura exigen una alerta activa y permiso operacional aplicable.
            kind,row=rows[0]
            if action!='read' and not row['can_acknowledge']:
                raise HTTPException(409)
            if await authorize(request,True,permission)!=before:
                raise HTTPException(403)
            if kind=='security' and await authorize(request,True,'security:audit')!=before:
                raise HTTPException(403)
            try:
                # La atención y la primera lectura tienen contratos independientes.
                if action in T.ACTIONS:
                    await run_in_threadpool(T.change,directory,identity,actor['role'],key,action)
                else:
                    await run_in_threadpool(P.mark,directory,identity,key,action,actor=actor,kind=kind,row=row)
                # Las marcas personales y la coordinación se proyectan sin cambiar los hechos adquiridos.
                result=await run_in_threadpool(P.personalize,directory,identity,actor['role'],result)
                result=await run_in_threadpool(T.decorate,directory,identity,actor['role'],result)
            except T.Conflict:
                raise HTTPException(409) from None
            except (ValueError,OSError,sqlite3.Error):
                raise HTTPException(503) from None
            if await authorize(request,True,permission)!=before:
                raise HTTPException(403)
            if 'security' in result and await authorize(request,True,'security:audit')!=before:
                raise HTTPException(403)
            return present(result)

    @app.post('/api/v1/notification-center/{key}/{action}', summary='Actualizar estado de una notificación')
    async def center_mark(request:Request,key:str,action:str):
        return await mark(request,key,action)

    @app.post('/api/v1/notification-security/{key}/read', summary='Marcar aviso de seguridad como leído')
    async def security_mark(request:Request,key:str):
        return await mark(request,key,'read',True)

    # El servidor determina el catálogo completo autorizado, antes de aplicar el límite de presentación.
    async def read_all(request,security_only=False):
        permission='security:audit' if security_only else 'alerts:read'
        before=await authorize(request,True,permission)
        actor,identity=before
        if request.query_params or request.headers.get('x-netlab360-read-all')!='confirmed':
            raise HTTPException(400)
        # Las escrituras esperan la adquisición en curso; el intervalo de GET no rechaza una lectura válida.
        async with gate:
            result=await acquire(request,before,True,security_only)
            complete=result['unread_complete'] is True
            rows=[(kind,row) for kind in ('current','history','security')
                  if kind in result and result[kind]['transport']=='OK'
                  for row in result[kind]['records'] if row['read'] is False]
            if await authorize(request,True,permission)!=before:
                raise HTTPException(403)
            if 'security' in result and await authorize(request,True,'security:audit')!=before:
                raise HTTPException(403)
            try:
                counts=await run_in_threadpool(P.mark_many,directory,identity,actor,rows)
                result=await run_in_threadpool(P.personalize,directory,identity,actor['role'],result)
                result=await run_in_threadpool(T.decorate,directory,identity,actor['role'],result)
            except (ValueError,OSError,KeyError,TypeError,sqlite3.Error):
                raise HTTPException(503) from None
            if await authorize(request,True,permission)!=before:
                raise HTTPException(403)
            if 'security' in result and await authorize(request,True,'security:audit')!=before:
                raise HTTPException(403)
            result['bulk_read']={**counts,'coverage_complete':complete,
                                 'scope':'security-authorized' if security_only else 'all-authorized'}
            return present(result)

    @app.post('/api/v1/notification-center/read-all', summary='Leer todos los avisos autorizados')
    async def center_read_all(request:Request):
        return await read_all(request)

    @app.post('/api/v1/notification-security/read-all', summary='Leer todos los avisos de seguridad autorizados')
    async def security_read_all(request:Request):
        return await read_all(request,True)

    # El historial no consulta la red ni renueva la sesión; el alcance se deriva en servidor.
    @app.get('/api/v1/notification-read-log', summary='Consultar registro de lecturas de notificaciones')
    async def read_log(request:Request):
        if not identity_access.v4_enabled(request):
            raise HTTPException(403)
        before=await authorize(request,permission='profile:read:self')
        actor,identity=before
        params=request.query_params
        if set(params)-{'before'} or len(params.getlist('before'))>1:
            raise HTTPException(400)
        cursor=params.get('before')
        if cursor is not None and (not cursor.isascii() or not cursor.isdigit() or len(cursor)>19 or not 1<=int(cursor)<2**63):
            raise HTTPException(400)
        async def revalidate():
            if await authorize(request,permission='profile:read:self')!=before:
                raise HTTPException(403)
            if actor['role'] in ('MASTER','ADMIN','AUDITOR') and await authorize(request,permission='security:audit')!=before:
                raise HTTPException(403)
            if actor['role']!='ADMIN' and await authorize(request)!=before:
                raise HTTPException(403)
        await revalidate()
        try:
            result=await run_in_threadpool(P.journal,directory,identity,actor['role'],int(cursor) if cursor else None)
        except (ValueError,OSError,sqlite3.Error):
            raise HTTPException(503) from None
        await revalidate()
        return result

    # Separamos el sondeo contextual de la campana y consultamos únicamente fuentes permitidas para la sesión vigente.
    @app.get('/api/v1/notification-center/context', summary='Consultar contexto operacional')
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
        # Serializamos la adquisición contextual y revalidamos permisos de cada fuente y de la sesión antes de responder.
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
