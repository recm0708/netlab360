#!/usr/bin/env python3
"""Frontera administrativa independiente de las solicitudes NOOP.

La primera integración admite dos ciclos acotados mediante controladores
históricos. No se registra en la API, no escucha sockets y no admite shell.
"""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import time

LIB = Path('/usr/local/libexec/netlab360')
INSTALL = LIB / 's08-rfc-admin.py'
STATE = Path('/var/lib/netlab360/s08-rfc-admin')
ACTIONS = ('WAN_PRIMARY', 'OSPF_COST', 'HTTP_HA', 'LACP_MEMBER', 'SDN_PORT', 'HQ_LATENCY')
AVAILABLE = ('WAN_PRIMARY', 'HQ_LATENCY')
TTL = 120_000_000_000
TERMINAL = {'VERIFIED', 'CANCELLED', 'EXPIRED'}
ID = re.compile(r'[0-9a-f]{32}')
HASHES = {
    's07-preflight.py': 'e75c5bc9ab60303d5cd64a52017be391a6fb974006fc90cc69046e79af451299',
    's07-wan-trial.py': '59663c122886c843ef00409276cee13a4bee165f5afb477028727514eda47cd2',
    's06-hq-controlador.py': 'c23d7ee28a8f6aff8dfc937947d4c28ed26083a16c7540e345c3c97552b81078',
}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def trusted(path, directory=False):
    """No confiar en código o directorios modificables por terceros."""
    path = Path(path)
    require(path.is_absolute() and path.resolve(strict=True) == path, 'UNTRUSTED_PATH')
    for parent in path.parents:
        info = parent.lstat()
        require(info.st_uid == 0 and stat.S_ISDIR(info.st_mode)
                and not info.st_mode & 0o022, 'UNTRUSTED_PARENT')
    info = path.lstat()
    require(info.st_uid == 0 and not info.st_mode & 0o022, 'UNTRUSTED_OWNER_MODE')
    if directory:
        require(stat.S_ISDIR(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o700, 'UNTRUSTED_STATE')
    else:
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, 'UNTRUSTED_FILE')
    return path


def boot_id():
    return Path('/proc/sys/kernel/random/boot_id').read_text().strip()


class AdminJournal:
    """Journal local con exclusión global y consumo previo a la actuación."""
    def __init__(self, directory, backend, clock=time.monotonic_ns, boot=boot_id):
        self.directory = Path(directory)
        self.backend = backend
        self.clock = clock
        self.boot = boot

    @contextmanager
    def lock(self):
        fd = os.open(self.directory/'lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            info = os.fstat(fd)
            require(info.st_uid == os.geteuid() and stat.S_ISREG(info.st_mode)
                    and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600, 'UNSAFE_LOCK')
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
        finally:
            os.close(fd)

    def path(self, rid):
        require(type(rid) is str and ID.fullmatch(rid), 'INVALID_ID')
        return self.directory/(rid+'.json')

    def save(self, row):
        path = self.path(row['binding']['id'])
        temp = self.directory/('.tmp-'+secrets.token_hex(16))
        try:
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'w') as f:
                f.write(canonical(row)+'\n')
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp, path)
            fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            if temp.exists():
                temp.unlink()

    def load(self, rid):
        path = self.path(rid)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd) as f:
            info = os.fstat(f.fileno())
            require(info.st_uid == os.geteuid() and stat.S_ISREG(info.st_mode)
                    and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600
                    and info.st_size <= 1048576, 'UNSAFE_JOURNAL')
            row = json.load(f)
        require(row['binding']['id'] == rid and row['digest'] == digest(row['binding'])
                and row['binding']['action'] in AVAILABLE and row['schema'] == 'NETLAB360_ADMIN_RFC_V1', 'INVALID_JOURNAL')
        return row

    def event(self, row, state, reason):
        row['state'] = state
        row['events'].append({'state': state, 'reason': reason, 'tick': self.clock(), 'boot': self.boot()})
        self.save(row)

    def fresh(self, row):
        b = row['binding']
        return b['boot'] == self.boot() and b['created'] <= self.clock() < b['expires']

    def prepare(self, action):
        require(action in AVAILABLE, 'EXECUTOR_UNAVAILABLE')
        with self.lock():
            for path in self.directory.glob('*.json'):
                row = self.load(path.stem)
                if row['state'] == 'PENDING' and not self.fresh(row):
                    self.event(row, 'EXPIRED', 'TTL_OR_BOOT')
                require(row['state'] in TERMINAL, 'UNRESOLVED_TRANSACTION')
            require(sum(1 for _ in self.directory.glob('*.json')) < 1024, 'JOURNAL_CAPACITY')
            baseline = self.backend.snapshot(action)
            tick = self.clock()
            rid = secrets.token_hex(16)
            require(not self.path(rid).exists(), 'ID_COLLISION')
            binding = {'id': rid, 'action': action, 'boot': self.boot(), 'created': tick,
                       'expires': tick+TTL, 'baseline': baseline}
            row = {'schema': 'NETLAB360_ADMIN_RFC_V1', 'binding': binding, 'digest': digest(binding), 'events': []}
            self.event(row, 'PENDING', 'ADMIN_PREPARED')
            return row

    def cancel(self, rid):
        with self.lock():
            row = self.load(rid)
            require(row['state'] == 'PENDING', 'NOT_PENDING')
            self.event(row, 'CANCELLED', 'ADMIN_CANCELLED')
            return row

    def execute(self, rid, confirm):
        with self.lock():
            row = self.load(rid)
            require(row['state'] == 'PENDING', 'NOT_PENDING')
            if not self.fresh(row):
                self.event(row, 'EXPIRED', 'TTL_OR_BOOT')
                raise ValueError('EXPIRED')
            b = row['binding']
            require(confirm('APROBAR '+rid+' '+row['digest']), 'APPROVAL_DENIED')
            require(self.backend.snapshot(b['action']) == b['baseline'], 'BASELINE_CHANGED')
            if not self.fresh(row):
                self.event(row, 'EXPIRED', 'TTL_OR_BOOT')
                raise ValueError('EXPIRED')
            # Persistir consumo antes de llamar al controlador; nunca reintentar una actuación incierta.
            self.event(row, 'EXECUTING', 'ADMIN_CONSUMED')
            try:
                outcome = self.backend.cycle(b['action'], b['baseline'])
                require(outcome.get('restored') is True and outcome.get('stimulus_observed') is True,
                        'CYCLE_UNVERIFIED')
                require(self.backend.snapshot(b['action']) == b['baseline'], 'POSTCONDITIONS_CHANGED')
                row['outcome'] = outcome
                self.event(row, 'VERIFIED', 'BASELINE_RESTORED')
            except BaseException:
                self.event(row, 'REVIEW_REQUIRED', 'EXECUTION_OR_RESTORATION_UNCERTAIN')
                raise
            return row


class RealBackend:
    """Invocar solo controladores fijos, cotejados y administrados por root."""
    def call(self, name, *args, timeout=60):
        path = trusted(LIB/name)
        require(hashlib.sha256(path.read_bytes()).hexdigest() == HASHES[name], 'CONTROLLER_CHANGED')
        result = subprocess.run(('/usr/bin/python3', '-I', '-B', str(path), *args),
                                cwd='/', env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin', 'HOME':'/root', 'LC_ALL':'C.UTF-8'},
                                text=True, capture_output=True, timeout=timeout, check=False)
        require(result.returncode == 0, 'CONTROLLER_FAILED:'+name+':'+str(result.returncode))
        return result.stdout

    def preflight(self):
        d = json.loads(self.call('s07-preflight.py','check'))
        require(d['ok'] is True and d['identity_verified'] is True and d['configuration_status']=='MET'
                and d['execution_authorized'] is False and d['network_mutations_authorized'] is False, 'PREFLIGHT_DENIED')
        return {k:d[k] for k in ('costs','neighbors','routes','management')}

    def wan(self, *args):
        d = json.loads(self.call('s07-wan-trial.py',*args))
        require(d['ok'] is True, 'WAN_DENIED')
        return d

    def netem(self, *args):
        return self.call('s06-hq-controlador.py',*args)

    def netem_status(self):
        raw = self.netem('status')
        prefix = 'S06_042_STATE_JSON='
        values = [line[len(prefix):] for line in raw.splitlines() if line.startswith(prefix)]
        require(len(values)==1, 'NETEM_STATUS_INVALID')
        d = json.loads(values[0])
        require(d['target']=='nl360-s02-h-hq-120/eth0', 'NETEM_SCOPE_INVALID')
        return d

    def snapshot(self, action):
        require(action in AVAILABLE, 'EXECUTOR_UNAVAILABLE')
        base = self.preflight()
        for root, pattern, terminal in (
            ('/var/lib/netlab360/s07-wan-trial', '*.json', {'VERIFIED'}),
            ('/var/lib/netlab360/s07-ospf-trial', '*/transaction.json', {'VERIFIED','EXPIRED','CANCELLED'}),
        ):
            trusted(Path(root),directory=True)
            for path in Path(root).glob(pattern):
                require(json.loads(trusted(path).read_text())['status'] in terminal, 'HISTORICAL_UNRESOLVED')
        # Las otras intervenciones históricas se mantienen fuera del ciclo administrativo.
        timers = subprocess.run(('/usr/bin/systemctl','list-units','--type=timer','--state=active','--plain','--no-legend','--no-pager'),
                                text=True,capture_output=True,timeout=10,check=True).stdout
        for line in timers.splitlines():
            fields = line.split()
            if len(fields)>=4 and fields[3] in ('waiting','running'):
                require(not (fields[0].startswith(('netlab360-s06-hq-', 'netlab360-s07-', 'nl360-s05-'))
                             and re.search(r'rescue|rescate|watchdog|trial|recover|restore|netlab360-s06-hq-',fields[0])),
                        'INTERVENTION_TIMER_ACTIVE')
        netem = self.netem_status()
        require(netem['state']=='NONE' and netem['qdisc']=='BASELINE', 'NETEM_BASELINE_DENIED')
        if action == 'WAN_PRIMARY':
            d = self.wan('check')
            require(d['target']=='HQ/s1p' and d['admin_up'] is True, 'WAN_BASELINE_DENIED')
            base['resource_identity'] = d['identity']
        else:
            require('S06_042_GUARD_AUDIT=OK_READONLY' in self.netem('audit').splitlines(), 'NETEM_AUDIT_DENIED')
            ns = Path('/run/netns/nl360-s02-h-hq-120').stat()
            base['resource_identity'] = [ns.st_dev,ns.st_ino]
        return base

    def cycle(self, action, baseline):
        require(action in AVAILABLE, 'EXECUTOR_UNAVAILABLE')
        if action == 'WAN_PRIMARY':
            d = self.wan('start')
            rid = d.get('id')
            require(type(rid) is str and ID.fullmatch(rid), 'WAN_ID_INVALID')
            observed = False
            try:
                require(d['status']=='DOWN' and d['identity']==baseline['resource_identity'], 'WAN_STIMULUS_UNVERIFIED')
                # El controlador histórico acredita DOWN y watchdog antes del estímulo.
                observed = True
            finally:
                up = self.wan('restore',rid)
                require(up['status'] in ('UP','VERIFIED'), 'WAN_RESTORE_UNVERIFIED')
            deadline = time.monotonic()+70
            while True:
                try:
                    end = self.wan('finish',rid)
                    require(end['status']=='VERIFIED', 'WAN_POSTCHECK_UNVERIFIED')
                    break
                except ValueError:
                    if time.monotonic()>=deadline:
                        raise
                    time.sleep(2)
            return {'restored':True,'stimulus_observed':observed,'historical_id':rid,'coverage':'ADMIN_DOWN_UP_NOT_TRAFFIC'}
        # El watchdog histórico restaura por vencimiento; no se fuerza el borrado de una cola ajena.
        raw = self.netem('start','--approve','AUTORIZO_HQ_VLAN120_NETEM_40MS_35S')
        require('S06_042_PRODUCTION_QDISC=APPLIED' in raw.splitlines(), 'NETEM_STIMULUS_UNVERIFIED')
        d = self.netem_status()
        token = d.get('token')
        require(d['state']=='APPLIED' and d['qdisc']=='OWN_NETEM' and d.get('ns_identity')==baseline['resource_identity'] and type(token) is str
                and re.fullmatch(r'[0-9a-f]{16}',token), 'NETEM_APPLY_UNVERIFIED')
        deadline = time.monotonic()+65
        while True:
            d = self.netem_status()
            require(d.get('token')==token and d['state']!='ESCALATED', 'NETEM_STATE_UNCERTAIN')
            if d['state']=='RESTORED' and d['qdisc']=='BASELINE':
                break
            require(time.monotonic()<deadline,'NETEM_WATCHDOG_TIMEOUT')
            time.sleep(1)
        require(d.get('restoration_trigger')=='WATCHDOG', 'NETEM_RESTORE_TRIGGER_UNEXPECTED')
        self.netem('cleanup')
        return {'restored':True,'stimulus_observed':True,'coverage':'QDISC_APPLIED_WATCHDOG_RESTORED_NOT_RTT',
                'historical_state':d['state'],'restoration_trigger':d['restoration_trigger']}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='op', required=True)
    q = sub.add_parser('prepare'); q.add_argument('action',choices=ACTIONS)
    for op in ('execute','cancel','status'):
        q = sub.add_parser(op); q.add_argument('id')
    args = p.parse_args()
    require(os.geteuid()==0 and Path(__file__).resolve()==INSTALL,'INSTALLED_ROOT_REQUIRED')
    trusted(INSTALL)
    trusted(STATE,directory=True)
    os.umask(0o077)
    journal = AdminJournal(STATE,RealBackend())
    if args.op=='prepare':
        row = journal.prepare(args.action)
    elif args.op=='cancel':
        row = journal.cancel(args.id)
    elif args.op=='status':
        with journal.lock():
            row = journal.load(args.id)
    else:
        def confirm(phrase):
            with open('/dev/tty','w', buffering=1) as output:
                output.write('Confirmación administrativa exacta: '+phrase+'\n')
            with open('/dev/tty','r') as source:
                return source.readline(256).rstrip('\n')==phrase
        row = journal.execute(args.id,confirm)
    print(json.dumps(row,ensure_ascii=False,indent=2))


if __name__=='__main__':
    try:
        main()
    except (ValueError,OSError,KeyError,TypeError,subprocess.SubprocessError) as exc:
        print('ADMIN_RFC_DENIED_OR_REVIEW='+str(exc))
        raise SystemExit(3)
