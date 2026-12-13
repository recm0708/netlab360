"""Lectura autenticada y acotada del centro de notificaciones."""
import asyncio
import time

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool

from . import identity_access, notification_center


def register_notification_center(app, directory):
    gate = asyncio.Lock()
    last = float('-inf')

    async def authorize(request):
        # Reutilizamos el permiso de alertas; ADMIN no recibe acceso operacional.
        return await run_in_threadpool(identity_access.authorize, request, directory, 'alerts:read',
                                       legacy_roles=('VIEWER', 'OPERATOR'))

    @app.get('/api/v1/notification-center')
    async def center(request: Request):
        nonlocal last
        actor = await authorize(request)
        if request.query_params:
            raise HTTPException(400)
        if gate.locked() or time.monotonic() - last < 2:
            raise HTTPException(429, headers={'Retry-After': '2'})
        async with gate:
            last = time.monotonic()
            result = await run_in_threadpool(notification_center.collect)
            if await authorize(request) != actor:
                raise HTTPException(403)
        return result
