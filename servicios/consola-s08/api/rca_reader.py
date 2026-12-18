"""Lectura local y validación de resultados RCA publicados."""

from __future__ import annotations

import errno
import importlib
import importlib.util
import os
from pathlib import Path
import stat
import sys


ROOT = Path(__file__).resolve().parents[3]

PACKAGE = "_netlab360_s08_rca_shared"

DIRECTORY = Path("/run/netlab360-s08-rca")

FILENAME = "diagnostics.json"


def load_contract():
    """Importar los módulos propios en un espacio de nombres aislado."""

    # Creamos un paquete de carga local que comparte las fuentes RCA S07 y S08 sin depender de módulos externos homónimos.
    if PACKAGE not in sys.modules:

        s07 = ROOT / "scripts/s07"
        s08 = ROOT / "scripts/s08"

        spec = importlib.util.spec_from_file_location(
            PACKAGE,
            s07 / "__init__.py",
            submodule_search_locations=[
                str(s07),
                str(s08),
            ],
        )

        if spec is None or spec.loader is None:
            raise ImportError("RCA_PACKAGE_UNAVAILABLE")

        module = importlib.util.module_from_spec(spec)

        sys.modules[PACKAGE] = module

        try:
            spec.loader.exec_module(module)

        except BaseException:

            sys.modules.pop(PACKAGE, None)

            raise

    return importlib.import_module(
        PACKAGE + ".contrato_rca"
    )


contract = load_contract()

events = importlib.import_module(
    PACKAGE + ".contrato_eventos"
)

MAX_BYTES = contract.MAX_BYTES

SCHEMA = "NETLAB360_S08_RCA_RESPONSE_V1"


def check_directory(info, group):
    """Exigir directorio administrativo y grupo propio del portal."""

    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != 0
        or info.st_gid != group
        or stat.S_IMODE(info.st_mode) != 0o750
    ):
        raise ValueError("RCA_DIRECTORY_UNTRUSTED")


def check_file(info, group):
    """Rechazar enlaces, archivos especiales y permisos inseguros."""

    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != 0
        or info.st_gid != group
        or info.st_nlink != 1
        or stat.S_IMODE(info.st_mode) != 0o640
        or not 0 < info.st_size <= MAX_BYTES
    ):
        raise ValueError("RCA_FILE_UNTRUSTED")


def read_snapshot():
    """Abrir una versión protegida y validar el contrato completo."""

    group = os.getegid()

    directory = os.open(
        DIRECTORY,
        os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    )

    # Comprobamos el directorio y abrimos la publicación RCA mediante un descriptor relativo sin seguir enlaces.
    try:

        check_directory(os.fstat(directory), group)

        fd = os.open(
            FILENAME,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=directory
        )

        try:

            check_file(os.fstat(fd), group)

            with os.fdopen(fd, "rb", closefd=False) as stream:

                raw = stream.read(MAX_BYTES + 1)

            return contract.validate(raw)

        finally:

            os.close(fd)

    finally:

        os.close(directory)


def fetch_snapshot():
    """Distinguir indisponibilidad, ausencia e integridad inválida."""

    # Una publicación todavía inexistente se distingue de una fuente inválida o temporalmente inaccesible.
    try:

        return read_snapshot(), "OK"

    except FileNotFoundError:

        return None, "NOT_STARTED"

    except OSError as exc:

        status = (
            "INVALID"
            if exc.errno in (errno.ELOOP, errno.ENOTDIR)
            else "UNAVAILABLE"
        )

        return None, status

    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        OverflowError,
        RecursionError,
    ):

        return None, "INVALID"


def response(snapshot, transport, checked_at):
    """Diferenciar el corte publicado de su vigencia al consultarlo."""

    checked_at = events.utc(checked_at).isoformat()

    result = {
        "schema": SCHEMA,
        "mode": "READ_ONLY_ADVISORY",
        "transport": transport,
        "status": transport,
        "checked_at_utc": checked_at,
        "usable_as_current": False,
        "freshness": None,
        "snapshot": None,
        "current_diagnosis": None,
        "infrastructure_state": "UNKNOWN",
        "ground_truth": "UNKNOWN",
        "root_cause": None,
        "confirmed_incidents": 0,
        "authorization_evidence": False,
        "network_mutations_authorized": False,
    }

    if transport != "OK" or snapshot is None:
        return result

    freshness = contract.freshness(
        snapshot, checked_at
    )

    result["status"] = freshness["status"]

    result["freshness"] = freshness

    if freshness["status"] == "FUTURE":
        return result

    # El resultado del corte se conserva incluso al caducar,
    # pero nunca se presenta como diagnóstico actual.

    result["snapshot"] = snapshot

    result["usable_as_current"] = (
        freshness["usable_as_current"]
    )

    if result["usable_as_current"]:

        result["current_diagnosis"] = snapshot["diagnosis"]

    return result


def collect():
    """Consultar únicamente el archivo fijo, sin adquisición adicional."""

    from datetime import datetime, timezone

    snapshot, transport = fetch_snapshot()

    checked_at = datetime.now(timezone.utc).isoformat()

    return response(snapshot, transport, checked_at)
