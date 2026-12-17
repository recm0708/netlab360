"""Recuperamos servicios sin ampliar sus privilegios."""

import hashlib
import json
from pathlib import Path
import re
import stat
import subprocess
import time

from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener

from recuperacion_servicios import STAGES, dispatch_services
from recuperacion_unidades import TEMPLATE
from reconstruir import OBSERVABILITY, HA_SERVICES


UNITS_S08 = tuple(
    unit for _, units in STAGES for unit in units
)

TEMPLATES = (
    TEMPLATE,
    'netlab360-s08-rfc-identity@.service',
    'netlab360-s08-rfc-execute@.service',
)

UNITS_ALL = (
    *OBSERVABILITY,
    *HA_SERVICES,
    *UNITS_S08,
    *TEMPLATES,
)

PROBES = {
    "hq-s1-icmp",
    "hq-s2-icmp",
    "s2-hq-icmp",
    "s2-hq-tcp",
    "s2-hq-http",
}

JOB = "netlab360-s08-blackbox"
BACKEND_JOB = "netlab360-s08-backends"
BACKENDS = {"s2-backend-hq", "s2-backend-s1"}

RUNTIME = (
    (
        "/run/netlab360-s08-observacion",
        "root", "netlab360-s08-worker", "750",
    ),
    (
        "/run/netlab360-s08-observacion/hq",
        "netlab360-s08-worker",
        "netlab360-s08-worker", "700",
    ),
    (
        "/run/netlab360-s08-observacion/s2",
        "netlab360-s08-worker",
        "netlab360-s08-worker", "700",
    ),
)

OPEN = build_opener(ProxyHandler({}))


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def read(*argv):
    return subprocess.check_output(
        argv, text=True, timeout=30
    ).strip()


def get_bytes(port, path):

    with OPEN.open(
        f"http://127.0.0.1:{port}{path}",
        timeout=8,
    ) as response:
        raw = response.read(2_000_001)

    require(
        len(raw) <= 2_000_000,
        "HTTP_RESPONSE_LIMIT",
    )

    return raw


def get_json(port, path):
    return json.loads(get_bytes(port, path))


# Acotamos la espera con reloj monotónico; solo repetimos comprobaciones de disponibilidad, no las acciones que crean recursos.
def wait_for(check, timeout=90):

    deadline = time.monotonic() + timeout
    last = "CONDITION_FALSE"

    # Repetimos la comprobación hasta el plazo monotónico y retenemos la clase del último error para el diagnóstico.
    while time.monotonic() < deadline:

        try:
            if check():
                return

        except (
            OSError,
            ValueError,
            RuntimeError,
            KeyError,
            subprocess.SubprocessError,
        ) as exc:
            last = type(exc).__name__

        time.sleep(2)

    raise RuntimeError(
        "RECOVERY_READINESS_TIMEOUT:" + last
    )


def unit_active(unit):

    return read(
        "systemctl", "show", unit,
        "-p", "ActiveState", "--value",
    ) == "active"


# Exigimos un objetivo base y cinco sondas con identidades exactas y salud UP; una API disponible no basta.
def prometheus_ready():
    """Validamos los destinos reales de ambos grupos de sondas y el exportador."""

    response = get_json(9091, "/api/v1/targets")

    if response.get("status") != "success":
        return False

    rows = response["data"]["activeTargets"]

    base = [
        row for row in rows
        if row["labels"].get("job")
        == "netlab360-s04-multisede"
    ]

    probes = [
        row for row in rows
        if row["labels"].get("job") == JOB
    ]

    # Las sondas de backend se comprueban aparte; no modificamos el catálogo histórico de SLO.
    backends = [row for row in rows if row["labels"].get("job") == BACKEND_JOB]
    return (
        len(base) == 1
        and len(probes) == len(PROBES)
        and len(backends) == len(BACKENDS)
        and {row["labels"].get("probe_id") for row in backends} == BACKENDS
        and {
            row["labels"].get("probe_id")
            for row in probes
        } == PROBES
        and all(
            row["health"] == "up"
            for row in base + probes + backends
        )
    )


def prom_query(expression):

    query = urlencode({"query": expression})

    response = get_json(
        9091, "/api/v1/query?" + query
    )

    require(
        response.get("status") == "success",
        "PROMETHEUS_QUERY_FAILED",
    )

    return response["data"]["result"]


def valid_probe_rows(rows, predicate, expected=PROBES):
    """Contrastamos el inventario exacto del grupo y el valor de cada medida."""

    return (
        len(rows) == len(expected)
        and {
            row["metric"].get("probe_id")
            for row in rows
        } == expected
        and all(
            predicate(float(row["value"][1]))
            for row in rows
        )
    )


# Verificamos éxito de cada sonda y antigüedad de su muestra; rechazamos datos históricos o excesivamente futuros.
def probes_ready():

    # Exigimos observación independiente y vigente de ambos grupos, sin sustituir medidas ausentes.
    for job, expected in ((JOB, PROBES), (BACKEND_JOB, BACKENDS)):
        metric = 'probe_success{job="' + job + '"}'
        if not valid_probe_rows(prom_query(metric), lambda value: value == 1, expected):
            return False
        stamps = prom_query("timestamp(" + metric + ")")
        now = time.time()
        if not valid_probe_rows(stamps, lambda value: -5 <= now - value <= 45, expected):
            return False
    return True


def alerting_ready():

    # El receptor utiliza texto plano, no JSON.
    receiver = get_bytes(
        9193, "/healthz"
    ).strip()

    response = get_json(
        9091, "/api/v1/alertmanagers"
    )

    if response.get("status") != "success":
        return False

    targets = response["data"]["activeAlertmanagers"]

    return (
        receiver == b"OK"
        and len(targets) == 1
        and targets[0]["url"]
        == "http://127.0.0.1:9093/api/v2/alerts"
    )



CONSOLE_UNIT = "netlab360-s08-console.service"

CONSOLE_DROPIN = (
    "/etc/systemd/system/"
    "netlab360-s08-console.service.d/"
    "50-supervised-rfc.conf"
)


def effective_unit(unit, expected_dropins=()):
    """Contrastamos la definición y sus complementos autorizados."""

    path = Path("/etc/systemd/system") / unit

    # La plantilla debe proceder exclusivamente de su archivo autorizado; las demás unidades deben coincidir también con los drop-ins esperados.
    if unit in TEMPLATES:

        require(
            not expected_dropins,
            "TEMPLATE_DROPINS_NOT_ALLOWED",
        )

        raw = read(
            "sudo", "-n", "systemctl", "cat", unit,
        )

        headers = [
            line[2:]
            for line in raw.splitlines()
            if line.startswith("# /")
        ]

        require(
            headers == [str(path)],
            "TEMPLATE_EFFECTIVE_PATH_INVALID",
        )

    else:

        require(
            read(
                "systemctl", "show", unit,
                "-p", "FragmentPath", "--value",
            ) == str(path),
            "EFFECTIVE_UNIT_MISMATCH:" + unit,
        )

        actual = read(
            "systemctl", "show", unit,
            "-p", "DropInPaths", "--value",
        ).split()

        require(
            actual == list(expected_dropins),
            "UNREVIEWED_DROPINS:" + unit,
        )

    return path


def protected_metadata(path):
    """Consultamos metadatos sin modificar los permisos de acceso."""

    raw = read(
        "sudo", "-n", "/usr/bin/stat",
        "-c", "%f %u %g", "--", str(path),
    )

    mode, uid, gid = raw.split()

    return int(mode, 16), int(uid), int(gid)


def verify_definition(path, expected_hash):
    """Verificamos rutas, propietarios, permisos y contenido protegido."""

    path = Path(path)

    require(
        read(
            "sudo", "-n", "/usr/bin/realpath",
            "-e", "--", str(path),
        ) == str(path),
        "UNIT_PATH_NOT_CANONICAL:" + str(path),
    )

    mode, uid, gid = protected_metadata(path)

    require(
        stat.S_ISREG(mode)
        and uid == gid == 0
        and not mode & 0o022,
        "UNIT_OWNERSHIP_INVALID:" + str(path),
    )

    # Comprobamos también los directorios que contienen la definición.
    # No concedemos acceso directo al usuario operador.
    for parent in path.parents:

        mode, uid, gid = protected_metadata(parent)

        require(
            stat.S_ISDIR(mode)
            and uid == gid == 0
            and not mode & 0o022,
            "UNIT_PARENT_INSECURE:" + str(parent),
        )

    require(
        isinstance(expected_hash, str)
        and re.fullmatch(r"[0-9a-f]{64}", expected_hash),
        "UNIT_HASH_INVALID",
    )

    content = subprocess.check_output(
        ["sudo", "-n", "cat", str(path)],
        timeout=15,
    )

    require(
        hashlib.sha256(content).hexdigest() == expected_hash,
        "UNIT_CONTENT_CHANGED:" + str(path),
    )


# Exigimos las 29 unidades y el único complemento de consola autorizado; contrastamos rutas efectivas y contenido.
def verify_unit_manifest(manifest, dropins=None):

    require(
        set(manifest) == set(UNITS_ALL),
        "UNIT_MANIFEST_INCOMPLETE",
    )

    require(
        isinstance(dropins, dict)
        and set(dropins) == {CONSOLE_DROPIN},
        "DROPIN_MANIFEST_INVALID",
    )

    for unit in UNITS_ALL:

        expected = (
            (CONSOLE_DROPIN,)
            if unit == CONSOLE_UNIT else ()
        )

        path = effective_unit(unit, expected)

        verify_definition(path, manifest[unit])

    verify_definition(
        Path(CONSOLE_DROPIN),
        dropins[CONSOLE_DROPIN],
    )


# Antes de aplicar exigimos inactividad de las unidades concretas; la plantilla no se inicia ni se instancia para verificarla.
def verify_quiescent():

    for unit in UNITS_ALL:

        if unit in TEMPLATES:
            continue

        state = read(
            "systemctl", "show", unit,
            "-p", "ActiveState", "--value",
        )

        require(
            state == "inactive",
            "UNEXPECTED_BOOT_UNIT_STATE:"
            + unit + ":" + state,
        )


# Orquestamos servicios después de recuperar la red y validar sus dependencias; los modos de lectura no inician unidades.
class ServiceRecovery:

    def __init__(self, guided):
        self.guided = guided

    # Solo la aplicación crea directorios ausentes del catálogo; rechazamos enlaces y propietarios o modos divergentes.
    def verify_runtime(self, create=False):

        for path, user, group, mode in RUNTIME:

            exists = subprocess.run(
                ["sudo", "-n", "test", "-e", path]
            ).returncode == 0

            symbolic = subprocess.run(
                ["sudo", "-n", "test", "-L", path]
            ).returncode == 0

            require(
                not symbolic,
                "RUNTIME_SYMLINK:" + path,
            )

            if not exists and create:

                subprocess.run([
                    "sudo", "-n", "install", "-d",
                    "-o", user, "-g", group,
                    "-m", "0" + mode, path,
                ], check=True, timeout=30)

            metadata = read(
                "sudo", "-n", "stat", "-c",
                "%U:%G %a %F", path,
            )

            require(
                metadata
                == f"{user}:{group} {mode} directory",
                "RUNTIME_PERMISSIONS_CHANGED:" + path,
            )

    def verify_installed_units(self):

        verify_unit_manifest(
            self.guided.arm["unit_sha256"],
            self.guided.arm["dropin_sha256"],
        )

    # Limitamos el inicio a las unidades S08 previstas y comprobamos su disponibilidad antes de continuar.
    def start_unit(self, unit):

        require(
            unit in UNITS_S08,
            "UNIT_NOT_IN_CATALOG",
        )

        subprocess.run(
            ["sudo", "-v"],
            check=True,
            timeout=120,
        )

        subprocess.run([
            "sudo", "-n", "systemctl",
            "start", unit,
        ], check=True, timeout=120)

        wait_for(lambda: unit_active(unit))

        print("RECOVERY_UNIT_STARTED=" + unit)

    # Cada etapa exige sus unidades activas y, cuando corresponde, disponibilidad efectiva de sondas, alertas, Grafana o consola.
    def verify_stage(self, stage):

        groups = dict(STAGES)

        require(
            stage in groups,
            "UNKNOWN_SERVICE_STAGE",
        )

        wait_for(
            lambda: all(
                unit_active(unit)
                for unit in groups[stage]
            )
        )

        print("RECOVERY_UNITS_ACTIVE=" + stage)

        # Cada etapa tiene una comprobación funcional propia: sondas y Prometheus, alertas, Grafana o la API de consola.
        if stage == "adquisicion":

            wait_for(prometheus_ready)

            wait_for(probes_ready)

        # Exigimos disponibilidad efectiva del sistema de alertas antes de
        # aceptar esta etapa.
        elif stage == "alertas":

            wait_for(alerting_ready)

        # Contrastamos la disponibilidad de la base de Grafana mediante su
        # contrato HTTP local.
        elif stage == "proveedores":

            wait_for(
                lambda: get_json(
                    3000, "/api/health"
                ).get("database") == "ok"
            )

        elif stage == "consola":

            wait_for(
                lambda: get_json(
                    9140, "/healthz"
                ).get("healthy") is True
            )

        print("RECOVERY_STAGE_OK=" + stage)

    # Contrastamos la salud publicada y los contratos de adquisición; UNKNOWN no autoriza mutaciones ni acredita salud integral.
    def verify_endpoints(self):

        health = get_json(9140, "/healthz")

        require(
            health.get("healthy") is True
            and health.get(
                "network_mutations_authorized"
            ) is False
            and health.get("infrastructure_state")
            == "UNKNOWN",
            "CONSOLE_HEALTH_CONTRACT_INVALID",
        )

        require(
            prometheus_ready(),
            "PROMETHEUS_TARGETS_INVALID",
        )

        require(
            probes_ready(),
            "PROBES_INVALID_OR_STALE",
        )

        require(
            alerting_ready(),
            "ALERTING_DESTINATION_INVALID",
        )

        require(
            get_json(
                3000, "/api/health"
            ).get("database") == "ok",
            "GRAFANA_DB_INVALID",
        )

        print("PROMETHEUS_TARGETS=8/8")
        print("PROMETHEUS_PROBES_FRESH=5/5 | BACKENDS_FRESH=2/2")
        print("ALERT_RECEIVER=OK")
        print("ALERTMANAGER_DESTINATION=OK")
        print("GRAFANA_DATABASE=OK")
        print("CONSOLE_HEALTH=OK")
        print("RECOVERY_ENDPOINTS=OK")

    # Separamos la preparación de runtime y las comprobaciones de la acción de inicio; check_live no consume este plan mutador.
    def handlers(self):

        return {
            "verify_network":
                self.guided.verify_management,
            "verify_runtime_directories":
                lambda: self.verify_runtime(create=True),
            "verify_installed_units":
                self.verify_installed_units,
            "start_unit":
                self.start_unit,
            "verify_stage":
                self.verify_stage,
            "verify_endpoints":
                self.verify_endpoints,
        }

    def apply(self):

        dispatch_services(self.handlers())

        print("RECOVERY_SERVICES=OK")

    def check_live(self):

        self.verify_runtime(create=False)

        for stage, _ in STAGES:
            self.verify_stage(stage)

        self.verify_endpoints()

        print("RECOVERY_LIVE_READ_ONLY=OK")
