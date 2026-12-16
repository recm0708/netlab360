"""Publicamos la disponibilidad temprana sin habilitar operaciones antes de recuperar la red."""
from datetime import datetime, timezone
import grp
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
from urllib.request import build_opener, ProxyHandler

RUNTIME=Path('/run/netlab360-s08-health')
CONSOLE='netlab360-s08-console.service'
SCHEMA='NETLAB360_RECOVERY_PORTAL_V1'


def publish(state):
    """Escribimos un marcador del boot actual, raíz y grupo de lectura de la API."""
    if os.geteuid()!=0 or state not in ('RECOVERY','READY','FAILED','MAINTENANCE'):
        raise RuntimeError('RECOVERY_PORTAL_STATE_INVALID')
    gid=grp.getgrnam('netlab360-s08-api').gr_gid
    if not RUNTIME.exists() and not RUNTIME.is_symlink():
        subprocess.run(['/usr/bin/install','-d','-o','root','-g','netlab360-s08-api','-m','0750',str(RUNTIME)],check=True,timeout=15)
    info=RUNTIME.lstat()
    if not stat.S_ISDIR(info.st_mode) or (info.st_uid,info.st_gid,stat.S_IMODE(info.st_mode))!=(0,gid,0o750):
        raise RuntimeError('RECOVERY_PORTAL_DIRECTORY_INVALID')
    data={'schema':SCHEMA,'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
          'state':state,'observed_at_utc':datetime.now(timezone.utc).isoformat()}
    fd,name=tempfile.mkstemp(prefix='.recovery-portal-',dir=RUNTIME)
    try:
        with os.fdopen(fd,'w') as f:
            os.fchown(f.fileno(),0,gid);os.fchmod(f.fileno(),0o640)
            json.dump(data,f);f.flush();os.fsync(f.fileno())
        os.replace(name,RUNTIME/'recovery.json')
    finally:Path(name).unlink(missing_ok=True)
    print('RECOVERY_PORTAL='+state,flush=True)


def start_early():
    """Arrancamos la API después de acreditar el guard de arranque frío; la red mantiene su orden original."""
    publish('RECOVERY')
    try:
        subprocess.run(['/usr/bin/systemctl','start',CONSOLE],check=True,timeout=35)
        from recuperacion_runtime import wait_for,get_json
        def ready():
            return get_json(9140,'/healthz').get('healthy') is True and get_json(9140,'/api/v1/network-status').get('state')=='RECOVERY'
        wait_for(ready,timeout=25)
        with build_opener(ProxyHandler({})).open('http://127.0.0.1:9140/login',timeout=5) as r:
            if r.status!=200:raise RuntimeError('RECOVERY_LOGIN_HTTP')
        print('RECOVERY_EARLY_CONSOLE=OK',flush=True)
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError):
        # No convertimos un problema de presentación en un bloqueo de reconstrucción de la red.
        print('RECOVERY_EARLY_CONSOLE=UNAVAILABLE_CONTINUE_NETWORK',flush=True)
