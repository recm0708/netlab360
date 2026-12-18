"""Inferencia S06 de alcance HQ mediante un snapshot interno protegido."""
from __future__ import annotations

import errno
import importlib
import os
from pathlib import Path
import stat

from . import readers, prometheus_reader

adapter = importlib.import_module(prometheus_reader.PACKAGE + ".adaptadores_noc")
DIRECTORY = Path("/run/netlab360-s08-inference")
FILENAME = "diagnostics.json"
SOURCE = "NETLAB360_S08_INTERNAL_INFERENCE"
MAX_BYTES = 32768


def project(payload, received, transport):
    """Conservar abstención y procedencia, sin elevar predicciones a incidentes."""
    root = readers.obj(payload)
    if transport == "OK" and (
            root.get("schema") != "NETLAB360_S06_047_NOC_AI_ADAPTER_V1"
            or root.get("mode") != "READ_ONLY_EXPLORATORY"
            or root.get("network_mutations_authorized") is not False
            or root.get("production_deployment_authorized") is not False
            or root.get("graph_s05_independent") is not True):
        transport = "INVALID"
    rows = []
    for event in adapter.ia_events(root if transport == "OK" else None, received):
        details = {**event["details"], "ground_truth": "UNKNOWN",
                   "production_deployment_authorized": False}
        row = readers.observation("IA_S06", event["resource_id"],
                                  "HQ_CLIENT_EGRESS_NETWORK_STATE", received, transport,
                                  event["observed_at_utc"], event["state"], details)
        if transport == "OK" and row["quality"] != event["quality"]:
            row.update(quality=event["quality"], state="UNKNOWN", details={})
        rows.append(row)
    return rows


def _check_directory(info):
    """Solo el administrador puede cambiar el directorio de publicación."""
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != 0
            or stat.S_IMODE(info.st_mode) != 0o750):
        raise ValueError("UNTRUSTED_INFERENCE_DIRECTORY")


def _check_file(info, group):
    """Rechazar enlaces, archivos especiales y permisos de escritura del lector."""
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0
            or info.st_gid != group or info.st_nlink != 1
            or stat.S_IMODE(info.st_mode) != 0o640
            or not 0 < info.st_size <= MAX_BYTES):
        raise ValueError("UNTRUSTED_INFERENCE_FILE")


def _read_snapshot():
    """Abrir una sola versión inmutable, sin seguir enlaces ni aceptar rutas externas."""
    parent = os.open(DIRECTORY, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    # Abrimos el corte de inferencia mediante el descriptor del directorio validado y sin seguir enlaces.
    try:
        info = os.fstat(parent)
        _check_directory(info)
        fd = os.open(FILENAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                     dir_fd=parent)
        try:
            _check_file(os.fstat(fd), info.st_gid)
            with os.fdopen(fd, "rb", closefd=False) as stream:
                raw = stream.read(MAX_BYTES + 1)
            payload = readers.decode(raw, MAX_BYTES)
            if (payload.get("source") != SOURCE
                    or set(readers.obj(payload.get("routes"))) != {"HQ_A_S1", "HQ_A_S2"}):
                raise ValueError("INTERNAL_INFERENCE_ENVELOPE_INVALID")
            return payload
        finally:
            os.close(fd)
    finally:
        os.close(parent)


def fetch_snapshot():
    """Distinguir ausencia de servicio, transporte e integridad del snapshot."""
    try:
        return _read_snapshot(), readers.now_utc(), "OK"
    except FileNotFoundError:
        return None, readers.now_utc(), "NOT_STARTED"
    except OSError as exc:
        status = "INVALID" if exc.errno in (errno.ELOOP, errno.ENOTDIR) else "UNAVAILABLE"
        return None, readers.now_utc(), status
    except (ValueError, UnicodeError, RecursionError):
        return None, readers.now_utc(), "INVALID"


def collect():
    """Lectura fija: no HTTP al puerto antiguo, adquisición ni carga de modelos."""
    return project(*fetch_snapshot())
