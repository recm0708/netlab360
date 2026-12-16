#!/usr/bin/env python3
"""Frontera administrativa independiente de las solicitudes NOOP.

Conservamos los seis ciclos históricos y ampliamos los recursos LAN, WAN y VLAN mediante la frontera administrativa.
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
HISTORICAL_ACTIONS = ('WAN_PRIMARY', 'OSPF_COST', 'HTTP_HA', 'LACP_MEMBER', 'SDN_PORT', 'HQ_LATENCY')
# Alcances adicionales administrativos, no incorporados al catálogo de solicitudes web.
LAN_ACTIONS = {
    'LAN_PORT_HQ': ('hq', 120, 70, 'port', 'hq-s1-icmp'),
    'LAN_PORT_S1': ('s1', 220, 71, 'port', 'hq-s1-icmp'),
    'LAN_PORT_S2': ('s2', 320, 72, 'port', 'hq-s2-icmp'),
    'LAN_SWITCH_HQ': ('hq', 120, 70, 'bridge', 's2-hq-icmp'),
    'LAN_SWITCH_S1': ('s1', 220, 71, 'bridge', 'hq-s1-icmp'),
    'LAN_SWITCH_S2': ('s2', 320, 72, 'bridge', 'hq-s2-icmp'),
}
# La pérdida de respaldo no equivale a conmutación. Una subinterfaz VLAN no apaga todo el dominio L2.
WAN_BACKUPS = {
    'WAN_BACKUP_S1': ('HQ','s1b','10.78.0.5','S1','10.78.0.6','10.71.20.20'),
    'WAN_BACKUP_S2': ('HQ','s2b','10.78.0.13','S2','10.78.0.14','10.72.20.20'),
}
VLAN_GATEWAYS = {
    'VLAN_GATEWAY_'+str(vid): (site,vid,net,offset)
    for site,base,net in (('HQ',100,70),('S1',200,71),('S2',300,72))
    for offset in (10,20,30) for vid in (base+offset,)
}
ROUTER_ACTIONS = tuple(WAN_BACKUPS) + tuple(VLAN_GATEWAYS)
# Definimos grupos cerrados de interfaces de datos. No detenemos procesos ni destruimos namespaces.
SEGMENT_PORTS = {
    110: ('HQ', ('a110',)), 120: ('HQ', ('a120','ha-hq21','ha-hq23','s5bond0')), 130: ('HQ', ('a130',)),
    210: ('S1', ('a210',)), 220: ('S1', ('a220','ha-s121','s5bond0')), 230: ('S1', ('a230',)),
    310: ('S2', ('a310',)), 320: ('S2', ('a320','s5bond0')), 330: ('S2', ('a330',)),
}
SEGMENT_ACTIONS = tuple('VLAN_SEGMENT_'+str(vid) for vid in SEGMENT_PORTS)
GROUP_ACTIONS = ('WAN_PRIMARY_S2','WAN_ISOLATE_ALL','ROUTER_ISOLATE_HQ','ROUTER_ISOLATE_S1','ROUTER_ISOLATE_S2',
                 'SITE_ISOLATE_HQ','SITE_ISOLATE_S1','SITE_ISOLATE_S2','MULTISITE_ISOLATE') + SEGMENT_ACTIONS
SERVICE_ACTIONS = ('HTTP_FRONTEND_DOWN',)
ACTIONS = HISTORICAL_ACTIONS + tuple(LAN_ACTIONS) + ROUTER_ACTIONS + GROUP_ACTIONS + SERVICE_ACTIONS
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


# La guarda solo conoce recursos fijos; no acepta rutas ni comandos del cliente.
RESOURCE_ACTIONS = ('HTTP_HA', 'LACP_MEMBER', 'SDN_PORT') + tuple(LAN_ACTIONS) + ROUTER_ACTIONS + GROUP_ACTIONS + SERVICE_ACTIONS
RESOURCE_STATE = STATE / 'resources'
HTTP_UNIT = 'netlab360-s05-ha-backend-hq.service'
HTTP_FRONT_UNIT = 'netlab360-s05-ha-frontal-hq.service'
FRONT_PROBES = frozenset(('s2-hq-tcp','s2-hq-http'))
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
def lan_targets(action):
    require(action in LAN_ACTIONS,'LAN_ACTION_DENIED')
    site,vid,net,kind,probe=LAN_ACTIONS[action]
    return site,vid,net,kind,probe,'nl360-s02-sw-'+site,('a'+str(vid) if kind=='port' else 'br0')


def lan_address(ns,dev,address):
    rows=json.loads(output(*ip_prefix(ns),'-j','-4','addr','show','dev',dev))
    require(type(rows) is list and len(rows)==1 and rows[0].get('ifname')==dev,'LAN_ADDRESS_IDENTITY')
    addresses={(a.get('local'),a.get('prefixlen')) for a in rows[0].get('addr_info',[]) if a.get('family')=='inet'}
    require(addresses=={(address,24)},'LAN_ADDRESS_MISMATCH')


def lan_identity(action):
    site,vid,net,kind,probe,sw,target=lan_targets(action)
    bridge,bridge_up=link_identity(sw,'br0')
    require(bridge['kind']=='bridge','LAN_BRIDGE_IDENTITY')
    # Verificamos las tres VLAN de acceso aun cuando la actuación se limite a un puerto.
    members={}; states={}
    for offset in (10,20,30):
        tag=vid-20+offset; host='nl360-s02-h-'+site+'-'+str(tag); port='a'+str(tag)
        peer,peer_up=link_identity(host,'eth0'); access,access_up=link_identity(sw,port)
        require(access['kind']==peer['kind']=='veth' and access['master']=='br0'
                and access['link_index']==peer['ifindex'] and peer['link_index']==access['ifindex']
                and access['namespace']!=peer['namespace'],'LAN_ACCESS_PEER_MISMATCH')
        require(peer_up,'LAN_HOST_ADMIN_DOWN')
        lan_address(host,'eth0',f'10.{net}.{offset}.{offset}')
        vlans=output('/usr/sbin/ip','netns','exec',sw,'/usr/sbin/bridge','vlan','show','dev',port)
        require(re.search(r'(?<!\d)'+str(tag)+r'(?!\d).*PVID.*Untagged',vlans,re.I),'LAN_ACCESS_VLAN_MISMATCH')
        members[port]={'access':access,'peer':peer};states[port]=access_up
    trunk,trunk_up=link_identity(sw,'tr-sw')
    require(trunk['kind']=='veth' and trunk['master']=='br0' and trunk_up,'LAN_TRUNK_IDENTITY')
    require(all(v for p,v in states.items() if p!=target),'LAN_OTHER_PORT_DOWN')
    if kind=='port': require(bridge_up,'LAN_BRIDGE_DOWN')
    return {'bridge':bridge,'trunk':trunk,'members':members},(states[target] if kind=='port' else bridge_up)


def lan_probe(ns,destination,up):
    # El fallo requiere paquetes transmitidos y cero respuestas, no un error de adquisición.
    p=fixed_run('/usr/sbin/ip','netns','exec',ns,'/usr/bin/ping','-n','-c','2','-W','1','-w','5',destination,allowed=(0,1),timeout=8)
    m=re.findall(r'^(\d+) packets transmitted, (\d+) received(?:,|$)',p.stdout,re.M)
    require(len(m)==1,'LAN_PROBE_UNAVAILABLE')
    sent,received=map(int,m[0]);require(2<=sent<=6 and received==(2 if up else 0) and p.returncode==(0 if up else 1),'LAN_PROBE_MISMATCH')


def observe_lan(action,up,identity):
    site,vid,net,kind,probe,sw,target=lan_targets(action)
    # Para una pérdida de puerto el vecino externo es una fuente independiente.
    source='nl360-s02-h-s2-320' if site=='hq' else 'nl360-s02-h-hq-120'
    srcnet=72 if site=='hq' else 70
    lan_address(source,'eth0',f'10.{srcnet}.20.20')
    inode=ns_identity(source)
    lan_probe(source,f'10.{net}.20.20',up)
    if kind=='bridge':
        # El bridge lógico afecta la LAN, no equivale a apagar el router o la sede completa.
        for offset in (10,30):
            tag=vid-20+offset; host='nl360-s02-h-'+site+'-'+str(tag)
            lan_probe(host,f'10.{net}.{offset}.1',up)
    require(ns_identity(source)==inode and lan_identity(action)==(identity,up),'LAN_OBSERVATION_IDENTITY_CHANGED')


def lan_alert_rows(action):
    # Leemos la fuente Prometheus local sin proxy, ni credenciales, ni destinos del cliente.
    from urllib.request import build_opener,ProxyHandler
    probe=lan_targets(action)[4]
    opener=build_opener(ProxyHandler({}))
    with opener.open('http://127.0.0.1:9091/api/v1/alerts',timeout=4) as reply:
        raw=reply.read(1048577)
    require(len(raw)<=1048576,'LAN_ALERT_SIZE')
    data=json.loads(raw)
    rows=data.get('data',{}).get('alerts')
    require(data.get('status')=='success' and not data.get('warnings') and isinstance(rows,list),'LAN_ALERT_SOURCE_INVALID')
    result=[]
    for row in rows:
        labels=row.get('labels',{})
        if (labels.get('alertname')=='NETLAB360S08ProbeFailed' and labels.get('phase')=='s08'
                and labels.get('laboratory')=='netlab360-lab' and labels.get('probe_id')==probe
                and 'synthetic' not in labels):
            require(row.get('state') in ('pending','firing'),'LAN_ALERT_STATE_INVALID')
            result.append(row)
    return result


def wait_lan_alert(action,rid,guard,identity):
    # Nunca sustituimos una alerta real por un aviso generado al pulsar el ejecutor.
    deadline=time.monotonic()+55
    while time.monotonic()<deadline:
        require(guard.active(rid) and lan_identity(action)==(identity,False),'LAN_FAULT_WINDOW_ENDED')
        rows=lan_alert_rows(action)
        if any(r['state']=='firing' for r in rows):
            return
        time.sleep(2)
    raise ValueError('LAN_REAL_ALERT_NOT_OBSERVED')


def router_plan(action):
    """Seleccionar exclusivamente los extremos y las subinterfaces fijas del IPAM."""
    if action in WAN_BACKUPS:
        site,dev,addr,peer,peeraddr,dst=WAN_BACKUPS[action]
        return {'site':site,'dev':dev,'address':addr,'prefix':30,'kind':'veth',
                'peer':peer,'peeraddr':peeraddr,'destination':dst}
    require(action in VLAN_GATEWAYS,'ROUTER_ACTION_DENIED')
    site,vid,net,offset=VLAN_GATEWAYS[action]
    return {'site':site,'dev':'trunk0.'+str(vid),'address':f'10.{net}.{offset}.1',
            'prefix':24,'kind':'vlan','vid':vid,'net':net,'offset':offset}


def protected_router_context():
    """Reutilizar el preflight de root cuya huella ya está fijada, sin importar código del operador."""
    import importlib.util
    p=trusted(LIB/'s07-preflight.py')
    require(hashlib.sha256(p.read_bytes()).hexdigest()==HASHES[p.name],'CONTROLLER_CHANGED')
    spec=importlib.util.spec_from_file_location('protected_router_resource_preflight',p)
    pf=importlib.util.module_from_spec(spec); spec.loader.exec_module(pf)
    ids=pf.read_pin(pf.STATE/'router-pin.json')
    require(set(ids)=={'HQ','S1','S2'},'ROUTER_PIN_CATALOG')
    return pf,ids


def pinned_router(pf,ids,site):
    """Vincular contenedor, proceso y namespace aislado al inventario protegido."""
    require(site in ('HQ','S1','S2'),'ROUTER_SITE_DENIED')
    row=pf.inspect(site)
    require(row['id']==ids[site] and type(row['pid']) is int and row['pid']>1,'ROUTER_PIN_MISMATCH')
    path=Path('/proc',str(row['pid']),'ns/net'); st=path.stat()
    host=Path('/proc/self/ns/net').stat()
    require((st.st_dev,st.st_ino)!=(host.st_dev,host.st_ino),'HOST_NAMESPACE_DENIED')
    tick=Path('/proc',str(row['pid']),'stat').read_text().rsplit(')',1)[1].split()[19]
    require(pf.inspect(site)==row,'ROUTER_PROCESS_CHANGED')
    return {**row,'namespace':[st.st_dev,st.st_ino],'start_ticks':tick,'boot':boot_id()}


def router_ip(pf,ids,site,identity,*argv):
    """Entrar mediante descriptor del namespace cotejado, nunca por un destino suministrado por web."""
    require(pinned_router(pf,ids,site)==identity,'ROUTER_PROCESS_CHANGED')
    # Solo estas funciones internas construyen argv; nunca aceptamos una orden externa.
    path=Path('/proc',str(identity['pid']),'ns/net')
    fd=os.open(path,os.O_RDONLY|os.O_CLOEXEC)
    try:
        # El descriptor mantiene la identidad incluso ante reutilización del PID.
        st=os.fstat(fd); host=Path('/proc/self/ns/net').stat()
        require([st.st_dev,st.st_ino]==identity['namespace'] and (st.st_dev,st.st_ino)!=(host.st_dev,host.st_ino),'ROUTER_NAMESPACE_CHANGED')
        require(pinned_router(pf,ids,site)==identity,'ROUTER_PROCESS_CHANGED')
        cmd=('/usr/bin/nsenter','--net=/proc/self/fd/'+str(fd),'/usr/sbin/ip',*argv)
        p=subprocess.run(cmd,pass_fds=(fd,),cwd='/',env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C'},
                         text=True,capture_output=True,timeout=8,check=False)
        require(p.returncode==0 and len(p.stdout)<=262144,'ROUTER_IP_COMMAND_FAILED')
        require(pinned_router(pf,ids,site)==identity,'ROUTER_PROCESS_CHANGED')
        return p.stdout
    finally:
        os.close(fd)


def router_link(pf,ids,site,router,dev,address=None,prefix=None):
    """Cotejar identidad L2 y dirección, independientemente de la bandera administrativa."""
    rows=json.loads(router_ip(pf,ids,site,router,'-j','-d','link','show','dev',dev))
    require(type(rows) is list and len(rows)==1,'ROUTER_LINK_NOT_UNIQUE')
    row=rows[0]; info=row.get('linkinfo',{})
    require(row.get('ifname','').split('@')[0]==dev and type(row.get('ifindex')) is int and row['ifindex']>0
            and re.fullmatch(r'[0-9a-f]{2}(?::[0-9a-f]{2}){5}',row.get('address',''))
            and isinstance(row.get('flags'),list),'ROUTER_LINK_INVALID')
    if address is not None:
        ar=json.loads(router_ip(pf,ids,site,router,'-j','-4','addr','show','dev',dev))
        require(type(ar) is list and len(ar)==1 and ar[0].get('ifindex')==row['ifindex'],'ROUTER_ADDRESS_IDENTITY')
        require({(a.get('local'),a.get('prefixlen')) for a in ar[0].get('addr_info',[]) if a.get('family')=='inet'}=={(address,prefix)},'ROUTER_ADDRESS_MISMATCH')
    return {'device':dev,'ifindex':row['ifindex'],'link_index':row.get('link_index'),
            'address':row['address'],'kind':info.get('info_kind'),'vid':info.get('info_data',{}).get('id'),
            'link':row.get('link')},'UP' in row['flags']


def router_resource_identity(action):
    """Comprobar el recurso, su par y los elementos que deben permanecer disponibles."""
    plan=router_plan(action); pf,ids=protected_router_context(); site=plan['site']
    router=pinned_router(pf,ids,site)
    target,up=router_link(pf,ids,site,router,plan['dev'],plan['address'],plan['prefix'])
    require(target['kind']==plan['kind'],'ROUTER_LINK_KIND')
    result={'router':router,'target':target}
    if action in WAN_BACKUPS:
        # El otro extremo y el principal deben conservar sus identidades y estado administrativo.
        peer=pinned_router(pf,ids,plan['peer'])
        other,other_up=router_link(pf,ids,plan['peer'],peer,plan['dev'],plan['peeraddr'],30)
        require(other_up and other['kind']=='veth' and other['link_index']==target['ifindex']
                and target['link_index']==other['ifindex'] and peer['namespace']!=router['namespace'],'WAN_BACKUP_PEER_IDENTITY')
        primary=plan['dev'][:-1]+'p'
        primary_rows={}
        for s,r in ((site,router),(plan['peer'],peer)):
            _,local,_=pf.LINKS[s][primary]
            primary_rows[s],primary_up=router_link(pf,ids,s,r,primary,local,30)
            require(primary_up and primary_rows[s]['kind']=='veth','WAN_PRIMARY_NOT_UP')
        require(primary_rows[site]['link_index']==primary_rows[plan['peer']]['ifindex'] and primary_rows[plan['peer']]['link_index']==primary_rows[site]['ifindex'],'WAN_PRIMARY_PEER_IDENTITY')
        result.update(peer=peer,peer_link=other,primary=primary_rows)
    else:
        require(target['vid']==plan['vid'],'ROUTER_VLAN_TAG')
        parent,parent_up=router_link(pf,ids,site,router,'trunk0')
        # iproute2 puede proyectar el padre por nombre o por índice dentro del mismo namespace.
        require(parent_up and parent['kind']=='veth' and
                (target['link_index']==parent['ifindex'] or (target['link']==parent['device'] and target['link_index'] is None)),
                'ROUTER_VLAN_PARENT')
        lan,lan_up=lan_identity('LAN_PORT_'+site)
        require(lan_up and lan['trunk']['link_index']==parent['ifindex'] and parent['link_index']==lan['trunk']['ifindex'],'ROUTER_VLAN_TRUNK_PEER')
        result.update(parent=parent,lan=lan)
    require(pinned_router(pf,ids,site)==router,'ROUTER_PROCESS_CHANGED')
    return result,up


def observe_router_resource(action,up,identity):
    """Medir continuidad del principal o acceso a la puerta de enlace; no confundir estado con servicio."""
    plan=router_plan(action); site=plan['site']; pf,ids=protected_router_context()
    if action in WAN_BACKUPS:
        for source,peer,router in ((site,plan['peer'],identity['router']),(plan['peer'],site,identity['peer'])):
            raw=router_ip(pf,ids,source,router,'-j','-4','route','get',pf.LOOPS[peer])
            route=pf.parse_route(source,peer,raw)
            require(route is not None and route.get('selection')=='PRIMARY','WAN_PRIMARY_ROUTE_LOST')
        source='nl360-s02-h-hq-120'; inode=ns_identity(source)
        lan_address(source,'eth0','10.70.20.20')
        lan_probe(source,plan['destination'],True)
        require(ns_identity(source)==inode,'WAN_PROBE_SOURCE_CHANGED')
    else:
        host='nl360-s02-h-'+site.lower()+'-'+str(plan['vid']); inode=ns_identity(host)
        lan_address(host,'eth0',f"10.{plan['net']}.{plan['offset']}.{plan['offset']}")
        lan_probe(host,plan['address'],up)
        require(ns_identity(host)==inode,'VLAN_PROBE_SOURCE_CHANGED')
    # Tras volver a UP, exigimos adyacencias y selección FIB completas, no solo el flag del enlace.
    if up:
        baseline=pf.observe(ids)
        require(baseline['configuration_status']=='MET','ROUTER_BASELINE_NOT_RESTORED')
    require(router_resource_identity(action)==(identity,up),'ROUTER_RESOURCE_CHANGED')


def router_alert_selector(action):
    plan=router_plan(action)
    if action in WAN_BACKUPS:
        return {'alertname':'NETLAB360S04WANAdminDown','phase':'s04','site':plan['site'],'interface':plan['dev']}
    return {'alertname':'NETLAB360S04VLANAdminDown','phase':'s04','site':plan['site'],'vlan':str(plan['vid'])}


def router_alert_rows(action):
    """Consultar la alerta operacional específica, sin aceptar alertas sintéticas o de otra interfaz."""
    from urllib.request import build_opener,ProxyHandler
    wanted=router_alert_selector(action)
    with build_opener(ProxyHandler({})).open('http://127.0.0.1:9091/api/v1/alerts',timeout=4) as response:
        raw=response.read(1048577)
    require(len(raw)<=1048576,'ROUTER_ALERT_SIZE')
    d=json.loads(raw); rows=d.get('data',{}).get('alerts')
    require(d.get('status')=='success' and not d.get('warnings') and type(rows) is list and len(rows)<=1000,'ROUTER_ALERT_SOURCE_INVALID')
    result=[]
    # Se comprueba identidad y fecha de la alerta adquirida, sin fabricar transiciones.
    from datetime import datetime
    for row in rows:
        labels=row.get('labels',{})
        if all(labels.get(k)==v for k,v in wanted.items()) and 'synthetic' not in labels:
            require(row.get('state') in ('pending','firing'),'ROUTER_ALERT_STATE_INVALID')
            stamp=datetime.fromisoformat(row['activeAt'].replace('Z','+00:00'))
            require(stamp.tzinfo is not None and stamp.timestamp()<=time.time()+5,'ROUTER_ALERT_TIME_INVALID')
            result.append(row)
    return result


def wait_router_alert(action,rid,guard,identity):
    """Esperar una activación nueva mientras el watchdog y la identidad continúen vigentes."""
    from datetime import datetime
    deadline=time.monotonic()+45; began=time.time()
    while time.monotonic()<deadline:
        require(guard.active(rid) and router_resource_identity(action)==(identity,False),'ROUTER_FAULT_WINDOW_ENDED')
        for row in router_alert_rows(action):
            stamp=datetime.fromisoformat(row['activeAt'].replace('Z','+00:00')).timestamp()
            if row['state']=='firing' and began-55<=stamp<=time.time()+5:
                return
        time.sleep(2)
    raise ValueError('ROUTER_REAL_ALERT_NOT_OBSERVED')


def restore_target_state(action,identity):
    """Durante el retorno no condicionamos el levantamiento a recursos ajenos al estímulo."""
    if action in ROUTER_ACTIONS:
        plan=router_plan(action); pf,ids=protected_router_context(); site=plan['site']
        router=pinned_router(pf,ids,site)
        target,up=router_link(pf,ids,site,router,plan['dev'],plan['address'],plan['prefix'])
        require(router==identity['router'] and target==identity['target'],'RESTORE_TARGET_IDENTITY_CHANGED')
        return up
    require(action in LAN_ACTIONS,'RESTORE_TARGET_ACTION_DENIED')
    *_,sw,target=lan_targets(action)
    expected=identity['bridge'] if target=='br0' else identity['members'][target]['access']
    current,up=link_identity(sw,target)
    require(current==expected,'RESTORE_TARGET_IDENTITY_CHANGED')
    return up


def restore_fixed_target(action,identity):
    """Levantar solo el objetivo vinculado, aun cuando otra precondición se haya degradado."""
    if restore_target_state(action,identity):
        return
    # Restauramos el recurso mediante su identidad protegida y comprobamos que
    # el namespace corresponde al destino original.
    if action in ROUTER_ACTIONS:
        plan=router_plan(action); pf,ids=protected_router_context()
        with pf.exclusive(pf.STATE/'preflight.lock'):
            if not restore_target_state(action,identity):
                router_ip(pf,ids,plan['site'],identity['router'],'link','set','dev',plan['dev'],'up')
    else:
        *_,sw,target=lan_targets(action)
        expected=identity['bridge'] if target=='br0' else identity['members'][target]['access']
        # Fijamos el namespace por descriptor para que el retorno no actúe sobre un nombre reutilizado.
        fd=os.open(Path('/run/netns')/sw,os.O_RDONLY|os.O_CLOEXEC|os.O_NOFOLLOW)
        try:
            st=os.fstat(fd); host=Path('/proc/self/ns/net').stat()
            require([st.st_dev,st.st_ino]==expected['namespace'] and (st.st_dev,st.st_ino)!=(host.st_dev,host.st_ino),'RESTORE_NAMESPACE_CHANGED')
            if not restore_target_state(action,identity):
                result=subprocess.run(('/usr/bin/nsenter','--net=/proc/self/fd/'+str(fd),'/usr/sbin/ip','link','set','dev',target,'up'),
                                      pass_fds=(fd,),cwd='/',env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C'},
                                      capture_output=True,text=True,timeout=8,check=False)
                require(result.returncode==0,'RESTORE_LINK_FAILED')
        finally:
            os.close(fd)
    require(restore_target_state(action,identity),'RESTORE_TARGET_NOT_UP')


def set_router_resource(action,identity,up):
    """Revalidar la vinculación antes de cambiar únicamente el recurso seleccionado."""
    plan=router_plan(action); pf,ids=protected_router_context()
    # Compartimos la exclusión histórica en el instante de mutación; el journal administrativo cubre el ciclo.
    with pf.exclusive(pf.STATE/'preflight.lock'):
        current,actual=router_resource_identity(action)
        require(current==identity,'RESOURCE_IDENTITY_CHANGED')
        if actual is not up:
            router_ip(pf,ids,plan['site'],identity['router'],'link','set','dev',plan['dev'],'up' if up else 'down')
        require(router_resource_identity(action)==(identity,up),'ROUTER_WRITE_UNVERIFIED')


# Definimos identidades y operaciones agrupadas sin aceptar nombres, comandos ni destinos del solicitante.
GROUP_WAN = {
    'HQ': ('s1p','s1b','s2p','s2b'), 'S1': ('s1p','s1b'), 'S2': ('s2p','s2b'),
}
GROUP_NET = {'HQ':(70,120),'S1':(71,220),'S2':(72,320)}


def group_plan(action):
    """Derivamos exclusivamente miembros ordenados de la matriz de aislamiento autorizada."""
    require(action in GROUP_ACTIONS,'GROUP_ACTION_DENIED')
    if action in SEGMENT_ACTIONS:
        vid=int(action.rsplit('_',1)[1]);site,ports=SEGMENT_PORTS[vid]
        return (site+'/trunk0.'+str(vid),)+tuple(site+'/'+dev for dev in ports)
    if action=='WAN_PRIMARY_S2':
        return ('HQ/s2p',)
    if action=='WAN_ISOLATE_ALL':
        return tuple('HQ/'+dev for dev in GROUP_WAN['HQ'])
    if action=='MULTISITE_ISOLATE':
        return tuple('HQ/'+dev for dev in GROUP_WAN['HQ'])+('HQ/br0','S1/br0','S2/br0')
    site=action.rsplit('_',1)[1]
    return tuple(site+'/'+dev for dev in GROUP_WAN[site])+(site+('/trunk0' if action.startswith('ROUTER_') else '/br0'),)


def segment_inventory(site,rows):
    """Contrastamos toda la membresía VLAN de una sede, rechazando puertos compartidos o no inventariados."""
    expected={'br0':{1:True},'tr-sw':{vid:False for vid,(s,_) in SEGMENT_PORTS.items() if s==site}}
    for vid,(s,ports) in SEGMENT_PORTS.items():
        if s==site:
            for port in ports: expected[port]={vid:True}
    require(site in GROUP_NET and type(rows) is list,'SEGMENT_INVENTORY_INVALID')
    actual={}
    # Validamos PVID y salida sin etiqueta, no solo el número de VLAN; el troncal permanece etiquetado.
    for row in rows:
        dev=row.get('ifname');vlans=row.get('vlans')
        require(dev in expected and dev not in actual and type(vlans) is list,'SEGMENT_MEMBER_UNEXPECTED')
        actual[dev]={}
        for item in vlans:
            vid=item.get('vlan');flags=item.get('flags',[])
            require(type(vid) is int and vid not in actual[dev] and type(flags) is list,'SEGMENT_TAG_INVALID')
            require(set(flags) in (set(),{'PVID','Egress Untagged'}),'SEGMENT_FLAGS_INVALID')
            actual[dev][vid]=bool(flags)
    require(actual==expected,'SEGMENT_MEMBERSHIP_CHANGED')
    return actual


def segment_switch_port(site,dev):
    return any(s==site and dev in ports for s,ports in SEGMENT_PORTS.values())


def segment_gateway(site,dev):
    return any(s==site and dev=='trunk0.'+str(vid) for vid,(s,_) in SEGMENT_PORTS.items())


def segment_gateway_target(pf,ids,site,dev):
    """Vinculamos la subinterfaz al router fijado, su IPAM y la etiqueta VLAN exacta."""
    require(segment_gateway(site,dev),'SEGMENT_GATEWAY_DENIED')
    vid=int(dev.split('.')[1]);plan=router_plan('VLAN_GATEWAY_'+str(vid))
    router=pinned_router(pf,ids,site)
    target,up=router_link(pf,ids,site,router,dev,plan['address'],plan['prefix'])
    require(target['kind']=='vlan' and target['vid']==vid,'SEGMENT_GATEWAY_IDENTITY')
    return {'router':router,'target':target},up


def segment_member(pf,ids,site,dev):
    """Identificamos únicamente miembros dedicados; nunca apagamos el trunk compartido."""
    sw='nl360-s02-sw-'+site.lower()
    if segment_switch_port(site,dev):
        target,up=link_identity(sw,dev)
        require(target['master']=='br0' and target['kind']==('bond' if dev=='s5bond0' else 'veth'),'SEGMENT_PORT_IDENTITY')
        return {'switch':target},up
    ident,up=segment_gateway_target(pf,ids,site,dev)
    parent,parent_up=router_link(pf,ids,site,ident['router'],'trunk0');trunk,trunk_up=link_identity(sw,'tr-sw')
    target=ident['target']
    require(parent_up and trunk_up and parent['kind']==trunk['kind']=='veth' and trunk['master']=='br0'
            and parent['link_index']==trunk['ifindex'] and trunk['link_index']==parent['ifindex']
            and (target['link_index']==parent['ifindex'] or (target['link']==parent['device'] and target['link_index'] is None)), 'SEGMENT_TRUNK_IDENTITY')
    return ident,up


def segment_switch_write(pf,ids,key,expected,up):
    """Fijamos el namespace por descriptor y verificamos la identidad inmediatamente antes de modificar el puerto."""
    site,dev=key.split('/');require(segment_switch_port(site,dev),'SEGMENT_PORT_DENIED')
    sw='nl360-s02-sw-'+site.lower()
    fd=os.open(Path('/run/netns')/sw,os.O_RDONLY|os.O_CLOEXEC|os.O_NOFOLLOW)
    try:
        st=os.fstat(fd);host=Path('/proc/self/ns/net').stat()
        require([st.st_dev,st.st_ino]==expected['switch']['namespace'] and (st.st_dev,st.st_ino)!=(host.st_dev,host.st_ino),'SEGMENT_NAMESPACE_CHANGED')
        if group_target(pf,ids,key,expected) is not up:
            p=subprocess.run(('/usr/bin/nsenter','--net=/proc/self/fd/'+str(fd),'/usr/sbin/ip','link','set','dev',dev,'up' if up else 'down'),
                             pass_fds=(fd,),cwd='/',env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C'},capture_output=True,text=True,timeout=8,check=False)
            require(p.returncode==0,'SEGMENT_PORT_WRITE_FAILED')
    finally:
        os.close(fd)
    require(group_target(pf,ids,key,expected) is up,'SEGMENT_PORT_WRITE_UNVERIFIED')


def group_member(pf,ids,key):
    """Cotejamos el objetivo fijo y el par veth; no incluimos flags variables en la identidad."""
    site,dev=key.split('/')
    if segment_switch_port(site,dev) or segment_gateway(site,dev):
        return segment_member(pf,ids,site,dev)
    require(site in GROUP_WAN and dev in GROUP_WAN[site]+('trunk0','br0'),'GROUP_MEMBER_DENIED')
    if dev=='br0':
        identity,up=lan_identity('LAN_SWITCH_'+site)
        return {'lan':identity},up
    router=pinned_router(pf,ids,site)
    # La identidad del troncal se vincula al puerto del switch y a la misma instancia de router.
    if dev=='trunk0':
        target,up=router_link(pf,ids,site,router,dev)
        lan,_=lan_identity('LAN_SWITCH_'+site)
        peer=lan['trunk']
        require(target['kind']==peer['kind']=='veth' and target['link_index']==peer['ifindex'] and peer['link_index']==target['ifindex'],'GROUP_TRUNK_PEER')
        return {'router':router,'target':target,'peer':peer},up
    peer,local,remote=pf.LINKS[site][dev]
    other=pinned_router(pf,ids,peer)
    target,up=router_link(pf,ids,site,router,dev,local,30)
    opposite,peer_up=router_link(pf,ids,peer,other,dev,remote,30)
    require(target['kind']==opposite['kind']=='veth' and peer_up and target['link_index']==opposite['ifindex'] and opposite['link_index']==target['ifindex'],'GROUP_WAN_PEER')
    require(router['namespace']!=other['namespace'],'GROUP_WAN_NAMESPACE')
    return {'router':router,'target':target,'peer_router':other,'peer':opposite},up


def group_identity(action):
    """Solo proyectamos estado uniforme; la recuperación trata miembros parciales por separado."""
    pf,ids=protected_router_context()
    identity={}; states=[]
    if action in SEGMENT_ACTIONS:
        vid=int(action.rsplit('_',1)[1]);site,_=SEGMENT_PORTS[vid];sw='nl360-s02-sw-'+site.lower()
        require(link_identity(sw,'br0')[1],'SEGMENT_BRIDGE_DOWN')
        segment_inventory(site,json.loads(output('/usr/sbin/ip','netns','exec',sw,'/usr/sbin/bridge','-j','vlan','show')))
    for key in group_plan(action):
        identity[key],up=group_member(pf,ids,key); states.append(up)
    require(states and (all(states) or not any(states)),'GROUP_PARTIAL_STATE')
    return identity,all(states)


def group_target(pf,ids,key,expected):
    """Verificamos solo el objetivo de recuperación, sin depender de vecinos o recursos ajenos."""
    site,dev=key.split('/')
    if segment_switch_port(site,dev):
        target,up=link_identity('nl360-s02-sw-'+site.lower(),dev)
        require({'switch':target}==expected,'SEGMENT_RESTORE_PORT_CHANGED');return up
    if segment_gateway(site,dev):
        target,up=segment_gateway_target(pf,ids,site,dev)
        require(target==expected,'SEGMENT_RESTORE_GATEWAY_CHANGED');return up
    if dev=='br0':
        return restore_target_state('LAN_SWITCH_'+site,expected['lan'])
    router=pinned_router(pf,ids,site)
    require(router==expected['router'],'GROUP_RESTORE_ROUTER_CHANGED')
    args=() if dev=='trunk0' else (pf.LINKS[site][dev][1],30)
    target,up=router_link(pf,ids,site,router,dev,*args)
    require(target==expected['target'],'GROUP_RESTORE_TARGET_CHANGED')
    return up


def group_write(key,expected,up):
    """Escribimos un miembro fijo con namespace fijado por descriptor y postcondición local."""
    pf,ids=protected_router_context();site,dev=key.split('/')
    if segment_switch_port(site,dev):
        segment_switch_write(pf,ids,key,expected,up);return
    # Distinguimos la intervención del bridge de las acciones sobre interfaces
    # del router y conservamos la identidad del namespace.
    if dev=='br0':
        action='LAN_SWITCH_'+site
        if up:
            restore_fixed_target(action,expected['lan']);return
        require(group_target(pf,ids,key,expected),'GROUP_MEMBER_ALREADY_DOWN')
        *_,sw,target=lan_targets(action)
        fd=os.open(Path('/run/netns')/sw,os.O_RDONLY|os.O_CLOEXEC|os.O_NOFOLLOW)
        try:
            # Conservamos el descriptor del switch y cotejamos el recurso inmediatamente antes de actuar.
            st=os.fstat(fd);host=Path('/proc/self/ns/net').stat()
            require([st.st_dev,st.st_ino]==expected['lan']['bridge']['namespace'] and (st.st_dev,st.st_ino)!=(host.st_dev,host.st_ino),'GROUP_SWITCH_NAMESPACE')
            require(group_target(pf,ids,key,expected),'GROUP_MEMBER_ALREADY_DOWN')
            p=subprocess.run(('/usr/bin/nsenter','--net=/proc/self/fd/'+str(fd),'/usr/sbin/ip','link','set','dev',target,'down'),pass_fds=(fd,),cwd='/',env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C'},capture_output=True,text=True,timeout=8,check=False)
            require(p.returncode==0,'GROUP_SWITCH_WRITE_FAILED')
        finally:
            os.close(fd)
    else:
        # Compartimos la exclusión histórica al entrar en el router; nunca bloqueamos durante las esperas de alerta.
        with pf.exclusive(pf.STATE/'preflight.lock'):
            if group_target(pf,ids,key,expected) is not up:
                router_ip(pf,ids,site,expected['router'],'link','set','dev',dev,'up' if up else 'down')
    require(group_target(pf,ids,key,expected) is up,'GROUP_MEMBER_WRITE_UNVERIFIED')


def group_apply(action,identity,rid,guard,row):
    """Persistimos la intención individual antes de cada cambio, bajo el watchdog ya armado."""
    keys=group_plan(action);require(set(identity)==set(keys),'GROUP_IDENTITY_CATALOG')
    require(group_identity(action)==(identity,True),'GROUP_BASELINE_CHANGED')
    row['group_attempted']=[];row['group_started']=time.time()
    guard.journal().save(row)
    for key in keys:
        # El watchdog debe permanecer activo antes y después de registrar el intento de cada miembro.
        require(guard.active(rid),'GROUP_WATCHDOG_NOT_READY')
        pf,ids=protected_router_context()
        require(group_target(pf,ids,key,identity[key]),'GROUP_MEMBER_ALREADY_DOWN')
        row['group_attempted'].append(key);guard.journal().save(row)
        require(guard.active(rid),'GROUP_WATCHDOG_NOT_READY')
        group_write(key,identity[key],False)
    require(group_identity(action)==(identity,False),'GROUP_STIMULUS_UNVERIFIED')


def group_restore(action,identity,row,owned):
    """Intentamos retornar todos los miembros propios aunque otro miembro ya no coincida."""
    keys=group_plan(action);attempted=row.get('group_attempted',[])
    require(set(identity)==set(keys) and type(attempted) is list and attempted==list(keys[:len(attempted)]),'GROUP_JOURNAL_INVALID')
    require(owned or not attempted,'GROUP_UNOWNED_ATTEMPT')
    failures=[]
    # Restauramos en orden inverso; una identidad reemplazada no impide intentar los otros objetivos propios.
    for key in reversed(keys):
        try:
            pf,ids=protected_router_context()
            if not group_target(pf,ids,key,identity[key]):
                require(key in attempted and owned,'GROUP_UNOWNED_MEMBER_DOWN')
                group_write(key,identity[key],True)
            require(group_target(pf,ids,key,identity[key]),'GROUP_MEMBER_NOT_RESTORED')
        except Exception:
            failures.append(key)
    require(not failures,'GROUP_RETURN_INCOMPLETE')


def segment_probes(action,up,identity):
    """Medimos el acceso remoto al cliente afectado y la continuidad de las otras dos VLAN locales."""
    vid=int(action.rsplit('_',1)[1]);site,_=SEGMENT_PORTS[vid];net,service=GROUP_NET[site];offset=vid-service+20
    source='S2' if site=='HQ' else 'HQ';sn,sv=GROUP_NET[source]
    ns='nl360-s02-h-'+source.lower()+'-'+str(sv);inode=ns_identity(ns)
    lan_address(ns,'eth0',f'10.{sn}.20.20')
    lan_probe(ns,f'10.{net}.{offset}.{offset}',up)
    require(ns_identity(ns)==inode,'SEGMENT_PROBE_SOURCE_CHANGED')
    # Las otras VLAN conservan su acceso local; tras la restauración probamos también la puerta de enlace afectada.
    for off in (10,20,30):
        if off==offset and not up:continue
        host='nl360-s02-h-'+site.lower()+'-'+str(service-20+off);inode=ns_identity(host)
        lan_address(host,'eth0',f'10.{net}.{off}.{off}');lan_probe(host,f'10.{net}.{off}.1',True)
        require(ns_identity(host)==inode,'SEGMENT_PROBE_SOURCE_CHANGED')
    if up:
        pf,ids=protected_router_context()
        require(pf.observe(ids)['configuration_status']=='MET','SEGMENT_OSPF_RETURN_UNVERIFIED')
    require(group_identity(action)==(identity,up),'SEGMENT_OBSERVATION_CHANGED')


def group_probes(action,up,identity):
    """Medimos con ICMP fijo; distinguimos continuidad, aislamiento WAN y acceso a las VLAN."""
    if action in SEGMENT_ACTIONS:
        segment_probes(action,up,identity);return
    pf,ids=protected_router_context()
    if action=='WAN_PRIMARY_S2':
        for site,peer in (('HQ','S2'),('S2','HQ')):
            router=pinned_router(pf,ids,site)
            route=pf.parse_route(site,peer,router_ip(pf,ids,site,router,'-j','-4','route','get',pf.LOOPS[peer]))
            require(route is not None and route.get('selection')==('PRIMARY' if up else 'BACKUP'),'GROUP_FIB_SELECTION')
        pairs=(('HQ','S2'),)
    elif action in ('WAN_ISOLATE_ALL','MULTISITE_ISOLATE') or action.endswith('_HQ'):
        pairs=(('S2','HQ'),('HQ','S1'))
    else:
        pairs=(('HQ',action.rsplit('_',1)[1]),)
    for source,dest in pairs:
        sn,sv=GROUP_NET[source];dn,_=GROUP_NET[dest]
        ns='nl360-s02-h-'+source.lower()+'-'+str(sv);inode=ns_identity(ns)
        lan_address(ns,'eth0',f'10.{sn}.20.20')
        lan_probe(ns,f'10.{dn}.20.20',up or action=='WAN_PRIMARY_S2')
        require(ns_identity(ns)==inode,'GROUP_PROBE_SOURCE_CHANGED')
    # Para router o sede aislados verificamos las tres puertas de enlace del área; para toda la WAN/LAN verificamos cada sede.
    sites=tuple(GROUP_NET) if action=='MULTISITE_ISOLATE' else (action.rsplit('_',1)[1],) if action.startswith(('ROUTER_','SITE_')) else ()
    for site in sites:
        net,vid=GROUP_NET[site]
        for offset in (10,20,30):
            ns='nl360-s02-h-'+site.lower()+'-'+str(vid-20+offset);inode=ns_identity(ns)
            lan_address(ns,'eth0',f'10.{net}.{offset}.{offset}')
            lan_probe(ns,f'10.{net}.{offset}.1',up)
            require(ns_identity(ns)==inode,'GROUP_PROBE_SOURCE_CHANGED')
    if up:
        require(pf.observe(ids)['configuration_status']=='MET','GROUP_OSPF_RETURN_UNVERIFIED')
    require(group_identity(action)==(identity,up),'GROUP_OBSERVATION_CHANGED')


def group_alert_selectors(action):
    """Seleccionamos la regla exacta de la WAN o de la puerta de enlace que forma parte del segmento."""
    if action in SEGMENT_ACTIONS:
        vid=int(action.rsplit('_',1)[1]);site,_=SEGMENT_PORTS[vid]
        return {site+'/trunk0.'+str(vid): {'alertname':'NETLAB360S04VLANAdminDown','phase':'s04','site':site,'vlan':str(vid)}}
    return {key:{'alertname':'NETLAB360S04WANAdminDown','phase':'s04','site':key.split('/')[0],'interface':key.split('/')[1]}
            for key in group_plan(action) if key.split('/')[1] in GROUP_WAN[key.split('/')[0]]}


def group_alert_rows(action):
    """Consultamos una sola fuente real y exigimos la regla WAN exacta de cada miembro esperado."""
    from urllib.request import build_opener,ProxyHandler
    from datetime import datetime
    keys=set(group_alert_selectors(action))
    with build_opener(ProxyHandler({})).open('http://127.0.0.1:9091/api/v1/alerts',timeout=4) as response:
        raw=response.read(1048577)
    require(len(raw)<=1048576,'GROUP_ALERT_SIZE')
    data=json.loads(raw);rows=data.get('data',{}).get('alerts')
    require(data.get('status')=='success' and not data.get('warnings') and type(rows) is list and len(rows)<=1000,'GROUP_ALERT_SOURCE')
    found={}
    for row in rows:
        labels=row.get('labels',{})
        matches=[k for k,selector in group_alert_selectors(action).items() if all(labels.get(a)==b for a,b in selector.items())]
        if matches and 'synthetic' not in labels:
            require(len(matches)==1,'GROUP_ALERT_AMBIGUOUS');key=matches[0]
            stamp=datetime.fromisoformat(row['activeAt'].replace('Z','+00:00'))
            require(stamp.tzinfo is not None and stamp.timestamp()<=time.time()+5 and row.get('state') in ('pending','firing') and key not in found,'GROUP_ALERT_INVALID')
            found[key]=(row['state'],stamp.timestamp())
    return found


def wait_group_alert(action,rid,guard,identity,row):
    """Exigimos una activación nueva de cada WAN afectada antes de aceptar el estímulo."""
    keys=set(group_alert_selectors(action))
    start=row['group_started'];deadline=time.monotonic()+35
    while time.monotonic()<deadline:
        require(guard.active(rid) and group_identity(action)==(identity,False),'GROUP_FAULT_WINDOW_ENDED')
        found=group_alert_rows(action)
        if set(found)==keys and all(state=='firing' and start-5<=stamp<=time.time()+5 for state,stamp in found.values()):
            return
        time.sleep(2)
    raise ValueError('GROUP_REAL_ALERT_NOT_OBSERVED')


def frontend_identity():
    """Vinculamos la unidad frontal exacta y su definición protegida, sin incluir el PID efímero."""
    raw=output('/usr/bin/systemctl','show',HTTP_FRONT_UNIT,'-p','Id','-p','LoadState','-p','FragmentPath','-p','DropInPaths','-p','ActiveState','-p','NeedDaemonReload')
    fields=dict(line.split('=',1) for line in raw.splitlines())
    path=Path('/etc/systemd/system')/HTTP_FRONT_UNIT
    require(fields['Id']==HTTP_FRONT_UNIT and fields['LoadState']=='loaded' and fields['NeedDaemonReload']=='no'
            and fields['FragmentPath']==str(path) and not fields['DropInPaths'],'FRONT_UNIT_IDENTITY')
    require(fields['ActiveState'] in ('active','inactive'),'FRONT_UNIT_TRANSITION')
    return {'unit':HTTP_FRONT_UNIT,'fragments':{str(path):hashlib.sha256(trusted(path).read_bytes()).hexdigest()}},fields['ActiveState']=='active'


def frontend_probe(up,identity):
    """Medimos pérdida exclusiva del frontal desde S2 y conservamos ambos backends y el acceso IP."""
    ns='nl360-s02-h-s2-320';inode=ns_identity(ns)
    lan_address(ns,'eth0','10.72.20.20');lan_probe(ns,'10.70.20.23',True)
    for address,ident,site in (('10.70.20.21','BACKEND_HQ','HQ'),('10.71.20.21','BACKEND_S1','S1')):
        d=json.loads(output('/usr/sbin/ip','netns','exec',ns,'/usr/bin/curl','--noproxy','*','-fsS','--connect-timeout','2','--max-time','4',f'http://{address}:8088/healthz',timeout=6))
        require(all(d.get(k)==v for k,v in {'service':'netlab360-s05-ha','role':'backend','id':ident,'site':site,'status':'healthy'}.items()),'FRONT_BACKEND_UNHEALTHY')
    if up:
        http_probe('BACKEND_HQ','PRINCIPAL')
    else:
        # Solo aceptamos rechazo de conexión, nunca error de adquisición o timeout como prueba de caída.
        p=fixed_run('/usr/sbin/ip','netns','exec',ns,'/usr/bin/curl','--noproxy','*','-fsS','--connect-timeout','2','--max-time','4','http://10.70.20.23:8080/api/v1/service',allowed=(0,7),timeout=6)
        require(p.returncode==7 and not p.stdout,'FRONT_SERVICE_STILL_AVAILABLE')
    require(ns_identity(ns)==inode and frontend_identity()==(identity,up),'FRONT_OBSERVATION_CHANGED')


def frontend_prometheus(path):
    """Consultamos exclusivamente Prometheus local, con límites de tamaño y sin proxy."""
    from urllib.request import build_opener,ProxyHandler
    with build_opener(ProxyHandler({})).open('http://127.0.0.1:9091'+path,timeout=4) as response:
        raw=response.read(1048577)
    require(len(raw)<=1048576,'FRONT_PROMETHEUS_SIZE')
    d=json.loads(raw);require(d.get('status')=='success' and not d.get('warnings'),'FRONT_PROMETHEUS_INVALID')
    return d['data']


def frontend_baseline():
    """Exigimos adquisición y mediciones saludables y recientes antes de cualquier estímulo."""
    from urllib.parse import urlencode
    for metric in ('up','probe_success'):
        sel=metric+'{job="netlab360-s08-blackbox",laboratory="netlab360-lab",probe_id=~"s2-hq-(tcp|http)"}'
        query=f'({sel} == 1) and on(job,instance,probe_id) (time() - timestamp({sel}) <= 45)'
        data=frontend_prometheus('/api/v1/query?'+urlencode({'query':query}));rows=data.get('result')
        require(data.get('resultType')=='vector' and type(rows) is list and len(rows)==2
                and {r['metric']['probe_id'] for r in rows}==FRONT_PROBES and all(float(r['value'][1])==1 for r in rows),'FRONT_PROBE_BASELINE')


def frontend_alert_rows():
    """Identificamos las dos alertas reales de servicio, nunca avisos sintéticos o fallas de adquisición."""
    from datetime import datetime
    rows=frontend_prometheus('/api/v1/alerts').get('alerts');require(type(rows) is list and len(rows)<=1000,'FRONT_ALERT_SOURCE')
    found={}
    for row in rows:
        labels=row.get('labels',{});probe=labels.get('probe_id')
        if (probe in FRONT_PROBES and labels.get('alertname')=='NETLAB360S08ProbeFailed' and labels.get('phase')=='s08'
                and labels.get('laboratory')=='netlab360-lab' and labels.get('job')=='netlab360-s08-blackbox'
                and labels.get('observation')=='service' and 'synthetic' not in labels):
            stamp=datetime.fromisoformat(row['activeAt'].replace('Z','+00:00'))
            require(stamp.tzinfo is not None and stamp.timestamp()<=time.time()+5 and row.get('state') in ('pending','firing') and probe not in found,'FRONT_ALERT_INVALID')
            found[probe]=(row['state'],stamp.timestamp())
    return found


def wait_frontend_alert(rid,guard,identity,start):
    """Exigimos ambas alertas dentro de la ventana propia, mientras el watchdog permanece armado."""
    deadline=time.monotonic()+55
    while time.monotonic()<deadline:
        require(guard.active(rid) and frontend_identity()==(identity,False),'FRONT_FAULT_WINDOW_ENDED')
        found=frontend_alert_rows()
        if set(found)==FRONT_PROBES and all(state=='firing' and start-2<=stamp<=time.time()+5 for state,stamp in found.values()):
            return {key:{'state':state,'active_at_epoch':stamp} for key,(state,stamp) in found.items()}
        time.sleep(2)
    raise ValueError('FRONT_REAL_ALERTS_NOT_OBSERVED')


def resource_identity(action):
    # Resolvemos la identidad del recurso según la acción autorizada y sus
    # comprobaciones específicas de propiedad.
    if action in SERVICE_ACTIONS:
        return frontend_identity()
    if action in GROUP_ACTIONS:
        return group_identity(action)
    if action in ROUTER_ACTIONS:
        return router_resource_identity(action)
    if action in LAN_ACTIONS:
        return lan_identity(action)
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
    if action in SERVICE_ACTIONS:
        frontend_probe(up,identity)
    elif action in GROUP_ACTIONS:
        group_probes(action,up,identity)
    # Verificamos el resultado mediante la observación específica del router
    # autorizado.
    elif action in ROUTER_ACTIONS:
        observe_router_resource(action,up,identity)
    # Contrastamos el estado efectivo del recurso LAN con la identidad
    # registrada.
    elif action in LAN_ACTIONS:
        observe_lan(action,up,identity)
    # Comprobamos el backend y el rol esperado del frontal HTTP según la etapa
    # del ensayo.
    elif action=='HTTP_HA':
        http_probe('BACKEND_HQ' if up else 'BACKEND_S1','PRINCIPAL' if up else 'RESPALDO')
    # Contrastamos miembros activos, direccionamiento, VLAN y conectividad
    # para verificar la degradación o restauración del agregado.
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
    # Las adyacencias OSPF recuperadas disponen de una ventana acotada de convergencia.
    if (action in ROUTER_ACTIONS or action in GROUP_ACTIONS) and up:
        seconds=max(seconds,60)
    elif action=='WAN_PRIMARY_S2':
        seconds=max(seconds,35)
    deadline=time.monotonic()+seconds
    while True:
        try:
            require(observe_resource(action,up)==identity,'RESOURCE_IDENTITY_CHANGED')
            return
        except (ValueError,OSError,subprocess.SubprocessError):
            if time.monotonic()>=deadline:
                raise
            time.sleep(1)


# Revalidamos la identidad del recurso y limitamos cada escritura al destino fijo; verificamos el estado posterior.
def set_resource(action, identity, up):
    current,actual=resource_identity(action)
    require(current==identity,'RESOURCE_IDENTITY_CHANGED')
    if actual is up:
        return
    # Limitamos la escritura al recurso del catálogo y verificamos
    # posteriormente la identidad y el estado alcanzado.
    if action in SERVICE_ACTIONS:
        output('/usr/bin/systemctl','start' if up else 'stop',HTTP_FRONT_UNIT,timeout=20)
    elif action in ROUTER_ACTIONS:
        set_router_resource(action,identity,up)
    elif action in LAN_ACTIONS:
        *_,sw,target=lan_targets(action)
        output('/usr/sbin/ip','-n',sw,'link','set','dev',target,'up' if up else 'down')
    elif action=='HTTP_HA':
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
            # Restauramos recursos individuales o agrupados según su journal y
            # acreditamos el retorno mediante observación funcional.
            try:
                if action in GROUP_ACTIONS:
                    owned=any(e['state']=='APPLYING' for e in row['events'])
                    self.event(row,'RESTORING')
                    group_restore(action,identity,row,owned)
                    self.event(row,'RESTORED')
                    wait_observed(action,True,identity)
                    self.event(row,'VERIFIED')
                    return row
                if action in LAN_ACTIONS or action in ROUTER_ACTIONS:
                    up=restore_target_state(action,identity)
                else:
                    current,up=resource_identity(action)
                    require(current==identity,'RESOURCE_IDENTITY_CHANGED')
                owned=any(e['state']=='APPLYING' for e in row['events'])
                require(owned or up,'UNOWNED_RESOURCE_CHANGE')
                self.event(row,'RESTORING')
                if not up:
                    if action in LAN_ACTIONS or action in ROUTER_ACTIONS:
                        restore_fixed_target(action,identity)
                    else:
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
        # Impedimos iniciar otra intervención mientras existan recursos sin
        # verificar y armamos la recuperación antes de autorizar cambios.
        with self.journal().lock():
            for path in self.directory.glob('*.json'):
                require(self.read(path.stem)['state']=='VERIFIED','RESOURCE_UNRESOLVED')
            require(not self.journal().path(rid).exists(),'ID_COLLISION')
            require(observe_resource(action,True)==identity,'RESOURCE_BASELINE_CHANGED')
            if action in LAN_ACTIONS:
                require(not lan_alert_rows(action),'LAN_ALERT_ALREADY_PRESENT')
            elif action in ROUTER_ACTIONS:
                require(not router_alert_rows(action),'ROUTER_ALERT_ALREADY_PRESENT')
            elif action in GROUP_ACTIONS:
                require(not group_alert_rows(action),'GROUP_ALERT_ALREADY_PRESENT')
            elif action in SERVICE_ACTIONS:
                frontend_baseline()
                require(not frontend_alert_rows(),'FRONT_ALERT_ALREADY_PRESENT')
            b={'id':rid,'action':action,'identity':identity,'boot':boot_id()}
            row={'schema':'NETLAB360_RFC_RESOURCE_V1','binding':b,'digest':digest(b),'events':[]}
            self.event(row,'PREPARED')
            self.arm(rid)
            self.event(row,'ARMED')
            require(self.active(rid),'RESOURCE_WATCHDOG_NOT_READY')
            if action in SERVICE_ACTIONS:
                row['frontend_started']=time.time()
            self.event(row,'APPLYING')
            if action in GROUP_ACTIONS:
                group_apply(action,identity,rid,self,row)
            else:
                set_resource(action,identity,False)
        # La restauración se intenta aun si falla la observación. El timer no se cancela si no se verifica retorno.
        try:
            wait_observed(action,False,identity)
            if action in LAN_ACTIONS:
                wait_lan_alert(action,rid,self,identity)
            elif action in ROUTER_ACTIONS:
                wait_router_alert(action,rid,self,identity)
            elif action in GROUP_ACTIONS:
                wait_group_alert(action,rid,self,identity,row)
            elif action in SERVICE_ACTIONS:
                front_alerts=wait_frontend_alert(rid,self,identity,row['frontend_started'])
            with self.journal().lock():
                row=self.read(rid)
                require(row['state']=='APPLYING' and self.active(rid),'RESOURCE_FAULT_WINDOW_ENDED')
                require(resource_identity(action)==(identity,False),'RESOURCE_FAULT_WINDOW_ENDED')
                if action in SERVICE_ACTIONS:
                    row['frontend_alerts']=front_alerts
                self.event(row,'FAULT_OBSERVED')
        finally:
            row=self.restore(rid)
        require(row['state']=='VERIFIED','RESOURCE_RESTORE_UNVERIFIED')
        if self.active(rid):
            output('/usr/bin/systemctl','stop',TIMER_PREFIX+rid+'.timer',timeout=10)
        require(not self.active(rid),'RESOURCE_TIMER_REMAINS')
        return {'restored':True,'stimulus_observed':True,'resource_id':rid,'coverage':('LAN_ADMIN_DOWN_REAL_ALERT_FUNCTIONAL_RETURN' if action in LAN_ACTIONS else
                    'WAN_BACKUP_DOWN_PRIMARY_CONTINUITY_RETURN' if action in WAN_BACKUPS else
                    'VLAN_GATEWAY_DOWN_REAL_ALERT_FUNCTIONAL_RETURN' if action in VLAN_GATEWAYS else
                    'SEGMENT_PORTS_GATEWAY_REAL_VLAN_ALERT_FUNCTIONAL_RETURN' if action in SEGMENT_ACTIONS else
                    'GROUP_DATA_ISOLATION_REAL_WAN_ALERT_FUNCTIONAL_RETURN' if action in GROUP_ACTIONS else
                    'FRONTEND_TCP_HTTP_REAL_ALERTS_FUNCTIONAL_RETURN' if action in SERVICE_ACTIONS else 'DIRECT_BASELINE_FAULT_RECOVERY')}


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
    # Delegamos la recuperación al journal independiente que conserva la
    # identidad del recurso intervenido.
    if args.op=='recover-resource':
        row=ResourceGuard().restore(args.id)
    # Preparamos exclusivamente la acción seleccionada mediante el contrato
    # administrativo del RFC.
    elif args.op=='prepare':
        row = journal.prepare(args.action)
    # Delegamos la cancelación al journal para conservar sus restricciones de
    # transición.
    elif args.op=='cancel':
        row = journal.cancel(args.id)
    # Consultamos el estado persistente bajo exclusión mutua para no observar
    # una transición incompleta.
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
