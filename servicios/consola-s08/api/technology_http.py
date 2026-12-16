"""Entregamos el inventario tecnológico protegido a sesiones autorizadas, sin ejecutar comandos por HTTP."""
from datetime import datetime, timezone
import os
from pathlib import Path
import stat
import sys
from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool
from . import identity_access, readers
from .ui_http import PRODUCT_VERSION

DIRECTORY=Path('/run/netlab360-s08-health')
SCHEMA='NETLAB360_TECHNOLOGY_V1'
MAX=262144


def snapshot():
    """Aceptamos exclusivamente un archivo vigente del boot actual, propiedad de la administración."""
    # Leemos el corte tecnológico mediante una ruta protegida y descartamos
    # versiones caducadas, ambiguas o ajenas al boot actual.
    try:
        d=os.open(DIRECTORY,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            info=os.fstat(d)
            if (info.st_uid,info.st_gid,stat.S_IMODE(info.st_mode))!=(0,os.getegid(),0o750):return None
            fd=os.open('technology.json',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=d)
            with os.fdopen(fd,'rb') as f:
                info=os.fstat(f.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or not 0<info.st_size<=MAX or (info.st_uid,info.st_gid,stat.S_IMODE(info.st_mode))!=(0,os.getegid(),0o640):return None
                value=readers.decode(f.read(MAX+1),MAX)
        finally:os.close(d)
        boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        age=(datetime.now(timezone.utc)-datetime.fromisoformat(value['observed_at_utc'])).total_seconds()
        if value['schema']!=SCHEMA or value['boot_id']!=boot or value['network_mutations_authorized'] is not False or not 0<=age<=180:return None
        records=value['records']
        if not isinstance(records,list) or len(records)>200 or len({r['id'] for r in records})!=len(records):return None
        # Acreditamos la versión de bibliotecas que el proceso web cargó realmente.
        modules={'fastapi':'fastapi','uvicorn':'uvicorn','plotly':'plotly','starlette':'starlette','pydantic':'pydantic','cryptography':'cryptography','pillow':'PIL','qrcode':'qrcode','pydantic-core':'pydantic_core'}
        for row in records:
            module=sys.modules.get(modules.get(row.get('id'),'__not_loaded__'))
            version=getattr(module,'__version__',None)
            if isinstance(version,str) and version==row.get('version'):
                row['active_version']=version
        # Identificamos el producto cargado en este proceso, separado del catálogo tecnológico local.
        if any(row['id'] == 'netlab360' for row in records) or len(records) >= 200:
            return None
        records.append({'id':'netlab360','label':'NETLAB360','version':PRODUCT_VERSION,
                        'active_version':PRODUCT_VERSION,'compatible_version':None,
                        'official_version':None,'official_published_at_utc':None,
                        'official_checked_at_utc':None,'installed_at_utc':None,
                        'date_source':None,'source':'Versión declarada del producto',
                        'unit':None,'process_state':None})
        return value
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError):return None


def register_technology(app,directory):
    """Revalidamos la identidad después de leer el archivo; no publicamos inventarios de paquetes privados."""
    @app.get('/api/v1/technology',summary='Consultar inventario tecnológico')
    async def detail(request: Request):
        actor=await run_in_threadpool(identity_access.authorize,request,directory,'network:read')
        if request.query_params:raise HTTPException(400)
        value=await run_in_threadpool(snapshot)
        if await run_in_threadpool(identity_access.authorize,request,directory,'network:read')!=actor:raise HTTPException(403)
        return {'schema':SCHEMA,'snapshot':value,'network_mutations_authorized':False}
