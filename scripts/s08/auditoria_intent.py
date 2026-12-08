"""Adquisición delimitada de costos para el supervisor protegido."""

from pathlib import Path
from unittest.mock import patch
import os
import subprocess
import time

import adaptador_frr as frr
import auditoria_costos_rca as audit
import publicar_rca as supervisor

from contrato_rca import decode


SOT_FILENAME = "sot-intent.json"

MAX_SOT_BYTES = 262144


def protected_profile():
    """Leer el SoT instalado por root, nunca el HOME del operador."""

    raw = supervisor.read_protected(
        supervisor.PREFIX / "private",
        SOT_FILENAME,
        MAX_SOT_BYTES,
        0,
        0o600
    )

    return audit.desired(decode(raw))


def guarded_run(ids, *argv):
    """Limitar la auditoría a identidad, gestión y lectura de costos."""

    args = tuple(argv)

    # Reutilizamos las guardas del supervisor para
    # la identidad de los routers y la red de gestión.

    if args in (
        ("ip", "-4", "-o", "addr", "show", "dev", "ens33"),
        ("ip", "-4", "route", "show", "default"),
    ):
        return supervisor.fixed_run(ids, *args)

    if (
        len(args) == 5
        and args[:4] == ("sudo", "-n", "docker", "inspect")
        and args[4] in frr.NAMES.values()
    ):
        return supervisor.fixed_run(ids, *args)

    # La única consulta adicional permitida obtiene
    # configuración; no recibe comandos del portal.

    if not (
        len(args) == 8
        and args[:4] == ("sudo", "-n", "docker", "exec")
        and args[4] in ids.values()
        and args[5:] == ("vtysh", "-c", "show running-config")
    ):
        raise ValueError("INTENT_COMMAND_DENIED")

    result = subprocess.run(
        args[2:],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
        cwd="/",
        env=supervisor.ENV,
        stdin=subprocess.DEVNULL,
    )

    if result.returncode or len(result.stdout) > 262144:
        raise RuntimeError("INTENT_CONFIG_READ_FAILED")

    # La configuración permanece en memoria del proceso.
    # El auditor proyecta únicamente los campos de costos.

    return result.stdout


def collect(deadline=None):
    """Adquirir mediante la identidad privilegiada del supervisor."""

    if os.geteuid() != 0:
        raise RuntimeError("INTENT_SUPERVISOR_REQUIRED")

    def check_deadline():
        if deadline is not None and time.monotonic() >= deadline:
            raise RuntimeError("INTENT_ACQUISITION_DEADLINE")

    check_deadline()

    ids = supervisor.ownership()
    wanted = protected_profile()

    def bounded_run(*args):
        check_deadline()
        result = guarded_run(ids, *args)
        check_deadline()
        return result

    with patch.object(
        frr,
        "run",
        side_effect=bounded_run
    ):
        result = audit.collect_profile(wanted, ids)

    check_deadline()

    return result
