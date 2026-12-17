"""Autorización local explícita: vincular una propuesta web a un ejecutor root protegido."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import time
import stat
import subprocess

from .rfc_supervised_store import SupervisedStore, require, valid, HEX_ID, HEX_DIGEST
from . import identity_coordination

STATE=Path('/var/lib/netlab360-s08-rfc')
ADMIN=Path('/usr/local/libexec/netlab360/s08-rfc-admin.py')
ADMIN_SHA='4477e3d0189dd51d245e6cb2fb1767df04d53076392cd09a11d164cf62e662db'
ENV={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','HOME':'/root','LC_ALL':'C.UTF-8'}
# La comprobación de sesión se ejecuta sin privilegios, sobre la base de la aplicación.
CHECK="""import json,sqlite3,sys,time,os,stat,re
from pathlib import Path
p=Path('/var/lib/netlab360-s08-console/estado/consola.sqlite3')
s=p.lstat()
if not (stat.S_ISREG(s.st_mode) and s.st_uid==os.geteuid() and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1 and p.resolve(strict=True)==p):
    raise SystemExit('DENIED')
actor, session = json.load(sys.stdin)
if type(actor) is not str or not re.fullmatch(r'[a-z][a-z0-9_-]{2,31}',actor) or type(session) is not str or not re.fullmatch(r'[0-9a-f]{64}',session):
    raise SystemExit('DENIED')
with sqlite3.connect(p.as_uri()+'?mode=ro',uri=True,timeout=3) as db:
    db.execute('PRAGMA query_only=ON')
    db.execute('BEGIN')
    if db.execute('PRAGMA application_id').fetchone()[0]!=0x4E4C5338:
        raise SystemExit('DENIED')
    version=db.execute('PRAGMA user_version').fetchone()[0]
    now=int(time.time())
    args=(bytes.fromhex(session),actor,now,now)
    if version in (2,3):
        # Conservamos la comprobación histórica para bases anteriores.
        row=db.execute("SELECT 1 FROM sessions s JOIN users u ON s.username=u.username WHERE s.token_digest=? AND u.username=? AND u.enabled=1 AND u.role='OPERATOR' AND s.created_at<=? AND s.expires_at>? AND s.expires_at<=s.created_at+28800",args).fetchone()
    elif version in (4,5,6,7):
        # El digest vincula la solicitud a una sesión concreta. No se concede permiso por el rol legado.
        # Una sesión de recuperación, temporal, revocada o sin contexto v4 jamás autoriza la intervención.
        row=db.execute("SELECT 1 FROM sessions s JOIN users u ON s.username=u.username JOIN identity_roles r ON r.username=u.username JOIN identity_session_context x ON x.token_digest=s.token_digest LEFT JOIN identity_mfa m ON m.username=u.username WHERE s.token_digest=? AND u.username=? AND u.enabled=1 AND s.created_at<=? AND s.expires_at>? AND s.expires_at<=s.created_at+28800 AND NOT EXISTS (SELECT 1 FROM identity_password_changes c WHERE c.username=u.username) AND ((r.application_role='MASTER' AND m.confirmed=1 AND x.factor='totp') OR (r.application_role='OPERATOR' AND ((COALESCE(m.confirmed,0)=0 AND x.factor='password') OR (m.confirmed=1 AND x.factor='totp'))))",args).fetchone()
    else:
        row=None
    print('VALID' if row else 'DENIED')
"""


# El verificador de lectura usa una política separada; no amplía la autorización de ejecución.
CHECK_TRACE='import json,sqlite3,sys,time,os,stat,re\nfrom pathlib import Path\np=Path(\'/var/lib/netlab360-s08-console/estado/consola.sqlite3\')\ns=p.lstat()\nif not (stat.S_ISREG(s.st_mode) and s.st_uid==os.geteuid() and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1 and p.resolve(strict=True)==p):\n    raise SystemExit(\'DENIED\')\nactor, session, scope = json.load(sys.stdin)\nif scope not in (\'full\',\'summary\',\'approval\'):\n    raise SystemExit(\'DENIED\')\nif type(actor) is not str or not re.fullmatch(r\'[a-z][a-z0-9_-]{2,31}\',actor) or type(session) is not str or not re.fullmatch(r\'[0-9a-f]{64}\',session):\n    raise SystemExit(\'DENIED\')\nwith sqlite3.connect(p.as_uri()+\'?mode=ro\',uri=True,timeout=3) as db:\n    db.execute(\'PRAGMA query_only=ON\')\n    db.execute(\'BEGIN\')\n    if db.execute(\'PRAGMA application_id\').fetchone()[0]!=0x4E4C5338:\n        raise SystemExit(\'DENIED\')\n    version=db.execute(\'PRAGMA user_version\').fetchone()[0]\n    now=int(time.time())\n    args=(bytes.fromhex(session),actor,now,now)\n    if version in (4,5,6,7):\n        # El digest vincula la solicitud a una sesión concreta. No se concede permiso por el rol legado.\n        # Una sesión de recuperación, temporal, revocada o sin contexto v4 jamás autoriza la intervención.\n        row=db.execute("SELECT 1 FROM sessions s JOIN users u ON s.username=u.username JOIN identity_roles r ON r.username=u.username JOIN identity_session_context x ON x.token_digest=s.token_digest LEFT JOIN identity_mfa m ON m.username=u.username WHERE s.token_digest=? AND u.username=? AND u.enabled=1 AND s.created_at<=? AND s.expires_at>? AND s.expires_at<=s.created_at+28800 AND NOT EXISTS (SELECT 1 FROM identity_password_changes c WHERE c.username=u.username) AND ((? IN (\'full\',\'approval\') AND r.application_role=\'MASTER\' AND m.confirmed=1 AND x.factor=\'totp\') OR (r.application_role=? AND ((COALESCE(m.confirmed,0)=0 AND x.factor=\'password\') OR (m.confirmed=1 AND x.factor=\'totp\'))))",args+(scope, \'AUDITOR\' if scope==\'full\' else (\'SUPPORT\' if scope==\'summary\' else \'NO_ROLE\'))).fetchone()\n    else:\n        row=None\n    print(\'VALID\' if row else \'DENIED\')\n'

def audit_session_valid(actor, session, scope):
    """Delegar solo la verificación de lectura al socket sin capacidades adicionales."""
    from .rfc_trace_verifier import request
    return request(actor, session, scope)


def session_valid(actor, session):
    u=pwd.getpwnam('netlab360-s08-api')
    require(u.pw_uid>0 and u.pw_gid>0,'INVALID_WORKER')
    p=subprocess.run(['/usr/bin/setpriv','--reuid',str(u.pw_uid),'--regid',str(u.pw_gid),'--clear-groups','--no-new-privs','--bounding-set=-all','--inh-caps=-all','--ambient-caps=-all','/usr/bin/python3','-I','-B','-c',CHECK],input=json.dumps([actor,session]),cwd='/',env=ENV,capture_output=True,text=True,timeout=10)
    return p.returncode==0 and p.stdout.strip()=='VALID'


def trusted_admin():
    require(ADMIN.resolve(strict=True)==ADMIN,'ADMIN_PATH')
    for p in ADMIN.parents:
        s=p.lstat(); require(stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022,'ADMIN_ANCESTOR')
    s=ADMIN.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_uid==s.st_gid==0 and s.st_nlink==1 and stat.S_IMODE(s.st_mode)==0o750 and hashlib.sha256(ADMIN.read_bytes()).hexdigest()==ADMIN_SHA,'ADMIN_INTEGRITY')


class AdminRejected(ValueError):
    """Conservar solo el código acotado del controlador; no reflejar comandos libres."""
    def __init__(self, code):
        self.code=code
        super().__init__(code)


TRANSIENT = re.compile(r'CONTROLLER_FAILED:s07-preflight\.py:3:(PREFLIGHT_ERROR|RESOURCE_BUSY|READ_FAILED|PREFLIGHT_TIMEOUT|HOST_LOAD_LIMIT)')


def admin(*args, coordination_fd=None):
    trusted_admin()
    # Si el supervisor termina prematuramente, el controlador conserva la misma descripción de archivo.
    inherited={} if coordination_fd is None else {'pass_fds':(coordination_fd,)}
    p=subprocess.run(['/usr/bin/python3','-I','-B',str(ADMIN),*args],cwd='/',env=ENV,capture_output=True,text=True,timeout=300,**inherited)
    require(len(p.stdout)<=1048576,'ADMIN_UNCONFIRMED')
    if p.returncode:
        m=re.fullmatch(r'ADMIN_RFC_DENIED_OR_REVIEW=([A-Za-z0-9_.:]{1,200})\s*',p.stdout)
        raise AdminRejected(m[1] if p.returncode==3 and m else 'ADMIN_UNCONFIRMED')
    return json.loads(p.stdout)


def execute(store,rid,digest,verify=session_valid,controller=admin,*,allowed_actions=None):
    """No reintentar una ejecución reclamada; cualquier incertidumbre queda bloqueada."""
    row=(store.claim(rid,digest,verify) if allowed_actions is None
         else store.claim(rid,digest,verify,allowed_actions=allowed_actions))
    aid=None
    # Los reintentos de preparación se limitan a rechazos transitorios anteriores al estímulo y requieren una sesión todavía vigente.
    try:
        for attempt in range(3):
            try:
                prepared=controller('prepare',row['action']); break
            except AdminRejected as exc:
                # Este código se origina en snapshot, antes de escribir PENDING.
                if not TRANSIENT.fullmatch(exc.code): raise
                if attempt==2 or not store.fresh(row) or not verify(row['actor'],row['session']):
                    return store.finish(rid,'FAILED_NO_STIMULUS','PREPARE_READ_REJECTED')
                time.sleep(2)
        aid=prepared['binding']['id']; adigest=prepared['digest']
        require(valid(aid,HEX_ID) and valid(adigest,HEX_DIGEST) and prepared['state']=='PENDING' and prepared['binding']['action']==row['action'],'ADMIN_PREPARE_INVALID')
        store.link(rid,aid,adigest)
        # Antes de cada ejecución se revalida la sesión; solo se reintenta si la solicitud administrativa sigue pendiente y sin consumo acreditado.
        for attempt in range(3):
            if not store.fresh(row) or not verify(row['actor'],row['session']):
                cancelled=controller('cancel',aid)
                require(cancelled['state']=='CANCELLED','ADMIN_CANCEL_UNCONFIRMED')
                return store.finish(rid,'FAILED_NO_STIMULUS','SESSION_OR_TTL_CHANGED')
            try:
                result=controller('execute',aid,'--digest',adigest); break
            except AdminRejected as exc:
                if not TRANSIENT.fullmatch(exc.code): raise
                current=controller('status',aid)
                require(current['binding']['id']==aid and current['digest']==adigest and current['state']=='PENDING' and [e['state'] for e in current['events']]==['PENDING'],'ADMIN_CONSUMPTION_UNCERTAIN')
                if attempt==2 or not store.fresh(row) or not verify(row['actor'],row['session']):
                    cancelled=controller('cancel',aid)
                    require(cancelled['state']=='CANCELLED','ADMIN_CANCEL_UNCONFIRMED')
                    return store.finish(rid,'FAILED_NO_STIMULUS','EXECUTE_READ_REJECTED')
                time.sleep(2)
        require(result['binding']['id']==aid and result['binding']['action']==row['action'] and result['digest']==adigest and result['state']=='VERIFIED' and result['outcome']['restored'] is True and result['outcome']['stimulus_observed'] is True,'ADMIN_OUTCOME_UNCONFIRMED')
        return store.finish(rid,'VERIFIED','ADMIN_BASELINE_RESTORED')
    except BaseException:
        # No borrar ni atribuir éxito a una preparación/ejecución de resultado incierto.
        store.finish(rid,'REVIEW_REQUIRED','ADMIN_UNCONFIRMED')
        raise


# Despachamos listado, ejecución y conciliación RFC supervisada con ID y digest vinculados a la solicitud, desde el CLI administrativo.
def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='op',required=True)
    sub.add_parser('list')
    for op in ('execute','reconcile'):
        q=sub.add_parser(op); q.add_argument('id'); q.add_argument('digest')
    args=p.parse_args()
    require(os.getuid()==os.geteuid()==0,'ROOT_REQUIRED')
    os.umask(0o077)
    store=SupervisedStore(STATE,pwd.getpwnam('netlab360-s08-api').pw_uid)
    trusted_admin()
    if args.op=='list': result=store.local_list()
    elif args.op=='reconcile': result=store.reconcile_linked(args.id,args.digest,lambda rid:admin('status',rid))
    else:
        # Retenemos exclusión con el renombrado desde el consumo hasta la verificación terminal.
        with identity_coordination.exclusive() as coordination_fd:
            result=execute(store,args.id,args.digest,controller=lambda *values:admin(*values,coordination_fd=coordination_fd))
    print(json.dumps(result,ensure_ascii=False,indent=2))

