"""Solicitudes operacionales: persistencia separada del ensayo NOOP y autoridad local."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time

from .rfc_contract import supervised_preview as preview
from . import rfc_trace
from .rfc_store import secure, canonical, HEX_ID, HEX_DIGEST, TTL_NS, CAPACITY

SCHEMA = 'NETLAB360_S08_RFC_SUPERVISED_V1'
APP_ID = 0x4e4c5253
USER = re.compile(r'[a-z][a-z0-9_-]{2,31}\Z')
ACTIVE = ('CLAIMED', 'LINKED', 'REVIEW_REQUIRED')


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def valid(value, pattern):
    return type(value) is str and pattern.fullmatch(value) is not None


def reply(ok=True, **fields):
    return dict(schema=SCHEMA, ok=ok, **fields, approval_granted=False,
                execution_enabled=False, network_mutations_authorized=False)


def binding(row):
    return {k: row[k] for k in ('id', 'actor', 'session', 'action', 'boot', 'created', 'expires')}


def bound_digest(row):
    return hashlib.sha256(canonical(dict(binding(row), selection=preview({'action': row['action']})['selection'])).encode()).hexdigest()


# Leemos exclusivamente el diario administrativo vinculado, bajo custodia root.
ADMIN_JOURNAL = Path("/var/lib/netlab360/s08-rfc-admin")
JOURNAL_LIMIT = 1048576


def read_admin_journal(rid):
    """Abrir un diario protegido de solo lectura sin aceptar rutas del cliente."""
    require(valid(rid, HEX_ID), "INVALID_ADMIN_LINK")
    directory = ADMIN_JOURNAL
    require(directory.resolve(strict=True) == directory, "UNSAFE_JOURNAL")
    for parent in (directory, *directory.parents):
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0
                and not info.st_mode & 0o022, "UNSAFE_JOURNAL")
    require(stat.S_IMODE(directory.stat().st_mode) == 0o700, "UNSAFE_JOURNAL")
    fd = os.open(directory / (rid + ".json"), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == 0
                and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600
                and info.st_size <= JOURNAL_LIMIT, "UNSAFE_JOURNAL")
        raw = stream.read(JOURNAL_LIMIT + 1)
    require(len(raw) <= JOURNAL_LIMIT, "UNSAFE_JOURNAL")
    return json.loads(raw)


def execution_timing(row, journal, boot, now):
    """Medir consumo administrativo hasta verificación; nunca inferir tiempo de caída."""
    unknown = {"execution_ms": None, "execution_live": False}
    try:
        if row["state"] not in ("LINKED", "VERIFIED"):
            return unknown
        binding = journal["binding"]
        if (journal["schema"] != "NETLAB360_ADMIN_RFC_V1"
                or binding["id"] != row["admin_id"] or binding["action"] != row["action"]
                or journal["digest"] != row["admin_digest"]
                or hashlib.sha256(canonical(binding).encode()).hexdigest() != row["admin_digest"]):
            return unknown
        events = journal["events"]
        states = [event["state"] for event in events]
        live = journal["state"] == "EXECUTING" and states == ["PENDING", "EXECUTING"]
        final = journal["state"] == "VERIFIED" and states == ["PENDING", "EXECUTING", "VERIFIED"]
        if not (live or final) or (live and (row["state"] != "LINKED" or binding["boot"] != boot)):
            return unknown
        if final and (journal["outcome"]["restored"] is not True
                      or journal["outcome"]["stimulus_observed"] is not True):
            return unknown
        ticks = [event["tick"] for event in events]
        if (any(event["boot"] != binding["boot"] for event in events)
                or any(type(tick) is not int or tick < 0 for tick in ticks)
                or ticks != sorted(ticks)):
            return unknown
        start = ticks[1]
        end = now if live else ticks[2]
        elapsed = (end - start) // 1_000_000
        if not 0 <= elapsed <= 2**53 - 1:
            return unknown
        return {"execution_ms": elapsed, "execution_live": live}
    except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
        return unknown


class SupervisedStore:
    """El broker solo propone/consulta/cancela; la CLI root reclama y ejecuta aparte."""
    # La persistencia supervisada verifica la identidad del solicitante y serializa la inicialización entre la CLI y el broker.
    def __init__(self, directory, uid, *, clock=time.monotonic_ns, boot=None, audit_verify=None, journal_reader=read_admin_journal, wall_clock=lambda: datetime.now(timezone.utc)):
        require(type(uid) is int and uid > 0, 'INVALID_REQUESTER_UID')
        self.directory = Path(directory)
        self.uid, self.clock = uid, clock
        self.audit_verify = audit_verify
        self.journal_reader = journal_reader
        self.wall_clock = wall_clock
        self.boot = boot if boot is not None else Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        self.path = self.directory/'rfcs-supervised.sqlite3'
        secure(self.directory, 0o700, stat.S_ISDIR)
        # La inicialización también se serializa entre el broker y la CLI local.
        import fcntl
        fd = os.open(self.directory/'supervised-init.lock', os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW, 0o600)
        try:
            info = os.fstat(fd)
            require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and info.st_nlink == 1 and stat.S_IMODE(info.st_mode)==0o600, 'UNSAFE_INIT_LOCK')
            fcntl.flock(fd, fcntl.LOCK_EX)
            new = not self.path.exists()
            if new:
                f = os.open(self.path, os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_WRONLY, 0o600)
                os.close(f)
            with closing(self.connect()) as db:
                db.execute('BEGIN IMMEDIATE')
                if new:
                    db.execute(f'PRAGMA application_id={APP_ID}')
                    db.execute('PRAGMA user_version=1')
                    db.execute('CREATE TABLE requests(id TEXT PRIMARY KEY, actor TEXT NOT NULL, session TEXT NOT NULL, action TEXT NOT NULL, boot TEXT NOT NULL, created INTEGER NOT NULL, expires INTEGER NOT NULL, digest TEXT NOT NULL, state TEXT NOT NULL, admin_id TEXT, admin_digest TEXT, reason TEXT NOT NULL)')
                    db.execute('CREATE TABLE audit(seq INTEGER PRIMARY KEY, rid TEXT NOT NULL, event TEXT NOT NULL, uid INTEGER NOT NULL, boot TEXT NOT NULL, tick INTEGER NOT NULL)')
                require(db.execute('PRAGMA application_id').fetchone()[0]==APP_ID and db.execute('PRAGMA user_version').fetchone()[0]==1, 'FOREIGN_SUPERVISED_DB')
                # Una tabla aditiva conserva la compatibilidad de recuperación con la versión anterior.
                # Retroasignamos secuencias, nunca fechas: el diario previo solo acredita ticks monotónicos.
                db.execute('CREATE TABLE IF NOT EXISTS request_presentation(seq INTEGER PRIMARY KEY AUTOINCREMENT, rid TEXT NOT NULL UNIQUE REFERENCES requests(id), started_utc TEXT, finished_utc TEXT)')
                db.execute('INSERT INTO request_presentation(rid) SELECT id FROM requests WHERE NOT EXISTS (SELECT 1 FROM request_presentation WHERE rid=requests.id) ORDER BY rowid')
                db.commit()
        finally:
            os.close(fd)

    def connect(self):
        secure(self.directory, 0o700, stat.S_ISDIR)
        secure(self.path, 0o600, stat.S_ISREG)
        db=sqlite3.connect(self.path, timeout=5, isolation_level=None)
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA synchronous=FULL')
        return db

    @contextmanager
    def transaction(self):
        with closing(self.connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()

    def get(self, db, rid):
        return db.execute('SELECT * FROM requests WHERE id=?',(rid,)).fetchone()

    def transition(self, db, rid, state, uid, reason):
        db.execute('UPDATE requests SET state=?,reason=? WHERE id=?',(state,reason,rid))
        db.execute('INSERT INTO audit(rid,event,uid,boot,tick) VALUES(?,?,?,?,?)',(rid,state,uid,self.boot,self.clock()))
        # La fecha civil es informativa: no interviene en la vigencia, el digest ni el tiempo de ejecución.
        db.execute('INSERT INTO request_presentation(rid) SELECT ? WHERE NOT EXISTS (SELECT 1 FROM request_presentation WHERE rid=?)',(rid,rid))
        if state == 'CLAIMED' or state in ('VERIFIED','FAILED_NO_STIMULUS','FAILED_BASELINE_VERIFIED'):
            # Una hora no disponible no impide registrar el resultado protegido.
            try:
                stamp = self.wall_clock()
                stamp = stamp.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00','Z') if isinstance(stamp,datetime) and stamp.utcoffset() is not None else None
            except (ValueError, OSError, OverflowError):
                stamp = None
            if state == 'CLAIMED':
                db.execute('UPDATE request_presentation SET started_utc=? WHERE rid=? AND started_utc IS NULL',(stamp,rid))
            else:
                db.execute('UPDATE request_presentation SET finished_utc=CASE WHEN started_utc IS NULL OR started_utc<=? THEN ? ELSE NULL END WHERE rid=? AND finished_utc IS NULL',(stamp,stamp,rid))
        return self.get(db,rid)

    def presentation(self, db, row, *, finished=False):
        """Proyectamos la referencia persistente y solo la fecha pertinente al alcance solicitado."""
        entry=db.execute('SELECT seq,started_utc,finished_utc FROM request_presentation WHERE rid=?',(row['id'],)).fetchone()
        key='finished_utc' if finished else 'started_utc'
        return {'display_seq':entry['seq'] if entry else None, key:entry[key] if entry else None}

    def fresh(self, row):
        return row['boot']==self.boot and row['created']<=self.clock()<row['expires']

    def expire(self, db):
        for row in db.execute("SELECT * FROM requests WHERE state='PENDING'").fetchall():
            if not self.fresh(row):
                self.transition(db,row['id'],'EXPIRED',0,'TTL_OR_BOOT')

    def timing(self, row):
        """No divulgar el diario ni deducir duración si falta evidencia protegida."""
        if row['state'] not in ('LINKED', 'VERIFIED') or not valid(row['admin_id'], HEX_ID):
            return {'execution_ms': None, 'execution_live': False}
        try:
            journal = self.journal_reader(row['admin_id'])
            return execution_timing(row, journal, self.boot, self.clock())
        except (OSError, ValueError, TypeError, RecursionError):
            return {'execution_ms': None, 'execution_live': False}

    def view(self, db, row):
        # Nunca divulgar el comprobante de sesión, la línea base ni comandos del sistema.
        return {k:row[k] for k in ('id','actor','action','digest','state','admin_id','reason')} | {
            'remaining_seconds': max(0, (row['expires']-self.clock())//1_000_000_000) if row['state']=='PENDING' and row['boot']==self.boot else 0} | self.timing(row) | self.presentation(db,row)

    def dispatch(self, uid, msg):
        """Solo el UID de FastAPI puede solicitar; no hay operación de aprobación por socket."""
        try:
            require(uid==self.uid and type(msg) is dict,'ROLE_DENIED')
            op=msg.get('op')
            common={'op','actor','session'}
            # La lectura transversal tiene contrato y verificación propios; no llama a expire ni a transition.
            if op=='supervised_audit':
                require(set(msg)==common|{'scope','offset'},'INVALID_REQUEST')
                require(valid(msg['actor'],USER) and valid(msg['session'],HEX_DIGEST),'INVALID_OWNER')
                scope,offset=msg['scope'],msg['offset']
                require(scope in rfc_trace.SCOPES and rfc_trace.valid_page(offset),'INVALID_REQUEST')
                require(self.audit_verify is not None and self.audit_verify(msg['actor'],msg['session'],scope) is True,'ROLE_DENIED')
                data=rfc_trace.read(self,scope,offset)
                require(self.audit_verify(msg['actor'],msg['session'],scope) is True,'ROLE_DENIED')
                return reply(**data)
            keys={'supervised_request':common|{'id','action'},'supervised_list':common,
                  'supervised_get':common|{'id'},'supervised_cancel':common|{'id'}}
            require(type(op) is str and op in keys and set(msg)==keys[op],'INVALID_REQUEST')
            require(valid(msg['actor'],USER) and valid(msg['session'],HEX_DIGEST),'INVALID_OWNER')
            if 'id' in msg: require(valid(msg['id'],HEX_ID),'INVALID_ID')
            if op=='supervised_request': preview({'action':msg['action']})
            # Cada operación expira solicitudes antiguas y restringe la lectura y los cambios al actor y sesión propietarios.
            with self.transaction() as db:
                self.expire(db)
                owner=(msg['actor'],msg['session'])
                if op=='supervised_list':
                    rows=db.execute('SELECT * FROM requests WHERE actor=? AND session=? ORDER BY rowid DESC LIMIT 20',owner).fetchall()
                    return reply(requests=[self.view(db,r) for r in rows])
                rid=msg['id']; row=self.get(db,rid)
                if row is not None:
                    require((row['actor'],row['session'])==owner,'NOT_FOUND')
                # Conservamos la identidad de cada propuesta, limitamos
                # solicitudes pendientes por sesión y permitimos cancelar
                # únicamente las propuestas que siguen pendientes.
                if op=='supervised_request':
                    if row is not None:
                        require(row['action']==msg['action'],'ID_CONFLICT')
                    else:
                        require(db.execute('SELECT COUNT(*) FROM requests').fetchone()[0]<CAPACITY,'CAPACITY')
                        # Una propuesta activa por sesión; no acumular solicitudes pendientes.
                        require(not db.execute("SELECT 1 FROM requests WHERE actor=? AND session=? AND state='PENDING'",owner).fetchone(),'REQUEST_BUSY')
                        tick=self.clock(); b=dict(id=rid,actor=owner[0],session=owner[1],action=msg['action'],boot=self.boot,created=tick,expires=tick+TTL_NS)
                        db.execute('INSERT INTO requests VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(*b.values(),bound_digest(b),'PENDING',None,None,'REQUESTED'))
                        row=self.transition(db,rid,'PENDING',uid,'REQUESTED')
                else:
                    require(row is not None,'NOT_FOUND')
                    if op=='supervised_cancel':
                        require(row['state']=='PENDING','NOT_PENDING')
                        row=self.transition(db,rid,'CANCELLED',uid,'OWNER_CANCELLED')
                return reply(request=self.view(db,row))
        except (ValueError,TypeError,KeyError,RecursionError) as exc:
            reason=str(exc)
            return reply(False,reason=reason if re.fullmatch(r'[A-Z_]{1,64}',reason) else 'INVALID_REQUEST')

    def local_list(self):
        with self.transaction() as db:
            self.expire(db)
            return [self.view(db,r) for r in db.execute("SELECT * FROM requests ORDER BY CASE WHEN state IN ('CLAIMED','LINKED','REVIEW_REQUIRED') THEN 0 ELSE 1 END, created DESC LIMIT 50")]

    def claim(self,rid,digest,verify,*,allowed_actions=None):
        """Consumo atómico previo a cualquier invocación del ejecutor; verify no actúa sobre red."""
        require(valid(rid,HEX_ID) and valid(digest,HEX_DIGEST),'INVALID_APPROVAL')
        with self.transaction() as db:
            row=self.get(db,rid)
            require(row is not None and row['state']=='PENDING','NOT_PENDING')
            require(row['digest']==digest and bound_digest(row)==digest,'DIGEST_MISMATCH')
            # Validamos el ejecutor antes de consumir la solicitud.
            require(allowed_actions is None or row['action'] in allowed_actions,
                    'ACTION_NOT_IMPLEMENTED')
            require(self.fresh(row),'EXPIRED')
            require(not db.execute("SELECT 1 FROM requests WHERE state IN ('CLAIMED','LINKED','REVIEW_REQUIRED')").fetchone(),'UNRESOLVED_SUPERVISED')
            require(verify(row['actor'],row['session']),'SESSION_REVOKED')
            require(self.fresh(row),'EXPIRED')
            return dict(self.transition(db,rid,'CLAIMED',0,'ADMIN_CONSUMED'))

    def link(self,rid,admin_id,admin_digest):
        require(valid(admin_id,HEX_ID) and valid(admin_digest,HEX_DIGEST),'INVALID_ADMIN_LINK')
        with self.transaction() as db:
            row=self.get(db,rid); require(row is not None and row['state']=='CLAIMED','NOT_CLAIMED')
            require(not db.execute('SELECT 1 FROM requests WHERE admin_id=?',(admin_id,)).fetchone(),'ADMIN_LINK_REUSED')
            db.execute('UPDATE requests SET admin_id=?,admin_digest=? WHERE id=?',(admin_id,admin_digest,rid))
            self.transition(db,rid,'LINKED',0,'ADMIN_BOUND')

    def finish(self,rid,state,reason):
        require(state in ('VERIFIED','FAILED_NO_STIMULUS','REVIEW_REQUIRED') and valid(reason,re.compile(r'[A-Z_]{1,64}')),'INVALID_FINAL')
        with self.transaction() as db:
            row=self.get(db,rid); require(row is not None and row['state'] in ('CLAIMED','LINKED'),'NOT_CLAIMED')
            require(state!='VERIFIED' or row['state']=='LINKED','ADMIN_LINK_REQUIRED')
            return self.view(db,self.transition(db,rid,state,0,reason))


    def reconcile_linked(self,rid,digest,read_admin):
        """Solo reconciliar por journal administrativo terminal coincidente; sin actuar de nuevo."""
        require(valid(rid,HEX_ID) and valid(digest,HEX_DIGEST),'INVALID_APPROVAL')
        # La reconciliación vincula ambos registros y exige evidencia de restauración o de ausencia de estímulo antes de determinar el estado terminal.
        with self.transaction() as db:
            row=self.get(db,rid)
            require(row is not None and row['state'] in ('LINKED','REVIEW_REQUIRED') and row['admin_id'] is not None,'RECONCILIATION_LINK_REQUIRED')
            require(row['digest']==digest and bound_digest(row)==digest,'DIGEST_MISMATCH')
            admin=read_admin(row['admin_id'])
            require(admin['binding']['id']==row['admin_id'] and admin['binding']['action']==row['action'] and admin['digest']==row['admin_digest'],'ADMIN_LINK_MISMATCH')
            state=admin['state']
            if state=='VERIFIED':
                require(admin['outcome']['restored'] is True and admin['outcome']['stimulus_observed'] is True,'ADMIN_OUTCOME_UNCONFIRMED')
                final='VERIFIED'
            elif state in ('CANCELLED','EXPIRED'):
                require(not any(e['state']=='EXECUTING' for e in admin['events']),'ADMIN_CONSUMPTION_UNCERTAIN')
                final='FAILED_NO_STIMULUS'
            elif state=='FAILED_BASELINE_VERIFIED':
                require(admin['reconciliation']['baseline_verified'] is True and admin['reconciliation']['cycle_accepted'] is False,'ADMIN_OUTCOME_UNCONFIRMED')
                final='FAILED_BASELINE_VERIFIED'
            else:
                raise ValueError('ADMIN_UNRESOLVED')
            return self.view(db,self.transition(db,rid,final,0,'ADMIN_TERMINAL_RECONCILED'))


class Multiplex:
    """Mantener intacto el contrato histórico NOOP y enrutar solo el prefijo nuevo."""
    def __init__(self,noop,supervised):
        self.noop,self.supervised,self.uid=noop,supervised,noop.uid

    def dispatch(self,uid,msg):
        if type(msg) is dict and type(msg.get('op')) is str and msg['op'].startswith('supervised_'):
            return self.supervised.dispatch(uid,msg)
        return self.noop.dispatch(uid,msg)
