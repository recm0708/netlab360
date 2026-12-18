"""Inventariamos versiones reales y fechas locales sin atribuir compatibilidad a una publicación nueva."""
from __future__ import annotations
import csv
from datetime import datetime, timedelta, timezone
import gzip
import grp
import hashlib
from importlib.metadata import distributions
import json
import os
import pwd
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler, Request
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
ADMIN = Path('/var/lib/netlab360/s08-recovery/autonomous')
STORE = Path('/var/lib/netlab360/s08-technology')
RUNTIME = Path('/run/netlab360-s08-health')
ZONE = ZoneInfo('America/Panama')
SCHEMA = 'NETLAB360_TECHNOLOGY_V1'
# Separamos el gestor de la aplicación: el nombre de un proceso no es una versión.
APT = {
    'docker-ce':'Docker', 'docker.io':'Docker (distribución)', 'containerd.io':'containerd',
    'docker-compose-plugin':'Docker Compose', 'openvswitch-switch':'Open vSwitch',
    'nodejs':'Node.js', 'opentofu':'OpenTofu', 'ansible-core':'Ansible Core', 'ansible':'Ansible',
    'python3':'Python (sistema)', 'python3.14':'Python 3.14', 'openssl':'OpenSSL',
    'git':'Git', 'gh':'GitHub CLI', 'sqlite3':'SQLite', 'iproute2':'iproute2',
    'iperf3':'iPerf3', 'iputils-ping':'iputils', 'nftables':'nftables',
    'linux-generic-hwe-26.04':'Kernel HWE (metapaquete)', 'linux-generic':'Kernel (metapaquete)',
    'snapd':'Snapd', 'curl':'curl', 'ca-certificates':'Certificados CA', 'zstd':'Zstandard',
}
# Conservamos el identificador lógico y preferimos el paquete oficial tofu.
APT_ALIASES = {'opentofu': ('tofu', 'opentofu')}
GITHUB = {'prometheus':'prometheus/prometheus','alertmanager':'prometheus/alertmanager',
          'blackbox_exporter':'prometheus/blackbox_exporter','grafana':'grafana/grafana',
          'ollama':'ollama/ollama','frr':'FRRouting/frr','opentofu':'opentofu/opentofu'}
NAMES = {'prometheus':'Prometheus','alertmanager':'Alertmanager','blackbox_exporter':'Blackbox Exporter',
         'grafana':'Grafana','ollama':'Ollama','frr':'FRRouting','faucet':'Faucet','npm':'npm'}
UNITS = {'docker-ce':'docker.service','docker.io':'docker.service','containerd.io':'containerd.service',
         'openvswitch-switch':'openvswitch-switch.service','prometheus':'netlab360-s04-prometheus.service',
         'alertmanager':'netlab360-s08-alert-am.service','blackbox_exporter':'netlab360-s08-observe-bb-hq.service',
         'grafana':'netlab360-s08-grafana.service','fastapi':'netlab360-s08-console.service',
         'ollama':'netlab360-s08-rag.service'}
PYPI = ('fastapi','uvicorn','plotly','starlette','pydantic','cryptography','pillow','qrcode',
        'scikit-learn','pandas','numpy','scipy','joblib','cloudpickle','narwhals','threadpoolctl',
        'httpx','httpx2','pydantic-core','cffi','anyio','idna','packaging','opentelemetry-api')
VERSION = re.compile(r'^[0-9][0-9A-Za-z.+:~_-]{0,95}$')


def now():
    return datetime.now(timezone.utc).isoformat()


def timestamp(value):
    """Normalizamos solo fechas observadas, nunca usamos mtime como instalación."""
    try:
        d = datetime.fromisoformat(value)
        return d.astimezone(timezone.utc).isoformat() if d.tzinfo else None
    except (TypeError, ValueError, OverflowError):
        return None


def read(*argv, timeout=8):
    """Limitamos los comandos a catálogos fijos y no interpretamos una shell."""
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=True,
                           env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C.UTF-8','HOME':'/root'})
        return p.stdout.strip() if len(p.stdout) <= 12_000_000 else ''
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return ''


def private_json(path, limit=16_000_000):
    """Leemos registros de custodia sin seguir enlaces ni aceptar escritura ajena."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or not 0 < info.st_size <= limit:
                return {}
            data = json.loads(f.read(limit+1))
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def write(path, value, gid=0, mode=0o600):
    """Publicamos atómicamente el JSON en un directorio con custodia administrativa."""
    info = path.parent.lstat()
    if path.parent.is_symlink() or not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise RuntimeError('TECHNOLOGY_DIRECTORY_INVALID')
    fd, name = tempfile.mkstemp(prefix='.technology-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as f:
            os.fchown(f.fileno(), 0, gid)
            os.fchmod(f.fileno(), mode)
            json.dump(value, f, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def versions():
    """Leemos el inventario completo de dpkg sin instalar ni actualizar paquetes."""
    out = read('/usr/bin/dpkg-query','-W','-f=${Package}\t${Architecture}\t${Version}\t${db:Status-Abbrev}\n',timeout=25)
    result = {}
    for line in out.splitlines():
        fields = line.split('\t')
        if len(fields)==4 and fields[3].startswith('ii') and VERSION.fullmatch(fields[2]):
            name, arch, ver, _ = fields
            result[f'{name}:{arch}'] = {'name':name,'architecture':arch,'version':ver}
    if not result:
        raise RuntimeError('DPKG_INVENTORY_UNAVAILABLE')
    return result


def dpkg_events():
    """Correlacionamos install/upgrade con la confirmación status installed del mismo paquete."""
    lines = []
    for path in Path('/var/log').glob('dpkg.log*'):
        try:
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or info.st_size>30_000_000:
                continue
            opener = gzip.open if path.suffix=='.gz' else open
            with opener(path,'rt',encoding='utf-8',errors='replace') as f:
                lines.extend(f.read(30_000_001).splitlines())
        except OSError:
            continue
    pending, dates = {}, {}
    for line in sorted(lines):
        a=line.split()
        if len(a)<6:
            continue
        when=' '.join(a[:2]); action=a[2]
        try:
            stamp=datetime.fromisoformat(when).replace(tzinfo=ZONE).astimezone(timezone.utc).isoformat()
        except ValueError:
            continue
        if action in ('install','upgrade') and a[4]!=a[5]:
            pending[a[3]] = a[5]
        elif action=='status' and a[3]=='installed' and pending.get(a[4])==a[5]:
            dates[(a[4],a[5])] = (stamp,'Registro dpkg'); pending.pop(a[4],None)
    return dates


def retain_date(previous, version, evidence):
    """Conservamos la fecha de una versión inalterada; una fecha desconocida permanece explícita."""
    if previous.get('version')==version and timestamp(previous.get('installed_at_utc')):
        return previous['installed_at_utc'], previous.get('date_source')
    if evidence and timestamp(evidence[0]):
        return evidence
    return None, None


def transaction_dates():
    """Incorporamos solo transacciones COMMITTED y versiones efectivamente cambiadas."""
    result={}
    for path in sorted((ADMIN/'maintenance-backups').glob('*/transaction.json')):
        tx=private_json(path)
        stamp=timestamp(tx.get('installed_at_utc'))
        if tx.get('status')!='COMMITTED' or not stamp or not isinstance(tx.get('installed_versions'),dict):
            continue
        old=tx.get('before',{})
        for name, version in tx['installed_versions'].items():
            if isinstance(version,str) and VERSION.fullmatch(version) and (not isinstance(old,dict) or old.get(name)!=version):
                result[(name,version)]=(stamp,'Transacción local confirmada')
    return result


def parse_version(raw):
    """Extraemos versiones de ejecutables, descartando rutas y mensajes libres."""
    match=re.search(r'(?<![\w.])v?(\d+\.\d+(?:\.\d+)?(?:[-+][A-Za-z0-9.-]+)?)',raw)
    return match.group(1) if match else None


def directory_attested(path, parent, info, owners):
    """Admitimos escritura de grupo solo en los tres directorios privados conocidos de Prometheus."""
    if not stat.S_ISDIR(info.st_mode) or info.st_uid not in owners:
        return False
    if not info.st_mode & 0o022:
        return True
    base = Path('/home/rc-aa-ec/netlab360-bootstrap')
    if path != base/'prometheus/bin/prometheus' or parent not in (base, base/'prometheus', base/'prometheus/bin'):
        return False
    try:
        operator = pwd.getpwnam('rc-aa-ec')
    except KeyError:
        return False
    return (info.st_uid == operator.pw_uid and info.st_gid == operator.pw_gid
            and stat.S_IMODE(info.st_mode) == 0o775)


def binary_sha256(path, owners=(0,)):
    """Leemos el ejecutable como datos, sin seguir enlaces ni ejecutar código de servicio."""
    fd = None
    # Abrimos la jerarquía mediante descriptores controlados y comprobamos
    # identidad, permisos y estabilidad del ejecutable antes de acreditar su
    # contenido.
    try:
        if not path.is_absolute() or '..' in path.parts:
            return None
        fd = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
        parent = Path('/')
        for name in path.parts[1:-1]:
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd); fd = child
            parent = parent/name
            info = os.fstat(fd)
            if not directory_attested(path, parent, info, owners):
                return None
        binary = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        with os.fdopen(binary, 'rb') as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_uid not in owners or before.st_nlink != 1 or before.st_mode & 0o6022 or not 0 < before.st_size <= 512*1024*1024:
                return None
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            after = os.fstat(stream.fileno())
            if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                return None
            return digest
    except OSError:
        return None
    finally:
        if fd is not None:
            os.close(fd)


def binary_receipt(key, path, actual):
    """Vinculamos la huella instalada con una transacción confirmada y su fecha real."""
    if not isinstance(actual, str) or not re.fullmatch(r'[0-9a-f]{64}', actual):
        return None, None
    records = []
    for receipt in (ADMIN/'maintenance-backups').glob('*/transaction.json'):
        # Los directorios de custodia deben pertenecer a raíz y excluir escritura ajena.
        try:
            info = receipt.parent.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                continue
        except OSError:
            continue
        tx = private_json(receipt)
        stamp = timestamp(tx.get('installed_at_utc'))
        versions = tx.get('installed_versions', {})
        if tx.get('status') != 'COMMITTED' or not stamp or not isinstance(versions, dict):
            continue
        version = versions.get(key)
        if not isinstance(version, str) or not VERSION.fullmatch(version):
            continue
        binaries = tx.get('binaries', {})
        entry = binaries.get(str(path), {}) if isinstance(binaries, dict) else {}
        expected = entry.get('candidate_sha256') if isinstance(entry, dict) else None
        if key == 'ollama' and not expected and tx.get('schema') == 'NETLAB360_COMPONENT_MAINTENANCE_V1':
            # La actualización del motor conservó el artefacto extraído bajo custodia de raíz.
            # Se contrasta su ejecutable, no el nombre de la carpeta ni la versión objetivo.
            folder = receipt.parent/'ollama'
            if folder.is_dir() and not folder.is_symlink():
                candidates = [p for p in folder.rglob('bin/ollama') if p.is_file() and not p.is_symlink()]
                if len(candidates) == 1:
                    expected = binary_sha256(candidates[0])
        if expected == actual:
            records.append((stamp, version))
    if not records:
        return None, None
    stamp, version = max(records)
    return version, (stamp, 'Transacción local confirmada')


def unit_state(unit):
    return read('/usr/bin/systemctl','show',unit,'-p','ActiveState','--value') or 'unknown'


def binary_active(unit, path):
    """Acreditamos el ejecutable activo por inodo, no por una versión instalada distinta."""
    try:
        pid=int(read('/usr/bin/systemctl','show',unit,'-p','MainPID','--value'))
        return pid>1 and os.path.samestat(os.stat(f'/proc/{pid}/exe'),path.stat())
    except (OSError,ValueError):
        return False


def pkg_versions(path):
    """Leemos metadatos de dependencias sin importar bibliotecas ni deserializar modelos."""
    if not path.is_dir() or path.is_symlink():
        return {}
    return {d.metadata['Name'].lower().replace('_','-'):d.version for d in distributions(path=[str(path)])
            if d.metadata.get('Name') and VERSION.fullmatch(d.version or '')}


def approved():
    """Obtenemos versiones compatibles del manifiesto y requisitos versionados, no de constantes UI."""
    result={}
    with (ROOT/'operacion/artefactos-externos.tsv').open() as f:
        for row in csv.DictReader(f,delimiter='\t'):
            result[row['componente']]=row['version_objetivo']
    for filename in ('requirements-api-s08.txt','requirements-cientifico.txt','requirements-identidad.txt'):
        for line in (ROOT/filename).read_text().splitlines():
            m=re.match(r'^([\w.-]+)==([^\s]+)',line)
            if m:result.setdefault(m[1].lower().replace('_','-'),m[2])
    return result


def apt_candidate(name):
    m=re.search(r'^\s*Candidate:\s*(\S+)',read('/usr/bin/apt-cache','policy',name),re.M)
    return m.group(1) if m and VERSION.fullmatch(m.group(1)) else None


class NoRedirect(HTTPRedirectHandler):
    """Rechazamos redirecciones hacia fuentes distintas del catálogo oficial."""
    def redirect_request(self,*args,**kwargs):
        raise ValueError('TECHNOLOGY_REDIRECT')


def fetch(url):
    """Consultamos fuentes oficiales con tiempo y tamaño acotados, sin credenciales."""
    try:
        with build_opener(ProxyHandler({}),NoRedirect()).open(Request(url,headers={'User-Agent':'NETLAB360-technology/1','Accept':'application/json'}),timeout=4) as r:
            raw=r.read(4_000_001)
        value=json.loads(raw) if len(raw)<=4_000_000 else {}
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError,TypeError):
        return {}


def official():
    """Contrastamos publicaciones estables; una versión nueva no adquiere compatibilidad automáticamente."""
    previous=private_json(STORE/'official.json').get('records',{})
    rows=dict(previous) if isinstance(previous,dict) else {}
    def record(key,ver,publication,source):
        if isinstance(ver,str) and VERSION.fullmatch(ver) and not re.search(r'(?:rc|alpha|beta|dev|nightly)',ver,re.I):
            rows[key]={'version':ver,'published_at_utc':timestamp(publication),'checked_at_utc':now(),'source':source}
    for key,repo in GITHUB.items():
        url=f'https://api.github.com/repos/{repo}/releases/latest'; value=fetch(url)
        if value.get('prerelease') is False and value.get('draft') is False:
            record(key,str(value.get('tag_name','')).removeprefix('v'),value.get('published_at'),url)
    for name in (*PYPI,'faucet'):
        url=f'https://pypi.org/pypi/{name}/json'; value=fetch(url); info=value.get('info') or {}
        if not isinstance(info,dict):continue
        files=value.get('urls',[])
        dates=[r.get('upload_time_iso_8601') for r in files if isinstance(r,dict) and not r.get('yanked') and timestamp(r.get('upload_time_iso_8601'))]
        if dates:record(name,info.get('version'),min(dates),url)
    url='https://registry.npmjs.org/npm/latest'; value=fetch(url); record('npm',value.get('version'),None,url)
    write(STORE/'official.json',{'schema':SCHEMA,'observed_at_utc':now(),'records':rows})
    print('TECHNOLOGY_OFFICIAL_RECORDS='+str(len(rows)))


def live_version(key, version, path):
    """Solo declaramos versión activa cuando existe una comprobación del proceso o su endpoint."""
    if key=='prometheus':
        value=fetch('http://127.0.0.1:9091/api/v1/status/buildinfo').get('data',{})
        return value.get('version') if isinstance(value,dict) else None
    if key=='grafana':
        return fetch('http://127.0.0.1:3000/api/health').get('version')
    unit=UNITS.get(key)
    return version if unit and path and binary_active(unit,path) else None


def apt_record(packages, key):
    """Resolvemos nombres de paquetes sin duplicar la identidad del componente."""
    for name in APT_ALIASES.get(key, (key,)):
        matches = [
            p for p in packages.values()
            if p['name'] == name
            and p['architecture'] in ('amd64', 'all')
        ]
        if matches:
            return matches[0] if len(matches) == 1 else None
    return None


def local():
    """Publicamos catálogo de Inicio y ledger persistente; la adquisición no depende del navegador."""
    stamp=now(); old=private_json(STORE/'ledger.json'); oldrows=old.get('components',{}); oldpkgs=old.get('packages',{})
    baseline=private_json(STORE/'baseline-apt.json').get('packages',{}); packages=versions(); dates=dpkg_events(); tx=transaction_dates()
    compat=approved(); external=private_json(STORE/'official.json').get('records',{})
    # El inventario completo permanece privado; el portal recibe exclusivamente los componentes del catálogo.
    for key,p in packages.items():
        ver=p['version']; b=baseline.get(key,{})
        evidence=dates.get((key,ver))
        if not evidence and b.get('installed_version')==ver and b.get('installed_at_local'):
            try:
                d=datetime.fromisoformat(b['installed_at_local']);d=d if d.tzinfo else d.replace(tzinfo=ZONE)
                evidence=(d.astimezone(timezone.utc).isoformat(),'Inventario dpkg conservado')
            except (ValueError,TypeError):pass
        p['installed_at_utc'],p['date_source']=retain_date(oldpkgs.get(key,{}),ver,evidence)
    rows={}
    def add(key,label,ver,source,*,candidate=None,active=None,unit=None,evidence=None,official_key=None):
        ver=ver if isinstance(ver,str) and VERSION.fullmatch(ver) else None
        evidence=evidence or tx.get((key,ver))
        date,date_source=retain_date(oldrows.get(key,{}),ver,evidence) if ver else (None,None)
        ext=external.get(official_key or key,{})
        try:fresh=0<= (datetime.fromisoformat(stamp)-datetime.fromisoformat(ext['checked_at_utc'])).total_seconds()<=93600
        except (KeyError,ValueError,TypeError):fresh=False
        rows[key]={'id':key,'label':label,'version':ver,'active_version':active if isinstance(active,str) and VERSION.fullmatch(active) else None,
                   'compatible_version':candidate,'official_version':ext.get('version') if fresh else None,
                   'official_published_at_utc':ext.get('published_at_utc') if fresh else None,'official_checked_at_utc':ext.get('checked_at_utc') if fresh else None,
                   'official_source':ext.get('source') if fresh else None,'installed_at_utc':date,'date_source':date_source,
                   'source':source,'unit':unit,'process_state':unit_state(unit) if unit else None}
    for name,label in APT.items():
        p=apt_record(packages,name)
        if p is None:continue
        unit=UNITS.get(name)
        active=None
        if name in ('docker-ce','docker.io'):
            active=parse_version(read('/usr/bin/docker','version','--format','{{.Server.Version}}'))
        elif name=='containerd.io' and binary_active(unit,Path('/usr/bin/containerd')):
            active=parse_version(read('/usr/bin/containerd','--version'))
        elif name=='openvswitch-switch':
            active=parse_version(read('/usr/bin/ovs-vsctl','--timeout=3','get','Open_vSwitch','.','ovs_version'))
        add(name,label,p['version'],'APT/dpkg',candidate=apt_candidate(p['name']),active=active,unit=unit,evidence=(p['installed_at_utc'],p['date_source']))
    kernel=os.uname().release; k=[p for p in packages.values() if p['name']=='linux-image-'+kernel]
    add('kernel','Kernel Linux',kernel,'uname / dpkg',active=kernel,evidence=(k[0]['installed_at_utc'],k[0]['date_source']) if len(k)==1 else None)
    osr={line.split('=',1)[0]:line.split('=',1)[1].strip('"') for line in Path('/etc/os-release').read_text().splitlines() if '=' in line}
    ubuntu=parse_version(osr.get('VERSION','')) or osr.get('VERSION_ID')
    add('ubuntu','Ubuntu',ubuntu,'/etc/os-release',active=ubuntu)
    binary_paths={'prometheus':Path('/home/rc-aa-ec/netlab360-bootstrap/prometheus/bin/prometheus'),
        'alertmanager':Path('/usr/local/libexec/netlab360/s08-alertas/alertmanager'),
        'blackbox_exporter':Path('/usr/local/libexec/netlab360/s08-observacion/blackbox_exporter'),
        'ollama':Path('/opt/netlab360-s08-rag/motor/bin/ollama')}
    # Verificamos la identidad de los archivos sin ejecutar binarios ni cambiar UID dentro del servicio.
    for key,path in binary_paths.items():
        try:
            owners = (0, pwd.getpwnam('rc-aa-ec').pw_uid) if key == 'prometheus' else (0,)
            ver, evidence = binary_receipt(key, path, binary_sha256(path, owners))
        except KeyError:
            ver, evidence = None, None
        if not ver:
            print('TECHNOLOGY_BINARY_NOT_ATTESTED='+key, flush=True)
        add(key,NAMES[key],ver,'SHA-256 de ejecutable / transacción confirmada',candidate=compat.get(key),active=live_version(key,ver,path),unit=UNITS[key],evidence=evidence)
    health=fetch('http://127.0.0.1:3000/api/health'); active=health.get('version')
    path=Path('/opt/netlab360-grafana'); dirs=[p for p in path.glob('grafana-*') if re.fullmatch(r'grafana-\d+\.\d+\.\d+',p.name)]
    # Seleccionamos la ruta efectiva de systemd, no el mayor directorio existente.
    work=read('/usr/bin/systemctl','show',UNITS['grafana'],'-p','WorkingDirectory','--value'); gv=parse_version(Path(work).name)
    add('grafana','Grafana',gv if any(str(p)==work for p in dirs) else None,'Ruta efectiva systemd / API local',candidate=compat.get('grafana'),active=active,unit=UNITS['grafana'])
    for key,containers,command in (('frr',('nl360-s02-r-hq','nl360-s02-r-s1','nl360-s02-r-s2'),('vtysh','-c','show version')),('faucet',('nl360-s05-faucet',),('faucet','--version'))):
        # Solo se consulta el inventario fijo de contenedores; no se inicia ninguno.
        values=[parse_version(read('/usr/bin/docker','exec',c,*command)) for c in containers]
        ver=values[0] if values and values[0] and all(v==values[0] for v in values) else None
        created=[timestamp(read('/usr/bin/docker','inspect','--format','{{.Created}}',c)) for c in containers]
        add(key,NAMES[key],ver,'Contenedores existentes / CLI',candidate=ver,active=ver,evidence=(max(created),'Creación de contenedores verificados') if created and all(created) else None)
    npm=parse_version(read('/usr/bin/npm','--version')); node=rows.get('nodejs',{})
    add('npm','npm',npm,'Node.js de APT',candidate=npm,evidence=(node.get('installed_at_utc'),node.get('date_source')),official_key='npm')
    api=pkg_versions(Path('/opt/netlab360-s08-console/deps')); sci=pkg_versions(Path('/opt/netlab360-s08-inference/venv/lib/python3.14/site-packages'))
    for name,ver in sorted(api.items()):
        add(name,name,ver,'Dependencia instalada de consola',candidate=compat.get(name),unit=UNITS['fastapi'] if name=='fastapi' else None)
    qr=Path('/opt/netlab360-s08-console/deps-identidad'); wheels=list(qr.glob('qrcode-*.whl'))
    if len(wheels)==1:
        add('qrcode','qrcode',wheels[0].name.split('-')[1],'Rueda local de identidad',candidate=compat.get('qrcode'))
    for name,ver in sorted(sci.items()):
        add('science:'+name,name+' (inferencia)',ver,'Entorno científico congelado',candidate=ver,official_key=name)
    # El modelo es un artefacto inmutable, no una biblioteca con una fecha de release inferida.
    model=Path('/var/lib/netlab360-s08-rag/models/manifests/registry.ollama.ai/library/qwen3/4b-instruct-2507-q4_K_M')
    if model.is_file() and not model.is_symlink():
        add('model:qwen3','Qwen3 4B Instruct Q4_K_M','4b-instruct-2507-q4_K_M','Manifiesto local Ollama',candidate=None)
    snap=read('/usr/bin/snap','list',timeout=12)
    for line in snap.splitlines()[1:]:
        a=line.split()
        if len(a)>=4 and re.fullmatch(r'[a-z0-9-]+',a[0]):
            add('snap:'+a[0],a[0]+' (Snap)',a[1],'Snap instalado ('+a[3]+')')
    write(STORE/'ledger.json',{'schema':SCHEMA,'observed_at_utc':stamp,'packages':packages,'components':rows})
    gid=grp.getgrnam('netlab360-s08-api').gr_gid
    write(RUNTIME/'technology.json',{'schema':SCHEMA,'observed_at_utc':stamp,'boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
          'records':list(rows.values()),'network_mutations_authorized':False},gid,0o640)
    print(f'TECHNOLOGY_COMPONENTS={len(rows)} | DPKG={len(packages)}')


def main():
    """El ejecutor administrativo solo admite adquisición local o comparación oficial."""
    if os.geteuid()!=0 or ROOT!=ADMIN/'source' or len(sys.argv)!=2 or sys.argv[1] not in ('--local','--official'):
        raise SystemExit('PROTECTED_TECHNOLOGY_EXECUTION_REQUIRED')
    for p in (ROOT,ROOT/'scripts',ROOT/'scripts/s08',Path(__file__),STORE):
        info=p.lstat()
        if p.is_symlink() or info.st_uid!=0 or info.st_gid!=0 or info.st_mode&0o022:
            raise RuntimeError('TECHNOLOGY_SOURCE_UNTRUSTED')
    (local if sys.argv[1]=='--local' else official)()


if __name__=='__main__':main()
