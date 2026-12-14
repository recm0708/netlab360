#!/usr/bin/env python3
"""Frontera administrativa independiente de las solicitudes NOOP.

Admitimos seis ciclos acotados con restauración independiente.
No se registra en la API, no escucha sockets y no admite shell.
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
AVAILABLE = ACTIONS
TTL = 120_000_000_000
TERMINAL = {'VERIFIED', 'CANCELLED', 'EXPIRED', 'FAILED_BASELINE_VERIFIED'}
ID = re.compile(r'[0-9a-f]{32}')
HASHES = {
    's07-ospf-trial.py': '9e8f5622f86b9af7e466659507d12cedd83225ee07ff54f3fc0dfa117f422f34',
    's07-preflight.py': 'a2ed2ddab87371030cb1d7358a80ca0de16925e5711d1c99a5324b7ee050b2a7',
    's07-wan-trial.py': '270388b2897afa3255c0b6eb75477570d07c368ca7bc8065e7c386a040c6d8b1',
    's06-hq-controlador.py': '23ab9893788f20bf48ae983c5682cbd91abe267558cae5194764a13ad293d8b5',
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

    # Guardamos el journal RFC con archivo privado exclusivo, fsync y reemplazo atómico; sincronizamos el directorio antes de considerar persistido el estado.
    def save(self, row):
        path = self.path(row['binding']['id'])
        temp = self.directory/('.tmp-'+secrets.token_hex(16))
        # La escritura del diario crea un temporal exclusivo, sincroniza su contenido y reemplaza el registro de forma atómica.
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

    # Rechazamos transacciones sin resolver antes de preparar una RFC; fijamos línea base, acción, arranque y caducidad en su vinculación.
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

    def reconcile_wan(self, rid, confirm):
        """Cerrar un fallo consumido únicamente por línea base comprobada; nunca como éxito."""
        # La conciliación administrativa verifica retorno de línea base sin convertir un ciclo incierto en ensayo aceptado.
        with self.lock():
            row = self.load(rid)
            binding = row['binding']
            require(row['state'] == 'REVIEW_REQUIRED' and binding['action'] == 'WAN_PRIMARY', 'RECONCILIATION_DENIED')
            require(binding['boot'] == self.boot(), 'RECONCILIATION_BOOT_CHANGED')
            require([e['state'] for e in row['events']] == ['PENDING', 'EXECUTING', 'REVIEW_REQUIRED'] and 'outcome' not in row, 'RECONCILIATION_HISTORY_DENIED')
            for path in self.directory.glob('*.json'):
                if path.stem != rid:
                    require(self.load(path.stem)['state'] in TERMINAL, 'OTHER_UNRESOLVED_TRANSACTION')
            baseline = binding['baseline']
            require(self.backend.reconciliation_snapshot() == baseline, 'RECONCILIATION_BASELINE_CHANGED')
            tick = self.clock()
            require(confirm('RECONCILIAR '+rid+' '+row['digest']), 'RECONCILIATION_DENIED')
            require(self.backend.reconciliation_snapshot() == baseline, 'RECONCILIATION_BASELINE_CHANGED')
            require(binding['boot'] == self.boot() and tick <= self.clock() < tick+TTL, 'RECONCILIATION_EXPIRED')
            row['reconciliation'] = {'baseline_verified':True, 'cycle_accepted':False,
                                     'stimulus_verified':False, 'network_mutations_authorized':False,
                                     'baseline_digest':digest(baseline)}
            self.event(row, 'FAILED_BASELINE_VERIFIED', 'ADMIN_RECONCILED_WITHOUT_CYCLE_ACCEPTANCE')
            return row

    # Conciliamos un fallo SDN solo con historia, arranque y línea base comprobados antes y después de confirmar; no lo convertimos en ciclo exitoso.
    def reconcile_sdn(self, rid, resource_id, confirm):
        with self.lock():
            row=self.load(rid); b=row['binding']
            require(row['state']=='REVIEW_REQUIRED' and b['action']=='SDN_PORT' and 'outcome' not in row,'RECONCILIATION_DENIED')
            require(b['boot']==self.boot(),'RECONCILIATION_BOOT_CHANGED')
            require([e['state'] for e in row['events']]==['PENDING','EXECUTING','REVIEW_REQUIRED'],'RECONCILIATION_HISTORY_DENIED')
            for path in self.directory.glob('*.json'):
                if path.stem!=rid:
                    require(self.load(path.stem)['state'] in TERMINAL,'OTHER_UNRESOLVED_TRANSACTION')
            evidence=self.backend.sdn_reconciliation_snapshot(row,resource_id)
            require(evidence['baseline']==b['baseline'],'RECONCILIATION_BASELINE_CHANGED')
            tick=self.clock()
            require(confirm('RECONCILIAR '+rid+' '+row['digest']),'RECONCILIATION_DENIED')
            require(self.backend.sdn_reconciliation_snapshot(row,resource_id)==evidence,'RECONCILIATION_BASELINE_CHANGED')
            require(b['boot']==self.boot() and tick<=self.clock()<tick+TTL,'RECONCILIATION_EXPIRED')
            row['reconciliation']={'baseline_verified':True,'cycle_accepted':False,'stimulus_verified':True,
                'network_mutations_authorized':False,'baseline_digest':digest(b['baseline']),
                'resource_id':resource_id,'resource_digest':evidence['resource_digest']}
            self.event(row,'FAILED_BASELINE_VERIFIED','ADMIN_RECONCILED_WITHOUT_CYCLE_ACCEPTANCE')
            return row

    # La ejecución consume la autorización administrativa vinculada y solo declara éxito después de contrastar la restauración y la línea base.
    def execute(self, rid, confirm):
        # El bloqueo del diario mantiene vinculados la confirmación, el consumo de autorización y las transiciones de estado.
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
            except BaseException as exc:
                row['failure'] = failure_detail(exc)
                self.event(row, 'REVIEW_REQUIRED', 'EXECUTION_OR_RESTORATION_UNCERTAIN')
                raise
            return row


# La guarda solo conoce los tres recursos fijos; no acepta rutas ni comandos del cliente.
RESOURCE_ACTIONS = ('HTTP_HA', 'LACP_MEMBER', 'SDN_PORT')
RESOURCE_STATE = STATE / 'resources'
HTTP_UNIT = 'netlab360-s05-ha-backend-hq.service'
CLIENT_NS = 'nl360-s05-lacp-s1'
SW_NS = 'nl360-s02-sw-s1'
SDN_NS = 'nl360-s05-sdn-a'
TIMER_PREFIX = 'netlab360-s08-rfc-guard-'


def fixed_run(*argv, allowed=(0,), timeout=15):
    """Ejecutar argv internos, sin shell ni entorno del solicitante."""
    p = subprocess.run(argv, cwd='/', env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','HOME':'/root','LC_ALL':'C'},
                       text=True, capture_output=True, timeout=timeout, check=False)
    require(p.returncode in allowed and len(p.stdout) <= 262144, 'FIXED_COMMAND_FAILED:'+str(argv[0]))
    return p


def output(*argv, **kw):
    return fixed_run(*argv, **kw).stdout.strip()


def ns_identity(ns):
    if ns is None:
        s = Path('/proc/self/ns/net').stat()
    else:
        p = Path('/run/netns') / ns
        require(not p.is_symlink(), 'NAMESPACE_LINK_DENIED')
        s = p.stat()
        require(s.st_ino != Path('/proc/self/ns/net').stat().st_ino, 'HOST_NAMESPACE_DENIED')
    return [s.st_dev,s.st_ino]


def ip_prefix(ns):
    return ('/usr/sbin/ip',) if ns is None else ('/usr/sbin/ip','-n',ns)


def link_identity(ns, dev):
    """Vincular nombre, namespace, índice, MAC, peer y tipo sin incluir estado UP."""
    before = ns_identity(ns)
    rows = json.loads(output(*ip_prefix(ns),'-j','-d','link','show','dev',dev))
    require(type(rows) is list and len(rows)==1, 'LINK_NOT_UNIQUE')
    row = rows[0]
    require(row['ifname'].split('@')[0]==dev and type(row['ifindex']) is int
            and row['ifindex']>0 and isinstance(row.get('address'),str)
            and re.fullmatch(r'[0-9a-f]{2}(?::[0-9a-f]{2}){5}',row['address']), 'LINK_IDENTITY_INVALID')
    require(ns_identity(ns)==before, 'NAMESPACE_CHANGED')
    identity = {k:row.get(k) for k in ('ifindex','link_index','address','ifalias','master')}
    identity.update(namespace=before,device=dev,kind=row.get('linkinfo',{}).get('info_kind'))
    return identity, 'UP' in row['flags']


def unit_identity():
    raw = output('/usr/bin/systemctl','show',HTTP_UNIT,'-p','Id','-p','LoadState','-p','FragmentPath','-p','DropInPaths','-p','ActiveState','-p','NeedDaemonReload')
    fields = dict(line.split('=',1) for line in raw.splitlines())
    require(fields['Id']==HTTP_UNIT and fields['LoadState']=='loaded' and fields['NeedDaemonReload']=='no', 'HTTP_UNIT_IDENTITY')
    paths = [fields['FragmentPath'],*fields['DropInPaths'].split()]
    require(paths[0] and all(p.startswith(('/etc/systemd/system/','/usr/lib/systemd/system/','/lib/systemd/system/')) for p in paths), 'HTTP_UNIT_PATH')
    # Cotejamos fragmento y drop-ins, no MainPID, porque el retorno inicia un proceso nuevo.
    hashes = {p:hashlib.sha256(trusted(Path(p)).read_bytes()).hexdigest() for p in paths}
    require(fields['ActiveState'] in ('active','inactive'), 'HTTP_UNIT_TRANSITION')
    return {'unit':HTTP_UNIT,'fragments':hashes},fields['ActiveState']=='active'


def ovs(*args):
    return output('/usr/bin/ovs-vsctl','--timeout=8',*args,timeout=12)


# Vinculamos cada recurso HTTP, LACP o SDN a su identidad real y catálogo fijo, incluyendo pares veth y controlador cuando corresponde.
def resource_identity(action):
    if action == 'HTTP_HA':
        return unit_identity()
    # La identidad LACP exige alias común de propiedad y pares veth recíprocos conectados a los agregadores previstos.
    if action == 'LACP_MEMBER':
        rows = {}
        for ns, names in ((CLIENT_NS,('bond0','s5c1','s5c2')),(SW_NS,('s5bond0','s5p1','s5p2'))):
            for dev in names:
                rows[dev] = link_identity(ns,dev)
        ids = {k:v[0] for k,v in rows.items()}
        aliases = {v['ifalias'] for v in ids.values()}
        require(len(aliases)==1 and isinstance(next(iter(aliases)),str)
                and re.fullmatch(r'S05_S1_[0-9a-f]{16}',next(iter(aliases))), 'LACP_OWNER_INVALID')
        require(ids['bond0']['kind']==ids['s5bond0']['kind']=='bond', 'LACP_BOND_IDENTITY')
        for client, switch in (('s5c1','s5p1'),('s5c2','s5p2')):
            c,s = ids[client],ids[switch]
            require(c['kind']==s['kind']=='veth' and c['link_index']==s['ifindex'] and s['link_index']==c['ifindex']
                    and c['master']=='bond0' and s['master']=='s5bond0', 'LACP_PEER_IDENTITY')
        return ids,rows['s5c1'][1]
    require(action=='SDN_PORT', 'RESOURCE_ACTION_DENIED')
    bridge='br-s05-sdn'
    require(ovs('get','Bridge',bridge,'external_ids:netlab360-owner').strip('"')=='NETLAB360_S05_SDN_V1', 'SDN_OWNER_INVALID')
    require(set(ovs('list-ports',bridge).splitlines())=={'sdna0','sdnb0','sdnc0'}, 'SDN_PORTS_CHANGED')
    require(ovs('get','Interface','sdna0','ofport')=='1', 'SDN_OFPORT_CHANGED')
    controller = output('/usr/bin/docker','inspect','--format','{{.Id}} {{index .Config.Labels "netlab360.owner"}}','nl360-s05-faucet').split()
    require(len(controller)==2 and re.fullmatch(r'[0-9a-f]{64}',controller[0]) and controller[1]=='NETLAB360_S05_SDN_V1','SDN_CONTROLLER_IDENTITY')
    control_uuids=re.findall(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',ovs('get','Bridge',bridge,'controller'))
    require(len(control_uuids)==1,'SDN_CONTROLLER_UUID')
    control_uuid=control_uuids[0]
    require(ovs('get','Controller',control_uuid,'target').strip(chr(34))=='tcp:127.0.0.1:16653','SDN_CONTROLLER_TARGET')
    host,up=link_identity(None,'sdna0')
    peer,peer_up=link_identity(SDN_NS,'eth0')
    require(host['kind']==peer['kind']=='veth' and host['link_index']==peer['ifindex'] and peer['link_index']==host['ifindex'], 'SDN_PEER_IDENTITY')
    return {'host':host,'peer':peer,'bridge_uuid':ovs('get','Bridge',bridge,'_uuid'),
            'interface_uuid':ovs('get','Interface','sdna0','_uuid'),'controller':controller[0],'controller_uuid':control_uuid},up


def http_probe(backend, phase):
    # La evidencia procede de S2, no de un cliente suministrado por la API.
    source='nl360-s02-h-s2-320'
    inode=ns_identity(source)
    addr=json.loads(output(*ip_prefix(source),'-j','-4','addr','show'))
    require(any(a.get('local')=='10.72.20.20' and a.get('prefixlen')==24 for row in addr for a in row.get('addr_info',[])),'HTTP_SOURCE_IDENTITY')
    d=json.loads(output('/usr/sbin/ip','netns','exec','nl360-s02-h-s2-320','/usr/bin/curl','--noproxy','*','-fsS','--max-time','4',
                        'http://10.70.20.23:8080/api/v1/service',timeout=6))
    require(all(d.get(k)==v for k,v in {'service':'netlab360-s05-ha','id':'FRONTAL_HQ','role':'frontend',
                    'status':'available','active_backend':backend,'selected_path':phase}.items()) and ns_identity(source)==inode, 'HTTP_OBSERVATION_MISMATCH')


# El sondeo ICMP contrasta el resultado esperado según el recurso y comprueba los contadores, no solo el código de retorno.
def ping(ns, ip, allowed):
    if ns not in ('nl360-s05-sdn-a','nl360-s05-sdn-b','nl360-s05-sdn-c'):
        p=fixed_run('/usr/sbin/ip','netns','exec',ns,'/usr/bin/ping','-n','-c','2','-W','1',ip,allowed=(0,1),timeout=6)
        require(p.returncode==(0 if allowed else 1), 'ICMP_EXPECTATION_MISMATCH')
        m=re.search(r'2 packets transmitted, (\d+) received',p.stdout)
        require(m and int(m[1])==(2 if allowed else 0), 'ICMP_COUNT_MISMATCH')
        return
    # iputils con deadline puede transmitir más de dos paquetes si no recibe respuestas.
    # Solo repetir lecturas incompletas, jamás aceptar un timeout como aislamiento.
    for attempt in range(2):
        try:
            p=fixed_run('/usr/sbin/ip','netns','exec',ns,'/usr/bin/ping','-n','-c','2','-W','1','-w','5',ip,allowed=(0,1),timeout=15)
        except subprocess.TimeoutExpired:
            if attempt: raise
            continue
        matches=re.findall(r'^(\d+) packets transmitted, (\d+) received(?:,|$)',p.stdout,re.M)
        require(len(matches)==1,'ICMP_COUNT_MISMATCH')
        sent,received=map(int,matches[0])
        if not allowed:
            require(received==0,'ICMP_COUNT_MISMATCH')
            require(p.returncode==1,'ICMP_EXPECTATION_MISMATCH')
            if 2<=sent<=6: return
        elif p.returncode==0 and received==2 and 2<=sent<=6:
            return
        if attempt: raise ValueError('ICMP_COUNT_MISMATCH')
    raise ValueError('ICMP_COUNT_MISMATCH')


# Verificamos el estado solicitado y la conectividad específica de cada recurso; repetimos la identidad al final para detectar cambios durante la observación.
def observe_resource(action, up):
    identity, actual=resource_identity(action)
    require(actual is up,'RESOURCE_STATE_MISMATCH')
    # Las observaciones funcionales dependen del recurso: retorno HTTP, miembros LACP y conectividad SDN con aislamiento conservado.
    if action=='HTTP_HA':
        http_probe('BACKEND_HQ' if up else 'BACKEND_S1','PRINCIPAL' if up else 'RESPALDO')
    elif action=='LACP_MEMBER':
        expected=2 if up else 1
        for ns,dev in ((CLIENT_NS,'bond0'),(CLIENT_NS,'s5c2'),(SW_NS,'s5bond0'),(SW_NS,'s5p1'),(SW_NS,'s5p2')):
            require(link_identity(ns,dev)[1],'LACP_OTHER_MEMBER_DOWN')
        addr=output(*ip_prefix(CLIENT_NS),'-4','-br','address','show','dev','bond0')
        route=output(*ip_prefix(CLIENT_NS),'-4','route','show','default')
        require('10.71.20.40/24' in addr and 'default via 10.71.20.1 dev bond0' in route,'LACP_ADDRESS_ROUTE')
        vlans=output('/usr/sbin/ip','netns','exec',SW_NS,'/usr/sbin/bridge','vlan','show','dev','s5bond0')
        require(re.search(r'(?<!\d)220(?!\d).*PVID.*Untagged',vlans,re.I),'LACP_VLAN_MISMATCH')
        for ns,dev in ((CLIENT_NS,'bond0'),(SW_NS,'s5bond0')):
            b=output('/usr/sbin/ip','netns','exec',ns,'/usr/bin/cat','/proc/net/bonding/'+dev)
            require('IEEE 802.3ad' in b and re.search(r'^\s*Number of ports:\s*'+str(expected)+r'\s*$',b,re.M),'LACP_COUNT_MISMATCH')
        for dst in ('10.71.20.1','10.70.20.23','10.71.20.21','10.72.20.20'):
            ping(CLIENT_NS,dst,True)
        http_probe('BACKEND_HQ','PRINCIPAL')
    else:
        require(ovs('get','Controller',identity['controller_uuid'],'is_connected')=='true','SDN_CONTROLLER_UNAVAILABLE')
        for site,octet in (('a',11),('b',12),('c',13)):
            ns='nl360-s05-sdn-'+site
            dev='eth0'
            require(link_identity(ns,dev)[1],'SDN_CLIENT_ADMIN_DOWN')
            addr=json.loads(output(*ip_prefix(ns),'-j','-4','addr','show','dev',dev))
            require(any(a.get('local')==f'198.18.41.{octet}' and a.get('prefixlen')==24 for row in addr for a in row.get('addr_info',[])),'SDN_CLIENT_ADDRESS')
        ping(SDN_NS,'198.18.41.12',up)
        ping('nl360-s05-sdn-b','198.18.41.13',False)
    require(resource_identity(action)==(identity,up),'RESOURCE_CHANGED_DURING_OBSERVATION')
    return identity


def wait_observed(action, up, identity, seconds=24):
    deadline=time.monotonic()+seconds
    while True:
        try:
            require(observe_resource(action,up)==identity,'RESOURCE_IDENTITY_CHANGED')
            return
        except (ValueError,OSError,subprocess.SubprocessError):
            if time.monotonic()>=deadline:
                raise
            time.sleep(1)


def set_resource(action, identity, up):
    current,actual=resource_identity(action)
    require(current==identity,'RESOURCE_IDENTITY_CHANGED')
    if actual is up:
        return
    if action=='HTTP_HA':
        output('/usr/bin/systemctl','start' if up else 'stop',HTTP_UNIT,timeout=20)
    elif action=='LACP_MEMBER':
        output('/usr/sbin/ip','-n',CLIENT_NS,'link','set','dev','s5c1','up' if up else 'down')
    elif action=='SDN_PORT':
        output('/usr/sbin/ip','link','set','dev','sdna0','up' if up else 'down')
    else:
        raise ValueError('RESOURCE_ACTION_DENIED')
    require(resource_identity(action)==(identity,up),'RESOURCE_WRITE_UNVERIFIED')


class ResourceGuard:
    """Journal independiente del lock administrativo: el watchdog puede restaurar tras la caída del supervisor."""
    def __init__(self, directory=RESOURCE_STATE):
        self.directory=directory

    def journal(self):
        # Reutilizamos la escritura atómica y el lock privado, no el formato de solicitud administrativa.
        return AdminJournal(self.directory,None)

    def read(self, rid):
        path=self.journal().path(rid)
        trusted(path)
        require(stat.S_IMODE(path.stat().st_mode)==0o600 and path.stat().st_size<=1048576,'RESOURCE_JOURNAL_UNSAFE')
        row=json.loads(path.read_text())
        b=row['binding']
        require(row['schema']=='NETLAB360_RFC_RESOURCE_V1' and b['id']==rid and b['action'] in RESOURCE_ACTIONS
                and isinstance(b['boot'],str) and row['digest']==digest(b),'RESOURCE_JOURNAL_INVALID')
        return row

    def event(self,row,state):
        self.journal().event(row,state,'RESOURCE_GUARD')

    def active(self,rid):
        require(ID.fullmatch(rid),'INVALID_ID')
        return fixed_run('/usr/bin/systemctl','is-active','--quiet',TIMER_PREFIX+rid+'.timer',allowed=(0,3,4),timeout=5).returncode==0

    def arm(self,rid):
        trusted(INSTALL)
        output('/usr/bin/systemd-run','--unit='+TIMER_PREFIX+rid,'--on-active=120s','--timer-property=AccuracySec=1s',
               '--property=Type=oneshot','--property=TimeoutStartSec=90s','--property=Restart=on-failure','--property=RestartSec=5s',
               '/usr/bin/python3','-I','-B',str(INSTALL),'recover-resource',rid,timeout=12)
        require(self.active(rid),'RESOURCE_WATCHDOG_NOT_READY')

    def restore(self,rid):
        # Este lock no es el de AdminJournal superior; una caída libera ambos.
        with self.journal().lock():
            row=self.read(rid)
            if row['state']=='VERIFIED':
                return row
            require(row['state'] in ('PREPARED','ARMED','APPLYING','FAULT_OBSERVED','RESTORING','RESTORED','REVIEW_REQUIRED'),'RESOURCE_STATE_DENIED')
            b=row['binding']; action=b['action']; identity=b['identity']
            require(b['boot']==boot_id(),'RESOURCE_BOOT_CHANGED')
            try:
                current,up=resource_identity(action)
                require(current==identity,'RESOURCE_IDENTITY_CHANGED')
                owned=any(e['state']=='APPLYING' for e in row['events'])
                require(owned or up,'UNOWNED_RESOURCE_CHANGE')
                self.event(row,'RESTORING')
                if not up:
                    set_resource(action,identity,True)
                self.event(row,'RESTORED')
                wait_observed(action,True,identity)
                self.event(row,'VERIFIED')
            except BaseException:
                self.event(row,'REVIEW_REQUIRED')
                raise
            return row

    # El ciclo de recursos protegidos registra el estímulo bajo watchdog y restaura en finally antes de acreditar el estado final.
    def cycle(self,action,identity):
        require(action in RESOURCE_ACTIONS,'RESOURCE_ACTION_DENIED')
        trusted(self.directory,directory=True)
        rid=secrets.token_hex(16)
        with self.journal().lock():
            for path in self.directory.glob('*.json'):
                require(self.read(path.stem)['state']=='VERIFIED','RESOURCE_UNRESOLVED')
            require(not self.journal().path(rid).exists(),'ID_COLLISION')
            require(observe_resource(action,True)==identity,'RESOURCE_BASELINE_CHANGED')
            b={'id':rid,'action':action,'identity':identity,'boot':boot_id()}
            row={'schema':'NETLAB360_RFC_RESOURCE_V1','binding':b,'digest':digest(b),'events':[]}
            self.event(row,'PREPARED')
            self.arm(rid)
            self.event(row,'ARMED')
            require(self.active(rid),'RESOURCE_WATCHDOG_NOT_READY')
            self.event(row,'APPLYING')
            set_resource(action,identity,False)
        # La restauración se intenta aun si falla la observación. El timer no se cancela si no se verifica retorno.
        try:
            wait_observed(action,False,identity)
            with self.journal().lock():
                row=self.read(rid)
                require(row['state']=='APPLYING' and self.active(rid),'RESOURCE_FAULT_WINDOW_ENDED')
                require(resource_identity(action)==(identity,False),'RESOURCE_FAULT_WINDOW_ENDED')
                self.event(row,'FAULT_OBSERVED')
        finally:
            row=self.restore(rid)
        require(row['state']=='VERIFIED','RESOURCE_RESTORE_UNVERIFIED')
        if self.active(rid):
            output('/usr/bin/systemctl','stop',TIMER_PREFIX+rid+'.timer',timeout=10)
        require(not self.active(rid),'RESOURCE_TIMER_REMAINS')
        return {'restored':True,'stimulus_observed':True,'resource_id':rid,'coverage':'DIRECT_BASELINE_FAULT_RECOVERY'}


def ospf_objects():
    """Cargar únicamente el controlador OSPF cotejado, bajo sus locks históricos."""
    import importlib.util
    path=trusted(LIB/'s07-ospf-trial.py')
    require(hashlib.sha256(path.read_bytes()).hexdigest()==HASHES['s07-ospf-trial.py'],'CONTROLLER_CHANGED')
    pre=trusted(LIB/'s07-preflight.py')
    require(hashlib.sha256(pre.read_bytes()).hexdigest()==HASHES['s07-preflight.py'],'CONTROLLER_CHANGED')
    spec=importlib.util.spec_from_file_location('protected_rfc_ospf',path)
    m=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    pf=m.load_preflight()
    return m,pf,m.RealBackend(pf)


def ospf_snapshot():
    m,pf,backend=ospf_objects()
    with pf.exclusive(m.PREFSTATE/'preflight.lock'):
        return backend.snapshot()


# El ciclo OSPF conserva la línea base y verifica que el watchdog produjo la restauración antes de aceptar el ensayo.
def ospf_cycle(expected):
    m,pf,backend=ospf_objects()
    rid=secrets.token_hex(16)
    trial=m.Trial(m.STATE,rid,backend,protected=True)
    with pf.exclusive(m.PREFSTATE/'preflight.lock'):
        for path in m.STATE.glob('*/transaction.json'):
            old=m.Trial(m.STATE,path.parent.name,backend,protected=True).load()
            require(old['status'] in m.TERMINAL,'HISTORICAL_UNRESOLVED')
        require(backend.snapshot()==expected,'OSPF_BASELINE_CHANGED')
        desired={s+'/'+i:v for s,rows in pf.profile().items() for i,v in rows.items()}
        trial.request(0,desired)  # La solicitud de este candidato es administrativa, no una sesión web.
        d=trial.start('APROBAR ENSAYO '+rid)
        require(d['baseline']==expected and d['status']=='DRIFT_VERIFIED' and backend.timer_active(rid),'OSPF_STIMULUS_UNVERIFIED')
    # No mantener el lock histórico mientras el watchdog necesita restaurar.
    deadline=time.monotonic()+130
    while True:
        d=trial.load()
        if d['status']=='VERIFIED':
            require(d['final_observation']==expected and any(e['state']=='VERIFIED' and e.get('source')=='WATCHDOG' for e in d['events']),'OSPF_RESTORE_UNVERIFIED')
            if backend.timer_active(rid):
                output('/usr/bin/systemctl','stop',m.unit(rid)+'.timer',timeout=10)
            require(not backend.timer_active(rid),'OSPF_TIMER_REMAINS')
            break
        require(d['status']!='ESCALATION_REQUIRED' and time.monotonic()<deadline,'OSPF_WATCHDOG_UNCERTAIN')
        time.sleep(2)
    return {'restored':True,'stimulus_observed':True,'historical_id':rid,'coverage':'OSPF_COST_DRIFT_WATCHDOG_RETURN'}


class ControllerFailure(ValueError):
    """Registrar solo un motivo estructurado y acotado, sin stdout libre."""
    def __init__(self, name, operation, rc, reason):
        self.detail = {'controller':name, 'operation':operation, 'returncode':rc, 'reason':reason}
        super().__init__('CONTROLLER_FAILED:'+name+':'+str(rc)+':'+reason)


def failure_detail(exc):
    if isinstance(exc, ControllerFailure):
        return exc.detail
    value = str(exc)
    return {'type':type(exc).__name__, 'reason':value if re.fullmatch(r'[A-Z0-9_:-]{1,100}',value) else 'UNCLASSIFIED_FAILURE'}


def validate_sdn_recovery(row,resource,rid):
    b=row['binding']; rb=resource['binding']; events=resource['events']
    require(ID.fullmatch(rid) and rb['id']==rid and rb['action']=='SDN_PORT' and b['action']=='SDN_PORT'
            and rb['identity']==b['baseline']['resource_identity'] and rb['boot']==b['boot'], 'RECONCILIATION_RESOURCE_MISMATCH')
    require(resource['state']=='VERIFIED' and [e['state'] for e in events]==[
        'PREPARED','ARMED','APPLYING','FAULT_OBSERVED','RESTORING','RESTORED','VERIFIED'], 'RECONCILIATION_RESOURCE_UNVERIFIED')
    ticks=[e['tick'] for e in events]
    require(all(e['boot']==b['boot'] for e in events) and ticks==sorted(set(ticks))
            and row['events'][1]['tick']<ticks[0]<=ticks[-1]<row['events'][2]['tick'], 'RECONCILIATION_RESOURCE_INTERVAL')


class RealBackend:
    """Invocar solo controladores fijos, cotejados y administrados por root."""
    # Verificamos propietario, ruta y huella del controlador antes de ejecutarlo con entorno fijo; propagamos errores identificados sin declarar éxito.
    def call(self, name, *args, timeout=60):
        path = trusted(LIB/name)
        require(hashlib.sha256(path.read_bytes()).hexdigest() == HASHES[name], 'CONTROLLER_CHANGED')
        result = subprocess.run(('/usr/bin/python3', '-I', '-B', str(path), *args),
                                cwd='/', env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin', 'HOME':'/root', 'LC_ALL':'C.UTF-8'},
                                text=True, capture_output=True, timeout=timeout, check=False)
        if result.returncode:
            reason = 'UNCLASSIFIED_FAILURE'
            try:
                data = json.loads(result.stdout) if len(result.stdout) <= 262144 else None
                value = data.get('reason') if isinstance(data,dict) else None
                if isinstance(value,str) and re.fullmatch(r'[A-Z0-9_]{1,100}',value):
                    reason = value
            except ValueError:
                pass
            raise ControllerFailure(name,args[0] if args else 'UNKNOWN',result.returncode,reason)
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

    def require_no_recovery(self):
        # Comprobar también temporizadores y servicios de rescate activos, no solo el estado de red.
        rows = subprocess.run(('/usr/bin/systemctl','list-units','--state=active,activating,deactivating','--type=timer,service','--plain','--no-legend','--no-pager'),
                              text=True,capture_output=True,timeout=10,check=True).stdout
        for line in rows.splitlines():
            fields = line.split()
            if fields:
                require(not re.match(r'^(netlab360-s06-hq-|netlab360-s07-(wan-rescue-|ospf-[0-9a-f]{32}|http-rescue-)|nl360-s05-(lacp-s1-rescate-|sdn-port-a-rescate-)|netlab360-s08-rfc-guard-)',fields[0]), 'RECONCILIATION_WATCHDOG_ACTIVE')


    def reconciliation_snapshot(self):
        self.require_no_recovery()
        return self.snapshot('WAN_PRIMARY')

    def sdn_reconciliation_snapshot(self,row,resource_id):
        self.require_no_recovery()
        guard=ResourceGuard()
        with guard.journal().lock():
            r=guard.read(resource_id)
            validate_sdn_recovery(row,r,resource_id)
            require(not guard.active(resource_id),'RECONCILIATION_WATCHDOG_ACTIVE')
            r_digest=digest(r)
        baseline=self.snapshot('SDN_PORT')
        self.require_no_recovery()
        with guard.journal().lock():
            require(digest(guard.read(resource_id))==r_digest and not guard.active(resource_id),'RECONCILIATION_RESOURCE_CHANGED')
        return {'baseline':baseline,'resource_digest':r_digest}

    # La línea base rechaza transacciones sin resolver y fija la identidad del recurso correspondiente a cada acción autorizada.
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
                require(not (fields[0].startswith(('netlab360-s06-hq-', 'netlab360-s07-', 'nl360-s05-', TIMER_PREFIX))
                             and re.search(r'rescue|rescate|watchdog|trial|recover|restore|netlab360-s06-hq-|netlab360-s08-rfc-guard-',fields[0])),
                        'INTERVENTION_TIMER_ACTIVE')
        if RESOURCE_STATE.exists() or RESOURCE_STATE.is_symlink():
            trusted(RESOURCE_STATE,directory=True)
            guard=ResourceGuard()
            for path in RESOURCE_STATE.glob('*.json'):
                require(guard.read(path.stem)['state']=='VERIFIED','RESOURCE_UNRESOLVED')
        netem = self.netem_status()
        require(netem['state']=='NONE' and netem['qdisc']=='BASELINE', 'NETEM_BASELINE_DENIED')
        if action == 'WAN_PRIMARY':
            d = self.wan('check')
            require(d['target']=='HQ/s1p' and d['admin_up'] is True, 'WAN_BASELINE_DENIED')
            base['resource_identity'] = d['identity']
        elif action=='OSPF_COST':
            base['resource_identity']=ospf_snapshot()
        elif action in RESOURCE_ACTIONS:
            base['resource_identity']=observe_resource(action,True)
        else:
            require('S06_042_GUARD_AUDIT=OK_READONLY' in self.netem('audit').splitlines(), 'NETEM_AUDIT_DENIED')
            ns = Path('/run/netns/nl360-s02-h-hq-120').stat()
            base['resource_identity'] = [ns.st_dev,ns.st_ino]
        return base

    # El ciclo selecciona el ejecutor por acción y exige evidencia de estímulo y retorno, sin ampliar el alcance de cobertura declarado.
    def cycle(self, action, baseline):
        require(action in AVAILABLE, 'EXECUTOR_UNAVAILABLE')
        # El ensayo WAN requiere observar el estado administrativo down y confirmar el retorno antes de cerrar; no acredita tráfico por sí solo.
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
        if action=='OSPF_COST':
            return ospf_cycle(baseline['resource_identity'])
        if action in RESOURCE_ACTIONS:
            return ResourceGuard().cycle(action,baseline['resource_identity'])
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


def bound_confirmation(verb, rid, approved_digest):
    """Vincular la autorización CLI explícita a una única solicitud y digest."""
    import hmac
    require(verb in ('APROBAR', 'RECONCILIAR'), 'INVALID_APPROVAL_OPERATION')
    require(type(rid) is str and ID.fullmatch(rid), 'INVALID_ID')
    require(type(approved_digest) is str and re.fullmatch(r'[0-9a-f]{64}', approved_digest), 'INVALID_APPROVAL_DIGEST')
    expected = verb+' '+rid+' '+approved_digest
    return lambda phrase: hmac.compare_digest(phrase, expected)


# Despachamos exclusivamente las acciones administrativas RFC catalogadas y exigimos los identificadores y confirmaciones previstos para ejecución o conciliación.
def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='op', required=True)
    q = sub.add_parser('prepare'); q.add_argument('action',choices=ACTIONS)
    for op in ('execute','cancel','status','recover-resource','reconcile-wan','reconcile-sdn'):
        q = sub.add_parser(op); q.add_argument('id')
        if op == 'reconcile-sdn':
            q.add_argument('resource_id')
        if op in ('execute', 'reconcile-wan','reconcile-sdn'):
            q.add_argument('--digest', help='Autorización CLI explícita de root, vinculada al digest')
    args = p.parse_args()
    require(os.geteuid()==0 and Path(__file__).resolve()==INSTALL,'INSTALLED_ROOT_REQUIRED')
    trusted(INSTALL)
    trusted(STATE,directory=True)
    trusted(RESOURCE_STATE,directory=True)
    os.umask(0o077)
    journal = AdminJournal(STATE,RealBackend())
    if args.op=='recover-resource':
        row=ResourceGuard().restore(args.id)
    elif args.op=='prepare':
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
        if args.digest is not None:
            confirm = bound_confirmation('RECONCILIAR' if args.op in ('reconcile-wan','reconcile-sdn') else 'APROBAR', args.id, args.digest)
        if args.op=='reconcile-sdn':
            row=journal.reconcile_sdn(args.id,args.resource_id,confirm)
        else:
            row = journal.reconcile_wan(args.id,confirm) if args.op=='reconcile-wan' else journal.execute(args.id,confirm)
    print(json.dumps(row,ensure_ascii=False,indent=2))


if __name__=='__main__':
    try:
        main()
    except (ValueError,OSError,KeyError,TypeError,subprocess.SubprocessError) as exc:
        print('ADMIN_RFC_DENIED_OR_REVIEW='+str(exc))
        raise SystemExit(3)
