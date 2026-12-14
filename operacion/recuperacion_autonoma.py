#!/usr/bin/env python3
"""Recuperamos el laboratorio desde una copia administrativa no editable.

Solo el administrador instala y autoriza esta modalidad. La comprobación
no aplica acciones de red y el modo de arranque rechaza estados parciales.
"""

import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile

ADMIN = Path('/var/lib/netlab360/s08-recovery/autonomous')
SOURCE = ADMIN / 'source'
HOME = ADMIN / 'home'
OPERATOR = 'rc-aa-ec'
BOOTSTRAP = HOME / 'netlab360-bootstrap'

# Usamos la ruta absoluta antes de importar código del proyecto. No añadimos
# el repositorio del operador, ni su entorno virtual, a la ruta de módulos.
if __name__ == '__main__':
    if os.geteuid() != 0 or Path(__file__).resolve() != SOURCE / 'operacion/recuperacion_autonoma.py':
        raise SystemExit('PROTECTED_LAUNCHER_REQUIRED')
    for parent in (SOURCE, SOURCE / 'operacion', *SOURCE.parents):
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_gid != 0 or info.st_mode & 0o022:
            raise SystemExit('PROTECTED_LAUNCHER_PATH_INVALID')
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit('ISOLATED_PYTHON_REQUIRED')
    os.environ.clear()
    os.environ.update(HOME=str(HOME), PATH='/usr/sbin:/usr/bin:/sbin:/bin',
                      LC_ALL='C.UTF-8', PYTHONDONTWRITEBYTECODE='1',
                      PYTHONNOUSERSITE='1')
    os.chdir(SOURCE)
    sys.path.insert(0, str(SOURCE / 'operacion'))

from recuperacion_contexto import protected_context, secure_path
from recuperacion_guiada import GuidedRecovery, boot_id, digest, execute, observe, verify_pin
from recuperacion_preflight import classify
from recuperacion_red import MARKERS
from recuperacion_runtime import ServiceRecovery, verify_quiescent, verify_unit_manifest
from ciclo_vida import NETWORK_COMPONENTS, UNITS
from reconstruir import wait_ready


# La lista es cerrada y los nombres de tabla/columna no proceden del usuario.
STORES = (
    ('/var/lib/netlab360-s08-console/estado/consola.sqlite3', 'jobs', 'status', ('QUEUED', 'RUNNING')),
    ('/var/lib/netlab360-s08-rfc/rfcs-supervised.sqlite3', 'requests', 'state', ('PENDING', 'CLAIMED', 'LINKED', 'REVIEW_REQUIRED')),
    ('/var/lib/netlab360-s08-rfc/rfcs-noop.sqlite3', 'requests', 'state', ('PENDING',)),
    ('/var/lib/netlab360/s07-rfc-live/rfc.sqlite3', 'requests', 'status', ('PENDING', 'APPROVED_READ_ONLY')),
    ('/var/lib/netlab360/s07-rfc-preview/rfc.sqlite3', 'requests', 'status', ('PENDING', 'APPROVED_PREVIEW')),
)
JOURNALS = (
    ('s08-rfc-admin', '*.json', 'state', {'VERIFIED', 'CANCELLED', 'EXPIRED', 'FAILED_BASELINE_VERIFIED'}),
    ('s08-rfc-admin/resources', '*.json', 'state', {'VERIFIED'}),
    ('s07-wan-trial', '*.json', 'status', {'VERIFIED'}),
    ('s07-ospf-trial', '*/transaction.json', 'status', {'VERIFIED', 'CANCELLED', 'EXPIRED'}),
)


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def verify_source():
    """Comprobamos el contenido completo, no solo la identidad del directorio."""
    require(protected_context(SOURCE), 'PROTECTED_CONTEXT_REQUIRED')
    path = ADMIN / 'source-manifest.json'
    secure_path(path, False)
    manifest = json.loads(path.read_text())
    wanted = manifest['files']
    require(bool(re.fullmatch(r'[0-9a-f]{40}', manifest['revision'])), 'REVISION_INVALID')
    actual = set()
    for path in SOURCE.rglob('*'):
        directory = path.is_dir()
        secure_path(path, directory)
        if not directory:
            relative = path.relative_to(SOURCE).as_posix()
            actual.add(relative)
            require(relative in wanted and digest(path) == wanted[relative], 'SOURCE_MISMATCH:' + relative)
    require(actual == set(wanted), 'SOURCE_CATALOG_MISMATCH')
    return manifest['revision']


def verify_transactions():
    """No arrancamos después de una intervención inconclusa o un cierre inseguro."""
    for filename, table, column, pending in STORES:
        path = Path(filename)
        require(path.is_file() and not path.is_symlink(), 'STORE_MISSING')
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
            db.execute('PRAGMA query_only=ON')
            placeholders = ','.join('?' for _ in pending)
            count = db.execute(f'SELECT COUNT(*) FROM {table} WHERE {column} IN ({placeholders})', pending).fetchone()[0]
        require(count == 0, 'PENDING_OPERATION:' + path.name)
    for relative, pattern, field, terminal in JOURNALS:
        directory = Path('/var/lib/netlab360') / relative
        require(directory.is_dir() and not directory.is_symlink(), 'JOURNAL_DIRECTORY_INVALID')
        for path in directory.glob(pattern):
            require(path.is_file() and not path.is_symlink(), 'JOURNAL_INVALID')
            require(json.loads(path.read_text())[field] in terminal, 'UNRESOLVED_JOURNAL:' + relative)
    units = subprocess.check_output(['/usr/bin/systemctl', 'list-units', '--state=active,activating,deactivating', '--type=service,timer', '--plain', '--no-legend', '--no-pager'], text=True, timeout=30)
    pattern = r'^(netlab360-s06-hq-|netlab360-s07-(wan-rescue-|ospf-[0-9a-f]{32}|http-rescue-)|nl360-s05-(lacp-s1-rescate-|sdn-port-a-rescate-)|netlab360-s08-rfc-guard-)'
    require(not re.search(pattern, units, re.M), 'WATCHDOG_ACTIVE')
    # El estado netem es efímero; si queda presente, no lo resolvemos automáticamente.
    transient = Path('/run/netlab360-s06-hq/state.json')
    require(not transient.exists() and not transient.is_symlink(), 'NETEM_STATE_PRESENT')
    print('AUTONOMOUS_TRANSACTIONS_QUIESCENT=OK')


# El publicador se ejecuta con UID del operador, nunca como root. Sus datos
# llegan por stdin, y compara el marcador anterior antes de reemplazarlo.
MIRROR = r'''
import hashlib, os, stat, sys, tempfile
from pathlib import Path
relative, expected, operation = sys.argv[1:]
assert os.getuid() == 1000 and os.geteuid() == 1000
path = Path('/home/rc-aa-ec/netlab360-bootstrap') / relative
assert path.resolve(strict=True) == path
info = path.lstat()
assert stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
assert info.st_nlink == 1 and not info.st_mode & 0o022
with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as handle:
    original = handle.read()
assert hashlib.sha256(original).hexdigest() == expected, 'OPERATOR_MARKER_CHANGED'
if operation == 'publish':
    data = sys.stdin.buffer.read(1048577)
    assert 0 < len(data) <= 1048576
    fd, name = tempfile.mkstemp(dir=path.parent, prefix='.recovery-')
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(data)
            os.fchmod(handle.fileno(), stat.S_IMODE(info.st_mode))
            handle.flush()
            os.fsync(handle.fileno())
        assert hashlib.sha256(path.read_bytes()).hexdigest() == expected
        os.replace(name, path)
        assert path.read_bytes() == data
    finally:
        if os.path.exists(name):
            os.unlink(name)
else:
    assert operation == 'check'
'''


def mirror(name, expected, data=None):
    """Transferimos solamente marcadores del catálogo y con privilegios retirados."""
    require(name in MARKERS and bool(re.fullmatch(r'[0-9a-f]{64}', expected)), 'MIRROR_CONTRACT_INVALID')
    subprocess.run(['/usr/sbin/runuser', '-u', OPERATOR, '--', '/usr/bin/python3', '-I', '-B', '-c', MIRROR,
                    MARKERS[name], expected, 'check' if data is None else 'publish'],
                   input=b'' if data is None else data, cwd='/', check=True, timeout=30)


def atomic_json(path, value):
    """Publicamos el contrato siguiente solo después de recuperar todos los servicios."""
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix='.contract-')
    # Sincronizamos el temporal antes del reemplazo del contrato y el directorio después para preservar su publicación.
    try:
        with os.fdopen(fd, 'w') as handle:
            json.dump(value, handle, indent=2)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


class AutonomousRecovery(GuidedRecovery):
    """Reutilizamos las acciones aceptadas y conciliamos los marcadores por etapa."""

    def publish_marker(self, name):
        path = BOOTSTRAP / MARKERS[name]
        secure_path(path, False)
        mirror(name, self.arm['markers_sha256'][name], path.read_bytes())
        print('AUTONOMOUS_MARKER_PUBLISHED=' + name)

    def command(self, *argv):
        # estado.sh conserva su exigencia de operador. Contrastamos los mismos
        # recursos mediante los validadores protegidos, sin desactivar esa guarda.
        if tuple(argv) == ('bash', 'operacion/estado.sh'):
            self.verify_management()
            self.verify_router_pin()
            for unit in UNITS:
                subprocess.run(['/usr/bin/systemctl', 'is-active', '--quiet', unit], check=True, timeout=15)
            wait_ready('baseline')
            wait_ready('ha')
            return
        execute(list(argv))
        for name, script, flag in NETWORK_COMPONENTS:
            if tuple(argv) == ('python3', script, 'up', flag):
                self.publish_marker(name)

    def recover_sdn(self):
        super().recover_sdn()
        self.publish_marker('SDN')

    def handlers(self):
        result = super().handlers()
        result['command'] = self.command
        return result


# La entrada distingue verificación en caliente de recuperación en arranque frío; solo esta última requiere autorización y quiescencia.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--check', action='store_true')
    modes.add_argument('--boot', action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    revision = verify_source()
    contract_path = ADMIN / 'contract.json'
    secure_path(contract_path, False)
    contract = json.loads(contract_path.read_text())
    require(contract['schema'] == 'NETLAB360_S08_AUTONOMOUS_PREPARATION_V1', 'CONTRACT_SCHEMA_INVALID')
    require(contract['revision'] == revision and contract['marker_paths'] == MARKERS, 'CONTRACT_MISMATCH')
    require(set(contract['markers_sha256']) == set(MARKERS), 'MARKER_CATALOG_MISMATCH')
    reference = contract['reference']
    verify_pin(reference)
    verify_unit_manifest(contract['unit_sha256'], contract['dropin_sha256'])
    for name, relative in MARKERS.items():
        path = BOOTSTRAP / relative
        secure_path(path, False)
        expected = contract['markers_sha256'][name]
        require(digest(path) == expected, 'PRIVATE_MARKER_CHANGED:' + name)
        mirror(name, expected)
    status = classify(reference, observe(reference))
    print('AUTONOMOUS_CLASSIFICATION=' + status)
    print('AUTONOMOUS_SOURCE_AND_MARKERS=OK')
    if args.check:
        require(status == 'ACTIVA_REQUIERE_VALIDACION_FUNCIONAL', 'LIVE_REFERENCE_REQUIRED')
        ServiceRecovery(None).check_live()
        print('AUTONOMOUS_CHECK=OK')
        return
    require(contract.get('autonomous_authorized') is True and contract.get('safeguard_confirmed') is True,
            'AUTONOMOUS_AUTHORIZATION_REQUIRED')
    require(status == 'ARRANQUE_FRIO_CANDIDATO', 'COLD_BOOT_REQUIRED')
    verify_quiescent()
    verify_transactions()
    arm = dict(contract, schema='NETLAB360_S08_RECOVERY_ARM_V1', runtime_ready=True, operations_quiescent=True)
    recovery = AutonomousRecovery(arm)
    recovery.apply_network()
    ServiceRecovery(recovery).apply()
    # Revalidamos las copias publicadas y guardamos la referencia del arranque nuevo.
    new = dict(contract)
    new['reference'] = dict(reference, boot_id=boot_id())
    new['markers_sha256'] = {name: digest(BOOTSTRAP / relative) for name, relative in MARKERS.items()}
    for name, expected in new['markers_sha256'].items():
        mirror(name, expected)
    atomic_json(contract_path, new)
    print('RECOVERY_AUTONOMOUS_COMPLETE=OK')


if __name__ == '__main__':
    main()
