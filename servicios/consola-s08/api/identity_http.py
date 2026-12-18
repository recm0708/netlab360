"""Fronteras HTTP candidatas de identidad v4; registro explícito y sin transporte de red."""
from __future__ import annotations

import asyncio
from collections import deque
from contextlib import closing
import json
import time

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, ValidationError

from . import identity_accounts as accounts, identity_audit as audit, identity_archive as archive
from . import identity_mfa as mfa, identity_profiles as profiles, identity_rotation as rotation
from . import identity_sessions as sessions, identity_storage as persistence
from . import security, identity_admin as admin, identity_qr as qr, identity_passwords as passwords
from . import identity_idle as idle, identity_names as names
from . import identity_coordination as coordination
from .auth_http import require_origin

COOKIE = 'netlab360_identity'
CHALLENGE_COOKIE = 'netlab360_login_challenge'
CHALLENGE_PATH = '/api/v1/identity/login'
MAX_BODY = 4096


class Input(BaseModel):
    """Rechazar campos adicionales y coerciones, sin reflejar credenciales inválidas."""
    model_config = ConfigDict(extra='forbid', strict=True)


class Credentials(Input):
    username: str
    password: str


class Login(Credentials):
    code: str | None = None
    recovery: bool = False


class VerifyLogin(Input):
    code: str
    recovery: bool = False


class EnrollConfirm(Credentials):
    code: str


class Reauth(Input):
    password: str
    code: str | None = None


class Change(Reauth):
    new_password: str


class Rename(Reauth):
    """El nombre nuevo no identifica otra cuenta ni modifica su rol."""
    new_username: str


class RotationConfirm(Input):
    password: str
    new_code: str


class Provision(Reauth):
    username: str
    role: str
    mode: str
    initial_password: str | None = None
    force_change: bool = False
    acknowledge_exception: bool = False


class Reset(Reauth):
    mode: str
    initial_password: str | None = None
    force_change: bool = True
    acknowledge_exception: bool = False


class Enabled(Reauth):
    enabled: bool


class Assign(Reauth):
    role: str


class IdlePolicy(Reauth):
    """Plazo entero en segundos; el dominio verifica límites y granularidad."""
    idle_seconds: int


class Profile(Input):
    display_name: str
    email: str
    theme: str


async def body(request, limit, media):
    """Acotar también cuerpos fragmentados antes de construir el modelo o decodificar imágenes."""
    if request.headers.get('content-type', '').split(';', 1)[0].strip().lower() not in media:
        raise HTTPException(415)
    result = bytearray()
    async for chunk in request.stream():
        if len(result) + len(chunk) > limit:
            raise HTTPException(413)
        result.extend(chunk)
    return bytes(result)


async def payload(request, model):
    """Procesar JSON estricto sin enviar detalles de validación al navegador."""
    content = await body(request, MAX_BODY, {'application/json'})
    try:
        # Rechazamos claves duplicadas para que la intención del cliente no sea ambigua.
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError('DUPLICATE_JSON_KEY')
                result[key] = value
            return result
        return model.model_validate(json.loads(content, object_pairs_hook=unique))
    except (ValueError, ValidationError, UnicodeError, RecursionError):
        raise HTTPException(400) from None


def register_identity(app, directory, key, *, rename_enabled=False, rename_operation=None):
    """Registrar solo contratos de identidad sobre una base v4 íntegra y una clave explícita."""
    if type(rename_enabled) is not bool:
        raise ValueError("INVALID_RENAME_GATE")
    # La aplicación operacional utiliza el inode protegido; solo la factoría ASGI aislada inyecta el núcleo de prueba.
    if rename_operation is not None and not callable(rename_operation):
        raise ValueError('INVALID_RENAME_OPERATION')
    perform_rename = coordination.rename_self if rename_operation is None else rename_operation
    persistence.inspect(directory)
    mfa._cipher(key)
    attempts = deque()
    gate = asyncio.Lock()
    challenges = sessions.LoginChallenges()

    async def invoke(function, *args, expensive=False, **kwargs):
        """Serializar scrypt y limitar admisiones por proceso; no acumular una cola de derivaciones."""
        try:
            if expensive:
                now = time.monotonic()
                while attempts and now - attempts[0] >= 60:
                    attempts.popleft()
                if len(attempts) >= 8 or gate.locked():
                    raise HTTPException(429, headers={'Retry-After': '60'})
                attempts.append(now)
                async with gate:
                    return await run_in_threadpool(function, *args, **kwargs)
            return await run_in_threadpool(function, *args, **kwargs)
        except ValueError:
            raise HTTPException(400) from None

    def cookie(request):
        return request.cookies.get(COOKIE)

    def csrf(request):
        return request.headers.get('x-csrf-token')

    async def identity(request):
        """Recuperar exclusivamente la sesión v4; los tokens legados no se aceptan."""
        result = await invoke(sessions.resume, directory, cookie(request))
        if result is None:
            raise HTTPException(401)
        return result

    async def authorize(request, permission, *, write=False):
        """Validar origen, sesión, permiso y CSRF antes de procesar escrituras."""
        if write:
            require_origin(request)
        await identity(request)
        result = await invoke(sessions.resolve, directory, cookie(request), permission,
                              csrf=csrf(request), require_csrf=write)
        if result is None:
            raise HTTPException(403)
        return result

    def result_or_deny(result):
        if result is None or result is False:
            raise HTTPException(403)
        return result

    def clear(response):
        response.delete_cookie(COOKIE, path='/', httponly=True, samesite='strict')

    def clear_challenge(response):
        """Eliminar la cookie de acceso preliminar, distinta de una sesión autenticada."""
        response.delete_cookie(CHALLENGE_COOKIE, path=CHALLENGE_PATH, httponly=True, samesite='strict')

    def challenge_denied():
        response = JSONResponse({'error': 'UNAUTHENTICATED'}, status_code=401)
        clear_challenge(response)
        return response

    def grant_cookie(response, result):
        """Emitir la cookie de sesión únicamente para un resultado autorizado por el dominio."""
        token = result.pop('token')
        response.set_cookie(COOKIE, token, max_age=result['absolute_expires_at']-result['server_now'],
                            httponly=True, samesite='strict', secure=False, path='/')
        clear_challenge(response)
        return {'mfa_required': False, **result}

    @app.post('/api/v1/identity/login/start')
    async def login_start(request: Request, response: Response):
        require_origin(request)
        data = await payload(request, Credentials)
        result = await invoke(challenges.begin, directory, data.username, data.password,
                              request.cookies.get(CHALLENGE_COOKIE), expensive=True)
        if result is None:
            return challenge_denied()
        if 'challenge_token' not in result:
            return grant_cookie(response, result)
        token = result.pop('challenge_token')
        # Cookie opaca, HttpOnly, acotada a las rutas preliminares. No es una sesión.
        response.set_cookie(CHALLENGE_COOKIE, token, max_age=challenges.TTL, httponly=True,
                            samesite='strict', secure=False, path=CHALLENGE_PATH)
        return {'mfa_required': True, **result}

    @app.post('/api/v1/identity/login/verify')
    async def login_verify(request: Request, response: Response):
        require_origin(request)
        data = await payload(request, VerifyLogin)
        result = await invoke(challenges.finish, directory, request.cookies.get(CHALLENGE_COOKIE),
                              data.code, key, recovery=data.recovery, expensive=True)
        if result is None:
            return challenge_denied()
        return grant_cookie(response, result)

    @app.post('/api/v1/identity/login/cancel')
    async def login_cancel(request: Request, response: Response):
        require_origin(request)
        await invoke(challenges.cancel, request.cookies.get(CHALLENGE_COOKIE))
        clear_challenge(response)
        return {'cancelled': True}

    @app.post('/api/v1/identity/login')
    async def login(request: Request, response: Response):
        require_origin(request)
        data = await payload(request, Login)
        await invoke(challenges.cancel, request.cookies.get(CHALLENGE_COOKIE))
        result = await invoke(sessions.login, directory, data.username, data.password,
                              data.code, key, recovery=data.recovery, expensive=True)
        if result is None:
            raise HTTPException(401)
        token = result.pop('token')
        # Solo el túnel HTTP local transporta la cookie; no exponemos el token en JSON.
        response.set_cookie(COOKIE, token, max_age=result['absolute_expires_at']-result['server_now'],
                            httponly=True, samesite='strict', secure=False, path='/')
        return result

    @app.get('/api/v1/identity/me')
    async def me(request: Request):
        result = await identity(request)
        return {k: result[k] for k in ('username', 'role', 'scope', 'mfa_verified', 'network_mutations_authorized')}

    @app.post('/api/v1/identity/resume')
    async def resume(request: Request):
        require_origin(request)
        if request.headers.get('x-netlab360-resume') != '1':
            raise HTTPException(403)
        return await identity(request)

    @app.post('/api/v1/identity/activity')
    @app.post('/api/v1/identity/continue')
    async def activity(request: Request):
        require_origin(request)
        await identity(request)
        return result_or_deny(await invoke(sessions.touch, directory, cookie(request), csrf(request),
                                    confirmed=request.url.path.endswith('/continue')))

    @app.post('/api/v1/identity/logout')
    async def logout(request: Request, response: Response):
        require_origin(request)
        await identity(request)
        result_or_deny(await invoke(sessions.logout, directory, cookie(request), csrf(request)))
        discard = getattr(app.state, 'rag_discard', None)
        if discard is not None:
            discard(cookie(request))
        clear(response)
        return {'logged_out': True}

    @app.post('/api/v1/identity/password')
    async def password(request: Request, response: Response):
        await authorize(request, 'password:change:self', write=True)
        data = await payload(request, Change)
        result_or_deny(await invoke(accounts.change_session_password, directory, cookie(request), csrf(request),
                                    data.password, data.code, key, data.new_password, expensive=True))
        discard = getattr(app.state, 'rag_discard', None)
        if discard is not None:
            discard(cookie(request))
        clear(response)
        return {'changed': True, 'reauthentication_required': True}

    # La ruta no se activa por migrar SQLite: exigimos habilitación explícita tras conciliar ejecutores.
    def username_change_available():
        """Comprobar la versión en lectura; el indicador de interfaz no concede autorización."""
        if not rename_enabled or (rename_operation is None and not coordination.ready()):
            return False
        with closing(sessions._read(directory)) as db:
            return persistence.current_version(db) == names.VERSION

    @app.get('/api/v1/identity/username-change', summary='Consultar disponibilidad de cambio de usuario')
    async def username_change_status(request: Request):
        await authorize(request, 'profile:write:self')
        return {'available': await invoke(username_change_available)}

    @app.post('/api/v1/identity/username-change', summary='Cambiar el nombre de la cuenta propia')
    async def username_change(request: Request, response: Response):
        """Revalidar origen, CSRF, sesión completa y factores; no aceptar otra cuenta objetivo."""
        await authorize(request, 'profile:write:self', write=True)
        if not await invoke(username_change_available):
            raise HTTPException(403)
        data = await payload(request, Rename)
        # La función de dominio vuelve a comprobar autorización en la escritura y revoca sesiones al confirmar.
        result_or_deny(await invoke(perform_rename, directory, cookie(request), csrf(request),
                                    data.password, data.code, key, data.new_username, expensive=True))
        discard = getattr(app.state, 'rag_discard', None)
        if discard is not None:
            discard(cookie(request))
        challenges.cancel(request.cookies.get(CHALLENGE_COOKIE))
        clear_challenge(response)
        clear(response)
        return {'changed': True, 'reauthentication_required': True}

    @app.get('/api/v1/identity/profile')
    async def profile(request: Request):
        await authorize(request, 'profile:read:self')
        return result_or_deny(await invoke(profiles.read_self, directory, cookie(request)))

    @app.put('/api/v1/identity/profile')
    async def update_profile(request: Request):
        await authorize(request, 'profile:write:self', write=True)
        data = await payload(request, Profile)
        return result_or_deny(await invoke(profiles.update_self, directory, cookie(request), csrf(request),
                                    display_name=data.display_name, email=data.email, theme=data.theme))

    @app.get('/api/v1/identity/photo')
    async def photo(request: Request):
        await authorize(request, 'profile:read:self')
        content = await invoke(profiles.read_photo, directory, cookie(request))
        if content is None:
            raise HTTPException(404)
        return Response(content, media_type='image/png')

    @app.put('/api/v1/identity/photo')
    async def put_photo(request: Request):
        await authorize(request, 'profile:write:self', write=True)
        data = await body(request, profiles.MAX_UPLOAD, {'image/jpeg', 'image/png'})
        result_or_deny(await invoke(profiles.set_photo, directory, cookie(request), csrf(request), data))
        return {'updated': True}

    @app.delete('/api/v1/identity/photo')
    async def delete_photo(request: Request):
        await authorize(request, 'profile:write:self', write=True)
        result_or_deny(await invoke(profiles.set_photo, directory, cookie(request), csrf(request), None))
        return {'removed': True}

    @app.get('/api/v1/identity/sessions')
    async def own_sessions(request: Request):
        await authorize(request, 'sessions:manage:self')
        return result_or_deny(await invoke(sessions.list_self, directory, cookie(request)))

    @app.get('/api/v1/identity/audit')
    async def own_audit(request: Request, global_view: bool = False, before: int | None = None, limit: int = 50):
        await authorize(request, 'security:audit' if global_view else 'profile:read:self')
        return result_or_deny(await invoke(audit.read, directory, cookie(request), global_view=global_view,
                                    before=before, limit=limit))

    @app.post('/api/v1/identity/mfa/rotation/start')
    async def start_rotation(request: Request):
        await authorize(request, 'mfa:manage:self', write=True)
        data = await payload(request, Reauth)
        pending = result_or_deny(await invoke(rotation.start, directory, cookie(request), csrf(request),
                                data.password, data.code, key, expensive=True))
        return {'uri': pending.uri, 'qr_png_base64': qr.png_base64(pending.uri), 'expires_at': pending.expires_at}

    @app.post('/api/v1/identity/mfa/rotation/confirm')
    async def confirm_rotation(request: Request, response: Response):
        await authorize(request, 'mfa:manage:self', write=True)
        data = await payload(request, RotationConfirm)
        codes = result_or_deny(await invoke(rotation.confirm, directory, cookie(request), csrf(request),
                                data.password, data.new_code, key, expensive=True))
        clear(response)
        return {'recovery_codes': codes, 'reauthentication_required': True}

    @app.post('/api/v1/identity/mfa/rotation/cancel')
    async def cancel_rotation(request: Request):
        await authorize(request, 'mfa:manage:self', write=True)
        result_or_deny(await invoke(rotation.cancel, directory, cookie(request), csrf(request)))
        return {'cancelled': True}

    @app.post('/api/v1/identity/mfa/enrollment/start')
    async def enrollment_start(request: Request):
        require_origin(request)
        data = await payload(request, Credentials)
        seed = await invoke(accounts.start_enrollment, directory, data.username, data.password, key, expensive=True)
        if seed is None:
            raise HTTPException(401)
        uri = rotation.provisioning_uri(data.username, seed)
        return {'uri': uri, 'qr_png_base64': qr.png_base64(uri), 'expires_in': mfa.ENROLL_TTL}

    @app.post('/api/v1/identity/mfa/enrollment/confirm')
    async def enrollment_confirm(request: Request):
        require_origin(request)
        data = await payload(request, EnrollConfirm)
        # MASTER solo puede confirmar una semilla preparada explícitamente por bootstrap local.
        def confirm():
            security.validate_username(data.username)
            with closing(sessions._read(directory)) as db:
                role = db.execute('SELECT application_role FROM identity_roles WHERE username=?', (data.username,)).fetchone()
            method = mfa.confirm_master if role == ('MASTER',) else accounts.confirm_enrollment
            return method(directory, data.username, data.password, data.code, key)
        codes = await invoke(confirm, expensive=True)
        if codes is None:
            raise HTTPException(401)
        return {'recovery_codes': codes, 'reauthentication_required': True}


    def provision_result(result):
        """Entregar el secreto generado solamente en la respuesta inmediata de alta o reset."""
        result_or_deny(result)
        return {'username': result.username, 'role': result.role, 'must_change': result.must_change,
                'generated_password': result.generated_password}

    async def delegated(request, permission, model):
        """Limitar las operaciones costosas y enlazar la sesión a la transacción del dominio."""
        actor = await authorize(request, permission, write=True)
        data = await payload(request, model)
        return actor, data

    @app.get('/api/v1/identity/accounts')
    async def account_list(request: Request, after: str = '', limit: int = 50, state: str = 'all'):
        await authorize(request, 'accounts:read')
        return result_or_deny(await invoke(admin.list_accounts, directory, cookie(request), after=after, limit=limit, state=state))

    @app.post('/api/v1/identity/accounts', status_code=201)
    async def account_create(request: Request):
        actor, data = await delegated(request, 'accounts:create', Provision)
        if data.mode == 'manual' and not await invoke(passwords.meets_policy, data.username, data.initial_password) and not data.acknowledge_exception:
            raise HTTPException(400)
        result = await invoke(accounts.provision_account, directory, actor['username'], data.password, data.code,
                              key, data.username, data.role, mode=data.mode, initial_password=data.initial_password,
                              force_change=data.force_change, _binding=(cookie(request), csrf(request)), expensive=True)
        return provision_result(result)

    @app.post('/api/v1/identity/accounts/{target}/password')
    async def account_reset(request: Request, target: str):
        actor, data = await delegated(request, 'accounts:recover', Reset)
        result = await invoke(accounts.reset_with_mode, directory, actor['username'], data.password, data.code,
                              key, target, mode=data.mode, initial_password=data.initial_password,
                              force_change=data.force_change, acknowledge_exception=data.acknowledge_exception,
                              _binding=(cookie(request), csrf(request)), expensive=True)
        return provision_result(result)

    @app.post('/api/v1/identity/accounts/{target}/enabled')
    async def account_enabled(request: Request, target: str):
        actor, data = await delegated(request, 'accounts:enable', Enabled)
        result_or_deny(await invoke(accounts.set_account_enabled, directory, actor['username'], data.password,
                       data.code, key, target, data.enabled, _binding=(cookie(request), csrf(request)), expensive=True))
        return {'updated': True}

    @app.post('/api/v1/identity/accounts/{target}/archive')
    async def account_archive(request: Request, target: str):
        actor, data = await delegated(request, 'accounts:enable', Reauth)
        result_or_deny(await invoke(archive.archive_account, directory, actor['username'], data.password,
                       data.code, key, target, _binding=(cookie(request), csrf(request)), expensive=True))
        return {'archived': True}

    @app.post('/api/v1/identity/accounts/{target}/role')
    async def account_role(request: Request, target: str):
        actor, data = await delegated(request, 'accounts:assign', Assign)
        result_or_deny(await invoke(accounts.assign_role, directory, actor['username'], data.password,
                       data.code, key, target, data.role, _binding=(cookie(request), csrf(request)), expensive=True))
        return {'updated': True}

    @app.post('/api/v1/identity/accounts/{target}/idle-policy', summary='Modificar política de inactividad')
    async def account_idle_policy(request: Request, target: str):
        """Reautenticar dentro de la transacción y recalcular la vigencia sin reactivar sesiones."""
        actor, data = await delegated(request, 'accounts:assign', IdlePolicy)
        if not idle.valid(data.idle_seconds):
            raise HTTPException(400)
        result_or_deny(await invoke(idle.set_policy, directory, actor['username'], data.password,
                       data.code, key, target, data.idle_seconds,
                       _binding=(cookie(request), csrf(request)), expensive=True))
        return {'updated': True, 'idle_seconds': data.idle_seconds}

    @app.post('/api/v1/identity/accounts/{target}/sessions/revoke')
    async def account_revoke(request: Request, target: str):
        actor, data = await delegated(request, 'sessions:revoke:others', Reauth)
        result_or_deny(await invoke(accounts.revoke_sessions, directory, actor['username'], data.password,
                       data.code, key, target, _binding=(cookie(request), csrf(request)), expensive=True))
        return {'revoked': True}


def create_identity_app(directory, key, *, port=9140, rename_enabled=False):
    """Aplicación ASGI aislada para pruebas; no registra módulos operacionales ni inicia listeners."""
    if port not in (9140, 9145):
        raise ValueError('INVALID_CONSOLE_PORT')
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.allowed_origins = frozenset(f'http://{host}:{port}' for host in ('127.0.0.1', 'localhost'))

    @app.middleware('http')
    async def headers(request, call_next):
        # Los URI de aprovisionamiento, fotografías y códigos de recuperación nunca se cachean.
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Content-Security-Policy'] = "default-src 'none'; frame-ancestors 'none'"
        return response

    @app.exception_handler(HTTPException)
    async def error(request, exc):
        return JSONResponse({'error': {400:'BAD_REQUEST',401:'UNAUTHENTICATED',403:'FORBIDDEN',404:'NOT_FOUND',413:'BODY_TOO_LARGE',415:'UNSUPPORTED_MEDIA_TYPE',429:'RATE_LIMITED'}.get(exc.status_code,'HTTP_ERROR')}, status_code=exc.status_code, headers=exc.headers)

    from fastapi.exceptions import RequestValidationError
    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse({'error': 'BAD_REQUEST'}, status_code=400)

    from starlette.middleware.trustedhost import TrustedHostMiddleware
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost'], www_redirect=False)
    register_identity(app, directory, key, rename_enabled=rename_enabled, rename_operation=names.rename_self)
    return app
