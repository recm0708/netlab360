"""Leemos el bloqueo administrativo del arranque, sin otorgar autoridad desde HTTP."""
import json
import os
from pathlib import Path
import stat

DIRECTORY = Path('/run/netlab360-s08-health')
SCHEMA = 'NETLAB360_RECOVERY_PORTAL_V1'
STATES = frozenset({'RECOVERY','READY','FAILED','MAINTENANCE'})
# Durante el arranque se permite autenticación y continuidad de sesión, pero no operaciones.
READ_PATHS = frozenset({'/','/login','/home','/identity-access','/administration','/healthz',
    '/api/v1/capabilities','/api/v1/network-status','/api/v1/operational-health','/api/v1/technology',
    '/api/v1/identity/me','/api/v1/identity/profile','/api/v1/identity/photo',
    '/api/v1/identity/sessions','/api/v1/identity/audit','/api/v1/identity/username-change'})
SESSION_PATHS = frozenset('/api/v1/identity/'+p for p in ('login','login/start','login/verify','login/cancel',
    'resume','activity','continue','logout'))


def enabled():
    """La instalación protegida activa explícitamente la guarda; las aplicaciones de prueba conservan su contrato."""
    return os.environ.get('NETLAB360_S08_RECOVERY_GATE')=='1'


def state():
    """Fallamos cerrado si falta el marcador, corresponde a otro boot o no tiene custodia válida."""
    if not enabled():return 'READY'
    # Comprobamos custodia, formato y pertenencia al arranque actual;
    # mantenemos el bloqueo cuando el marcador no es confiable.
    try:
        d=os.open(DIRECTORY,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            info=os.fstat(d)
            if (info.st_uid,info.st_gid,stat.S_IMODE(info.st_mode))!=(0,os.getegid(),0o750):return 'UNKNOWN'
            fd=os.open('recovery.json',os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=d)
            with os.fdopen(fd,'rb') as f:
                info=os.fstat(f.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or not 0<info.st_size<=4096 or (info.st_uid,info.st_gid,stat.S_IMODE(info.st_mode))!=(0,os.getegid(),0o640):return 'UNKNOWN'
                value=json.loads(f.read(4097))
        finally:os.close(d)
        boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        if value.get('schema')==SCHEMA and value.get('boot_id')==boot and value.get('state') in STATES:
            return value['state']
    except (OSError,ValueError,TypeError,AttributeError):pass
    return 'UNKNOWN'


def allowed(method,path,current):
    """No inferimos inocuidad a partir del verbo GET: solo habilitamos rutas explícitas."""
    if current=='READY':return True
    if method in ('GET','HEAD'):
        return path in READ_PATHS or (path.startswith('/ui/static/') and '..' not in path)
    return method=='POST' and path in SESSION_PATHS
