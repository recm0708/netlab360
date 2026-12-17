#!/usr/bin/env python3
"""Recuperamos el laboratorio desde una copia administrativa no editable.

Solo el administrador instala y autoriza esta modalidad. La comprobación
no aplica acciones de red; el arranque solo reanuda etapas acreditadas.
"""

import argparse
from contextlib import closing, contextmanager
import fcntl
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
from recuperacion_portal import publish as publish_portal, start_early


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
    pattern = r'^(netlab360-s06-hq-|netlab360-s07-(wan-rescue-|ospf-[0-9a-f]{32}|http-rescue-)|nl360-s05-(lacp-s1-rescate-|sdn-port-a-rescate-)|netlab360-s08-rfc-guard-|netlab360-s08-rfc-(execute|identity)@)'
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


# Conservamos un punto de control administrativo independiente del contrato.
# Una interrupción no autoriza reconstruir recursos parcialmente modificados.
def progress_path():
    directory = ADMIN / "state"
    secure_path(directory, True)
    return directory / "recovery-progress.json"

def load_progress():
    path = progress_path()
    if not path.exists() and not path.is_symlink():
        return None
    secure_path(path, False)
    record = json.loads(path.read_text())
    require(isinstance(record, dict), "RECOVERY_PROGRESS_INVALID")
    return record

def save_progress(record):
    atomic_json(progress_path(), record)

def clear_progress():
    path = progress_path()
    secure_path(path, False)
    path.unlink()
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)

@contextmanager
def boot_lock():
    """Serializamos las recuperaciones mediante un bloqueo administrativo exclusivo y verificamos su propiedad antes de adquirirlo."""
    directory = ADMIN / "state"
    secure_path(directory, True)
    path = directory / "recovery-execution.lock"
    fd = os.open(
        path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600
    )
    try:
        secure_path(path, False)
        info = os.fstat(fd)
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == info.st_gid == 0
            and info.st_nlink == 1
            and stat.S_IMODE(info.st_mode) == 0o600,
            "RECOVERY_LOCK_INVALID",
        )
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)

def verify_markers(contract):
    require(
        set(contract["markers_sha256"]) == set(MARKERS),
        "MARKER_CATALOG_MISMATCH",
    )
    for name, relative in MARKERS.items():
        path = BOOTSTRAP / relative
        secure_path(path, False)
        expected = contract["markers_sha256"][name]
        require(
            digest(path) == expected,
            "PRIVATE_MARKER_CHANGED:" + name,
        )
        mirror(name, expected)

def next_contract(contract, hashes, current_boot):
    """Construimos el contrato siguiente conservando las identidades y sustituyendo únicamente la referencia de arranque y los marcadores acreditados."""
    require(
        set(hashes) == set(MARKERS)
        and all(
            isinstance(value, str)
            and re.fullmatch(r"[0-9a-f]{64}", value)
            for value in hashes.values()
        ),
        "RECOVERY_CHECKPOINT_MARKERS_INVALID",
    )
    result = dict(contract)
    result["reference"] = dict(
        contract["reference"], boot_id=current_boot
    )
    result["markers_sha256"] = dict(hashes)
    return result

def checkpoint_contract(record, current, current_boot):
    """Contrastamos los contratos anterior y siguiente para impedir reanudaciones de etapas parciales, revisiones ajenas o arranques no conciliados."""
    require(
        record.get("schema") == "NETLAB360_RECOVERY_PROGRESS_V1",
        "RECOVERY_PROGRESS_SCHEMA_INVALID",
    )
    require(
        record.get("phase") == "NETWORK_READY",
        "RECOVERY_PARTIAL_NETWORK_REVIEW_REQUIRED",
    )

    previous = record["previous_contract"]
    following = record["next_contract"]
    recorded_boot = record["boot_id"]

    require(
        previous["reference"]["boot_id"] != recorded_boot,
        "RECOVERY_CHECKPOINT_BOOT_INVALID",
    )
    require(
        current == previous or current == following,
        "RECOVERY_CHECKPOINT_CONTRACT_MISMATCH",
    )
    require(
        following == next_contract(
            previous, following["markers_sha256"], recorded_boot
        ),
        "RECOVERY_CHECKPOINT_CONTENT_INVALID",
    )
    require(
        recorded_boot == current_boot or current == following,
        "RECOVERY_CHECKPOINT_PREVIOUS_BOOT_UNCOMMITTED",
    )
    return following

def verify_live_network(recovery):
    # Verificamos primero la gestión y la identidad de la topología antes de
    # aceptar la disponibilidad de los dominios y sus controles SDN.
    recovery.verify_management()
    recovery.verify_router_identity()
    recovery.verify_router_pin()
    wait_ready("baseline")
    wait_ready("ha")

    # Importamos solo el constructor SDN de la fuente protegida.
    import importlib.util
    path = SOURCE / "scripts/laboratorio/s05_sdn_ovs_faucet_aislado.py"
    spec = importlib.util.spec_from_file_location(
        "netlab360_sdn_live_recovery", path
    )
    require(
        spec is not None and spec.loader is not None,
        "SDN_MODULE_INVALID",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    require(
        module.ovs("get-controller", module.BRIDGE)
        == f"tcp:127.0.0.1:{module.CONTROL_PORT}",
        "SDN_CONTROLLER_MISMATCH",
    )
    require(
        module.ovs(
            "get", "Bridge", module.BRIDGE,
            "other_config:datapath-id"
        ).strip('"') == module.DPID,
        "SDN_DPID_MISMATCH",
    )
    require(
        module.ovs(
            "get", "Bridge", module.BRIDGE, "fail_mode"
        ).strip('"') == "secure",
        "SDN_FAIL_MODE_MISMATCH",
    )
    module.status()
    print("RECOVERY_LIVE_NETWORK=OK")

def start_services(recovery):
    # systemctl start no reinicia una unidad que ya está activa.
    # Repetimos solo el plan de servicios ante una espera agotada.
    try:
        ServiceRecovery(recovery).apply()
    except RuntimeError as exc:
        if not str(exc).startswith("RECOVERY_READINESS_TIMEOUT:"):
            raise

        verify_transactions()
        recovery.verify_management()
        print("RECOVERY_SERVICE_RETRY=1/1")
        ServiceRecovery(recovery).apply()

class AutonomousRecovery(GuidedRecovery):
    """Reutilizamos las acciones aceptadas y conciliamos los marcadores por etapa."""

    def preserve_state(self):
        """Iniciamos el portal únicamente después de la guarda fría y de custodiar los marcadores."""
        super().preserve_state()
        start_early()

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


def run_recovery(args):
    # Contrastamos la fuente protegida, el contrato y la referencia
    # operacional antes de clasificar el estado o autorizar la recuperación.
    revision = verify_source()
    contract_path = ADMIN / "contract.json"
    secure_path(contract_path, False)
    contract = json.loads(contract_path.read_text())

    require(
        contract["schema"] == "NETLAB360_S08_AUTONOMOUS_PREPARATION_V1",
        "CONTRACT_SCHEMA_INVALID",
    )
    require(
        contract["revision"] == revision
        and contract["marker_paths"] == MARKERS,
        "CONTRACT_MISMATCH",
    )

    reference = contract["reference"]
    current_boot = boot_id()

    verify_pin(reference)
    verify_unit_manifest(
        contract["unit_sha256"], contract["dropin_sha256"]
    )

    status = classify(reference, observe(reference))
    print("AUTONOMOUS_CLASSIFICATION=" + status)

    if args.check:
        verify_markers(contract)
        print("AUTONOMOUS_SOURCE_AND_MARKERS=OK")
        require(
            status == "ACTIVA_REQUIERE_VALIDACION_FUNCIONAL",
            "LIVE_REFERENCE_REQUIRED",
        )
        ServiceRecovery(None).check_live()
        print("AUTONOMOUS_CHECK=OK")
        return

    require(
        contract.get("autonomous_authorized") is True
        and contract.get("safeguard_confirmed") is True,
        "AUTONOMOUS_AUTHORIZATION_REQUIRED",
    )

    verify_transactions()

    arm = dict(
        contract,
        schema="NETLAB360_S08_RECOVERY_ARM_V1",
        runtime_ready=True,
        operations_quiescent=True,
    )
    recovery = AutonomousRecovery(arm)

    record = load_progress()

    # Conciliamos cualquier punto de recuperación persistente antes de
    # continuar con el contrato operacional.
    if record is not None:
        following = checkpoint_contract(
            record, contract, current_boot
        )
        verify_markers(following)

        # Reanudamos el arranque actual únicamente después de verificar la
        # red, los servicios y el contrato siguiente.
        if record["boot_id"] == current_boot:
            require(
                status == "ACTIVA_REQUIERE_VALIDACION_FUNCIONAL",
                "RECOVERY_CHECKPOINT_NETWORK_INCOMPLETE",
            )

            verify_live_network(recovery)
            start_services(recovery)
            verify_markers(following)
            atomic_json(contract_path, following)
            clear_progress()

            print("RECOVERY_RESUMED_FROM_CHECKPOINT=OK")
            print("RECOVERY_AUTONOMOUS_COMPLETE=OK")
            return

        # Solo retiramos un registro de un arranque anterior
        # cuando el contrato siguiente ya fue publicado.
        require(
            status == "ARRANQUE_FRIO_CANDIDATO",
            "RECOVERY_PREVIOUS_CHECKPOINT_STATE_INVALID",
        )
        require(
            contract == following,
            "RECOVERY_PREVIOUS_CHECKPOINT_UNCOMMITTED",
        )
        clear_progress()

    verify_markers(contract)
    print("AUTONOMOUS_SOURCE_AND_MARKERS=OK")

    # Una activación administrativa en el mismo arranque no
    # necesita repetir la construcción si todo sigue vigente.
    if (
        status == "ACTIVA_REQUIERE_VALIDACION_FUNCIONAL"
        and reference["boot_id"] == current_boot
    ):
        verify_live_network(recovery)
        ServiceRecovery(recovery).check_live()
        print("RECOVERY_ALREADY_ACTIVE=OK")
        return

    require(
        status == "ARRANQUE_FRIO_CANDIDATO",
        "COLD_BOOT_REQUIRED",
    )

    verify_quiescent()

    save_progress({
        "schema": "NETLAB360_RECOVERY_PROGRESS_V1",
        "phase": "NETWORK_STARTED",
        "boot_id": current_boot,
        "previous_contract": contract,
    })

    recovery.apply_network()

    following = next_contract(
        contract,
        {
            name: digest(BOOTSTRAP / relative)
            for name, relative in MARKERS.items()
        },
        current_boot,
    )

    verify_markers(following)

    save_progress({
        "schema": "NETLAB360_RECOVERY_PROGRESS_V1",
        "phase": "NETWORK_READY",
        "boot_id": current_boot,
        "previous_contract": contract,
        "next_contract": following,
    })

    print("RECOVERY_NETWORK_CHECKPOINT=COMMITTED")

    start_services(recovery)
    verify_markers(following)
    atomic_json(contract_path, following)
    clear_progress()

    print("RECOVERY_AUTONOMOUS_COMPLETE=OK")

def main():
    # Separamos la comprobación del arranque protegido y mantenemos el portal
    # bloqueado cuando falla la recuperación.
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--check", action="store_true")
    modes.add_argument("--boot", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)

    if args.check:
        run_recovery(args)
    else:
        with boot_lock():
            try:
                run_recovery(args)
                publish_portal('READY')
            except Exception:
                # Conservamos el bloqueo aunque una etapa posterior no pueda recuperarse.
                publish_portal('FAILED')
                raise

if __name__ == '__main__':
    main()
