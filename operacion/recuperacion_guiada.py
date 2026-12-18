#!/usr/bin/env python3
"""Recuperamos una instalación existente mediante acciones delimitadas.

El modo de comprobación no ejecuta cambios.
La aplicación requiere una autorización administrativa persistente,
un nuevo arranque y una salvaguarda explícitamente confirmada.
"""

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from recuperacion_contexto import protected_context, protected_revision
from recuperacion_preflight import classify
from recuperacion_red import (
    MARKERS,
    ROUTERS,
    dispatch,
)
from reconstruir import wait_ready
from recuperacion_runtime import (
    ServiceRecovery,
    verify_unit_manifest,
    verify_quiescent,
    wait_for,
)


REPO = Path(__file__).resolve().parents[1]
BOOTSTRAP = Path.home() / "netlab360-bootstrap"

ARM = Path(
    "/var/lib/netlab360/s08-recovery/armed.json"
)

PIN = Path(
    "/var/lib/netlab360/s07-preflight/router-pin.json"
)

FAUCET = "nl360-s05-faucet"

EXPECTED_CONTAINERS = {*ROUTERS, FAUCET}


def require(condition, reason):
    """Interrumpimos ante una condición no acreditada."""

    if not condition:
        raise RuntimeError(reason)


def read(*argv):

    return subprocess.check_output(
        argv,
        cwd=REPO,
        text=True,
        timeout=30,
    ).strip()


def root(*argv):

    return read("sudo", "-n", *argv)


def execute(argv, *, timeout=600):
    """Ejecutamos exclusivamente acciones del catálogo interno."""

    subprocess.run(
        ["sudo", "-v"],
        check=True,
        timeout=120,
    )

    print(
        "ACCION=" + " ".join(argv),
        flush=True,
    )

    subprocess.run(
        argv,
        cwd=REPO,
        check=True,
        timeout=timeout,
    )


# Calculamos la huella del marcador únicamente después de verificar que es un archivo regular con ruta canónica y sin enlace simbólico.
def digest(path):

    require(
        path.is_file() and not path.is_symlink(),
        "MARKER_FILE_INVALID",
    )

    require(
        path.resolve() == path,
        "MARKER_PATH_NOT_CANONICAL",
    )

    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


def boot_id():

    return Path(
        "/proc/sys/kernel/random/boot_id"
    ).read_text().strip()


# Contrastamos la interfaz de gestión y la única ruta por defecto con la referencia; no modificamos la red del anfitrión.
def management(expected):

    addresses = json.loads(read(
        "ip", "-j", "-4", "addr", "show",
        "dev", "ens33",
    ))

    routes = json.loads(read(
        "ip", "-j", "-4", "route",
        "show", "default",
    ))

    return (
        read("hostname") == expected["hostname"]
        and len(addresses) == 1
        and any(
            f"{item['local']}/{item['prefixlen']}"
            == expected["management_ip"]
            for item in addresses[0]["addr_info"]
        )
        and len(routes) == 1
        and routes[0].get("dev") == "ens33"
        and routes[0].get("gateway")
        == expected["management_gateway"]
    )


def observe(expected):
    """Adquirimos identidades y recursos sin modificarlos."""

    ids = root(
        "docker", "ps", "-aq"
    ).splitlines()

    rows = (
        json.loads(
            root("docker", "inspect", *ids)
        )
        if ids else []
    )

    containers = {}

    # Inventariamos los contenedores y comprobamos identidad y estado de los recursos esperados antes de recuperarlos.
    for row in rows:

        name = row["Name"].lstrip("/")

        # Solo los contenedores esperados están sujetos a las comprobaciones de propiedad y política de reinicio del laboratorio.
        if name in EXPECTED_CONTAINERS:

            labels = row["Config"].get("Labels") or {}

            # Faucet y los routers tienen contratos de propiedad distintos; no se acepta una etiqueta genérica para ambos.
            if name == FAUCET:

                require(
                    labels.get("netlab360.owner")
                    == "NETLAB360_S05_SDN_V1",
                    "FAUCET_OWNER_MISMATCH",
                )

            else:

                require(
                    labels.get(
                        "com.docker.compose.project"
                    ) == "netlab360-s02-wan"
                    and row["HostConfig"]["NetworkMode"]
                    == "none",
                    "ROUTER_OWNER_MISMATCH",
                )

            require(
                row["HostConfig"]["RestartPolicy"]["Name"]
                == "no",
                "RESTART_POLICY_CHANGED",
            )

            require(
                not row["State"].get("Paused")
                and not row["State"].get("Restarting"),
                "CONTAINER_STATE_UNSAFE",
            )

        containers[name] = {
            "id": row["Id"],
            "image": row["Image"],
            "running": row["State"]["Running"],
        }

    bridges = {}

    for name in root(
        "ovs-vsctl", "list-br"
    ).splitlines():

        bridges[name] = {
            "owner": root(
                "ovs-vsctl", "get", "Bridge", name,
                "external_ids:netlab360-owner",
            ).strip('"'),
            "ports": root(
                "ovs-vsctl", "list-ports", name
            ).splitlines(),
        }

    return {
        "management_ok": management(expected),
        "boot_id": boot_id(),
        "containers": containers,
        "namespaces": [
            row.split()[0]
            for row in root(
                "ip", "netns", "list"
            ).splitlines()
            if row.strip()
        ],
        "ovs": bridges,
    }


# Exigimos el registro root protegido y las tres identidades originales; no reinscribimos routers durante la recuperación.
def verify_pin(expected):

    meta = root(
        "stat", "-c", "%U:%G %a %F",
        str(PIN),
    )

    require(
        meta == "root:root 600 regular file",
        "PIN_PERMISSIONS_INVALID",
    )

    pin = json.loads(root("cat", str(PIN)))

    require(
        pin["schema"]
        == "NETLAB360_S07_ROUTER_PIN_V1",
        "PIN_SCHEMA_INVALID",
    )

    wanted = {
        site: expected["containers"][
            "nl360-s02-r-" + site.lower()
        ]["id"]
        for site in ("HQ", "S1", "S2")
    }

    require(
        pin["ids"] == wanted,
        "PIN_IDENTITIES_CHANGED",
    )


def read_arm():
    """Leemos una autorización propiedad exclusiva de root."""

    require(
        root(
            "stat", "-c", "%U:%G %a %F",
            str(ARM.parent),
        ) == "root:root 700 directory",
        "ARM_DIRECTORY_INSECURE",
    )

    require(
        root(
            "stat", "-c", "%U:%G %a %F",
            str(ARM),
        ) == "root:root 600 regular file",
        "ARM_FILE_INSECURE",
    )

    return json.loads(root("cat", str(ARM)))


def archive_marker(source, destination, expected_hash):
    """Custodiamos el marcador sin sobreescribir otra copia."""

    require(
        digest(source) == expected_hash,
        "MARKER_HASH_MISMATCH",
    )

    require(
        not destination.exists()
        and not destination.is_symlink(),
        "MARKER_ARCHIVE_EXISTS",
    )

    # Conservamos una copia íntegra antes de retirar el
    # marcador del directorio que consume el constructor.

    with destination.open("xb") as handle:

        handle.write(source.read_bytes())

        handle.flush()
        os.fsync(handle.fileno())

    require(
        digest(destination) == expected_hash
        and digest(source) == expected_hash,
        "MARKER_COPY_MISMATCH",
    )

    source.unlink()


class GuidedRecovery:

    """Conectamos los manejadores del catálogo de recuperación."""

    def __init__(self, arm):

        self.arm = arm
        self.expected = arm["reference"]

        self.attempt = (
            BOOTSTRAP / "s08/recuperacion-intentos"
            / boot_id()
        )

    def cold_boot_guard(self):

        # El modo ordinario sigue exigiendo operador, Git limpio y revisión exacta.
        # El modo administrativo solo acepta la fuente protegida y su inventario.
        if protected_context(REPO):
            require(
                protected_revision(REPO) == self.arm["revision"],
                "PROTECTED_REVISION_MISMATCH",
            )
        else:
            require(os.geteuid() != 0, "OPERATOR_REQUIRED")
            require(
                REPO == Path.home() / "proyectos/netlab360",
                "REPOSITORY_PATH_INVALID",
            )
            require(
                read("git", "rev-parse", "HEAD") == self.arm["revision"],
                "REVISION_MISMATCH",
            )
            require(not read("git", "status", "--porcelain"), "REPOSITORY_DIRTY")

        require(
            self.arm["safeguard_confirmed"] is True
            and self.arm["runtime_ready"] is True
            and self.arm["operations_quiescent"] is True,
            "ADMINISTRATIVE_PRECONDITIONS_REQUIRED",
        )

        require(
            set(self.expected["containers"])
            == EXPECTED_CONTAINERS,
            "REFERENCE_CONTAINERS_INVALID",
        )

        require(
            set(self.arm["markers_sha256"]) == set(MARKERS),
            "MARKER_MANIFEST_INVALID",
        )

        state = classify(
            self.expected,
            observe(self.expected),
        )

        require(
            state == "ARRANQUE_FRIO_CANDIDATO",
            "COLD_BOOT_REQUIRED:" + state,
        )

        verify_pin(self.expected)

        for name, relative in MARKERS.items():

            require(
                digest(BOOTSTRAP / relative)
                == self.arm["markers_sha256"][name],
                "MARKER_CHANGED:" + name,
            )

        require(
            not self.attempt.exists()
            and not self.attempt.is_symlink(),
            "ATTEMPT_ALREADY_EXISTS",
        )

        verify_unit_manifest(
            self.arm["unit_sha256"],
            self.arm["dropin_sha256"],
        )

        verify_quiescent()

        print("RECOVERY_COLD_BOOT_GUARD=OK")

    # Creamos una custodia exclusiva por boot ID y comprobamos cada copia antes de retirar marcadores en las acciones siguientes.
    def preserve_state(self):

        self.attempt.mkdir(
            parents=True,
            mode=0o700,
            exist_ok=False,
        )

        custody = self.attempt / "custodia"
        custody.mkdir(mode=0o700)

        retired = self.attempt / "retirados"
        retired.mkdir(mode=0o700)

        for name, relative in MARKERS.items():

            source = BOOTSTRAP / relative

            dest = custody / (name + ".json")

            shutil.copy2(source, dest)

            require(
                digest(dest)
                == self.arm["markers_sha256"][name],
                "CUSTODY_MISMATCH:" + name,
            )

        print("RECOVERY_MARKERS_CUSTODY=7/7")

    # Reclasificamos justo antes del inicio y usamos exclusivamente los identificadores existentes, sin crear contenedores nuevos.
    def start_existing_routers(self, *names):

        require(
            tuple(names) == ROUTERS,
            "ROUTER_CATALOG_INVALID",
        )

        state = observe(self.expected)

        require(
            classify(self.expected, state)
            == "ARRANQUE_FRIO_CANDIDATO",
            "CONTAINERS_CHANGED_BEFORE_START",
        )

        ids = [
            self.expected["containers"][name]["id"]
            for name in names
        ]

        execute([
            "sudo", "-n", "docker", "start", *ids
        ])

    # Comprobamos ID, imagen y estado de cada router, el pin protegido y la disponibilidad de FRR antes de reconstruir enlaces.
    def verify_router_identity(self):

        state = observe(self.expected)

        for name in ROUTERS:

            row = state["containers"][name]
            reference = self.expected["containers"][name]

            require(
                row["id"] == reference["id"]
                and row["image"] == reference["image"]
                and row["running"] is True,
                "ROUTER_IDENTITY_CHANGED",
            )

        verify_pin(self.expected)

        def frr_ready():

            return all(
                "FRRouting" in root(
                    "docker", "exec", name,
                    "vtysh", "-c", "show version",
                )
                for name in ROUTERS
            )

        wait_for(frr_ready)

        print("RECOVERY_ROUTER_IDENTITIES=3/3")

    # Archivamos solo el marcador autorizado por el catálogo, excepto SDN, contrastando la huella registrada al armar la recuperación.
    def archive(self, name, relative):

        require(
            MARKERS.get(name) == relative
            and name != "SDN",
            "MARKER_CATALOG_INVALID",
        )

        archive_marker(
            BOOTSTRAP / relative,
            self.attempt / "retirados" / (name + ".json"),
            self.arm["markers_sha256"][name],
        )

        print("RECOVERY_MARKER_ARCHIVED=" + name)

    def custody(self, name, relative):

        require(
            name == "SDN"
            and MARKERS[name] == relative,
            "SDN_MARKER_CATALOG_INVALID",
        )

        require(
            digest(BOOTSTRAP / relative)
            == self.arm["markers_sha256"][name],
            "SDN_MARKER_CHANGED",
        )

    # Cargamos el constructor SDN del repositorio seleccionado; reutilizamos el controlador fijado por la referencia en lugar de crearlo.
    def recover_sdn(self):

        source = (
            REPO
            / "scripts/laboratorio/"
            / "s05_sdn_ovs_faucet_aislado.py"
        )

        spec = importlib.util.spec_from_file_location(
            "netlab360_sdn_recovery",
            source,
        )

        require(
            spec is not None and spec.loader is not None,
            "SDN_MODULE_INVALID",
        )

        module = importlib.util.module_from_spec(spec)

        spec.loader.exec_module(module)

        subprocess.run(
            ["sudo", "-v"],
            check=True,
        )

        module.recover_existing(
            self.expected["containers"][FAUCET]["id"]
        )

    # El preflight debe confirmar identidad y configuración MET sin autorizar ejecución RFC ni mutaciones de red.
    def verify_router_pin(self):

        verify_pin(self.expected)

        result = json.loads(root(
            "/usr/bin/python3", "-I",
            "/usr/local/libexec/netlab360/s07-preflight.py",
            "check",
        ))

        require(
            result.get("ok") is True
            and result.get("identity_verified") is True
            and result.get("configuration_status") == "MET"
            and result.get("execution_authorized") is False
            and result.get("network_mutations_authorized")
            is False,
            "RFC_PREFLIGHT_INVALID",
        )

    def verify_management(self):

        state = observe(self.expected)

        require(
            classify(self.expected, state)
            == "ACTIVA_REQUIERE_VALIDACION_FUNCIONAL",
            "RECOVERY_INFRASTRUCTURE_INCOMPLETE",
        )

        print("RECOVERY_INFRASTRUCTURE=4/21")

    # Vinculamos el catálogo cerrado con los manejadores de custodia, ejecución y lectura; el dispatcher rechaza los faltantes.
    def handlers(self):

        return {
            "cold_boot_guard": self.cold_boot_guard,
            "preserve_state": self.preserve_state,
            "start_existing_routers":
                self.start_existing_routers,
            "verify_router_identity":
                self.verify_router_identity,
            "archive_marker": self.archive,
            "custody_marker": self.custody,
            "recover_existing_sdn": self.recover_sdn,
            "verify_router_pin": self.verify_router_pin,
            "verify_management": self.verify_management,
            "command": lambda *argv: execute(list(argv)),
            "wait": wait_ready,
        }

    def apply_network(self):

        dispatch(self.handlers())

        print("RECOVERY_NETWORK=OK")



# Separamos las consultas de la aplicación: solo esta última admite confirmación de salvaguarda y exige autorización del operador.
def main():

    parser = argparse.ArgumentParser(
        description=__doc__
    )

    mode = parser.add_mutually_exclusive_group(
        required=True
    )

    mode.add_argument(
        "--check", type=Path,
        metavar="REFERENCE_JSON",
    )

    mode.add_argument(
        "--check-services",
        action="store_true",
    )

    mode.add_argument(
        "--apply",
        action="store_true",
    )

    parser.add_argument(
        "--confirm-safeguard",
        action="store_true",
    )

    args = parser.parse_args()

    require(
        args.confirm_safeguard == args.apply,
        "INVALID_SAFEGUARD_CONFIRMATION",
    )

    if args.check_services:

        ServiceRecovery(None).check_live()

        print("RECOVERY_APPLIED=NO")
        return

    # La aplicación guiada exige operador no root, sudo validado y contrato de armado compatible antes de recuperar red y servicios.
    if args.apply:

        require(
            os.geteuid() != 0,
            "OPERATOR_REQUIRED",
        )

        subprocess.run(
            ["sudo", "-v"],
            check=True,
            timeout=120,
        )

        arm = read_arm()

        require(
            arm.get("schema")
            == "NETLAB360_S08_RECOVERY_ARM_V1",
            "ARM_SCHEMA_INVALID",
        )

        recovery = GuidedRecovery(arm)

        recovery.apply_network()

        ServiceRecovery(recovery).apply()

        print("RECOVERY_GUIDED_COMPLETE=OK")
        return

    expected = json.loads(
        args.check.read_text(encoding="utf-8")
    )

    verify_pin(expected)

    result = classify(
        expected,
        observe(expected),
    )

    print("RECOVERY_CLASSIFICATION=" + result)
    print("RECOVERY_APPLIED=NO")
    print("RECOVERY_MUTATIONS=0")

    require(
        result == "ACTIVA_REQUIERE_VALIDACION_FUNCIONAL",
        "REFERENCE_NOT_ACTIVE",
    )


if __name__ == "__main__":
    main()
