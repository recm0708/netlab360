"""Consultas de salud desde un corte protegido; ninguna acción privilegiada por HTTP."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import stat
from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool
from . import health_summary as H, identity_access, readers, recovery_gate

DIRECTORY = Path('/run/netlab360-s08-health')
MAX = 262144


def read_snapshot():
    """Abrimos por descriptor y comprobamos propiedad, permisos, tipo y tamaño."""
    # Abrimos el directorio sin seguir enlaces y comprobamos su propietario y modo antes de leer el corte de salud.
    try:
        directory = os.open(DIRECTORY, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            d = os.fstat(directory)
            if (d.st_uid, d.st_gid, stat.S_IMODE(d.st_mode)) != (0, os.getegid(), 0o750):
                return None
            fd = os.open('health.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, 'rb') as stream:
                f = os.fstat(stream.fileno())
                if (not stat.S_ISREG(f.st_mode) or f.st_nlink != 1 or not 0 < f.st_size <= MAX
                        or (f.st_uid, f.st_gid, stat.S_IMODE(f.st_mode)) != (0, os.getegid(), 0o640)):
                    return None
                return readers.decode(stream.read(MAX+1), MAX)
        finally:
            os.close(directory)
    except (OSError, ValueError, TypeError, RecursionError):
        return None


def collect():
    # Publicamos la etapa administrativa sin atribuirle un corte de red ni reutilizar telemetría previa.
    gate = recovery_gate.state()
    if gate != 'READY':
        return {'schema': H.SCHEMA, 'state': gate if gate in ('RECOVERY','MAINTENANCE') else 'UNKNOWN',
                'observed_at_utc': datetime.now(timezone.utc).isoformat(), 'valid_for_ms': 5000}, None
    snapshot = read_snapshot()
    boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    status = H.public(snapshot, datetime.now(timezone.utc), boot)
    if status['observed_at_utc'] is None:
        return status, None
    # Derivamos cobertura solo de un corte vigente y sin alterar su contenido.
    detail = dict(snapshot)
    detail['scopes'] = H.scope_summary(snapshot.get('checks'), status['state'])
    detail['service_evidence'] = H.service_evidence(snapshot)
    return status, detail


def register_health(app, directory):
    """La ruta pública nunca devuelve el detalle autenticado ni ejecuta adquisición."""
    @app.get('/api/v1/network-status', include_in_schema=False)
    async def public_health(request: Request):
        if request.query_params:
            raise HTTPException(400)
        status, _ = await run_in_threadpool(collect)
        return status

    @app.get('/api/v1/operational-health', summary='Consultar salud operacional')
    async def detail(request: Request):
        actor = await run_in_threadpool(identity_access.authorize, request, directory, 'network:read')
        if request.query_params:
            raise HTTPException(400)
        status, snapshot = await run_in_threadpool(collect)
        if await run_in_threadpool(identity_access.authorize, request, directory, 'network:read') != actor:
            raise HTTPException(403)
        return {'status': status, 'snapshot': snapshot, 'network_mutations_authorized': False}
