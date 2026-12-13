"""Lectura y marcas personales autenticadas; sin acciones correctivas."""
import asyncio
import sqlite3
import time

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool
from . import identity_access, notification_center as C, notification_preferences as P


def register_notification_center(app, directory):
    gate = asyncio.Lock()
    last = float('-inf')

    async def authorize(request, write=False):
        actor = await run_in_threadpool(identity_access.authorize, request, directory, 'alerts:read',
                                       legacy_roles=('VIEWER','OPERATOR'), write=write)
        try:
            identity = await run_in_threadpool(P.owner, directory, actor)
        except (ValueError, OSError, sqlite3.Error):
            raise HTTPException(403) from None
        return actor, identity

    async def acquire(request, before, write=False):
        result = await run_in_threadpool(C.collect)
        if await authorize(request, write) != before:
            raise HTTPException(403)
        actor, identity = before
        try:
            return await run_in_threadpool(P.personalize, directory, identity, actor['role'], result)
        except (ValueError, OSError, KeyError, TypeError, sqlite3.Error):
            raise HTTPException(503) from None

    @app.get('/api/v1/notification-center')
    async def center(request: Request):
        nonlocal last
        before = await authorize(request)
        if request.query_params:
            raise HTTPException(400)
        if gate.locked() or time.monotonic() - last < 2:
            raise HTTPException(429, headers={'Retry-After':'2'})
        async with gate:
            last = time.monotonic()
            return await acquire(request, before)

    @app.post('/api/v1/notification-center/{key}/{action}')
    async def mark(request: Request, key: str, action: str):
        nonlocal last
        before = await authorize(request, True)
        actor, identity = before
        if request.query_params or not P.KEY.fullmatch(key) or action not in ('read','acknowledge'):
            raise HTTPException(400)
        if action=='acknowledge' and actor['role'] not in P.ACK_ROLES:
            raise HTTPException(403)
        if gate.locked() or time.monotonic()-last<2:
            raise HTTPException(429, headers={'Retry-After':'2'})
        async with gate:
            last = time.monotonic()
            result = await acquire(request, before, True)
            rows = [row for kind in ('current','history') if result[kind]['transport']=='OK'
                    for row in result[kind]['records'] if row['key']==key]
            if len(rows)!=1:
                raise HTTPException(404)
            if action=='acknowledge' and not rows[0]['can_acknowledge']:
                raise HTTPException(409)
            if await authorize(request, True)!=before:
                raise HTTPException(403)
            try:
                await run_in_threadpool(P.mark, directory, identity, key, action)
                return await run_in_threadpool(P.personalize, directory, identity, actor['role'], result)
            except (ValueError, OSError, sqlite3.Error):
                raise HTTPException(503) from None
