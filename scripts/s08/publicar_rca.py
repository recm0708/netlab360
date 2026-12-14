#!/usr/bin/env python3
"""Supervisor RCA con adquisición FRR fija y publicación atómica."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
import fcntl
import grp
import json
import os
import pwd
import re
import stat
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]

sys.path.insert(0, str(ROOT / "scripts/s07"))
sys.path.insert(0, str(ROOT / "scripts/s08"))

import adquisicion_integrada as acquisition
import adaptador_frr as frr
import adaptadores_noc as noc

from contrato_eventos import utc
from contrato_rca import (
    MAX_BYTES, INFERENCE_SOURCE, canonical,
    decode, validate,
)

PREFIX = Path("/opt/netlab360-s08-rca")
DIRECTORY = Path("/run/netlab360-s08-rca")
INFERENCE = Path("/run/netlab360-s08-inference")

LOCK = Path("/run/netlab360-s08-broker/active.lock")

ACCOUNT = "netlab360-s08-rca"
API = "netlab360-s08-api"

FILENAME = "diagnostics.json"

MAX_INFERENCE_BYTES = 32768

ENV = {
    "PATH": "/usr/sbin:/usr/bin",
    "LANG": "C.UTF-8",
}


def read_protected(directory, filename, limit, group, mode):
    """Abrir una versión protegida sin seguir enlaces simbólicos."""
    parent = os.open(
        directory,
        os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    )

    # La lectura protegida verifica la custodia del directorio padre y abre el archivo mediante su descriptor para controlar su identidad.
    try:
        info = os.fstat(parent)

        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != 0
            or info.st_gid != group
            or stat.S_IMODE(info.st_mode) != 0o750
        ):
            raise ValueError("UNTRUSTED_RCA_DIRECTORY")

        fd = os.open(
            filename,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=parent
        )

        # El descriptor abierto se valida por propietario, grupo, número de enlaces, permisos y tamaño antes de aceptar los bytes.
        try:
            info = os.fstat(fd)

            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != 0
                or info.st_gid != group
                or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode) != mode
                or not 0 < info.st_size <= limit
            ):
                raise ValueError("UNTRUSTED_RCA_INPUT")

            with os.fdopen(fd, "rb", closefd=False) as stream:
                raw = stream.read(limit + 1)

            if not 0 < len(raw) <= limit:
                raise ValueError("RCA_INPUT_SIZE_INVALID")

            return raw

        finally:
            os.close(fd)

    finally:
        os.close(parent)


def manifest_ids(data):
    """Aceptar exclusivamente identidades de los tres routers previstos."""
    if (
        not isinstance(data, dict)
        or set(data) != {"owner", "ids"}
        or data["owner"] != frr.OWNER
        or not isinstance(data["ids"], dict)
        or set(data["ids"]) != {"R-HQ", "R-S1", "R-S2"}
    ):
        raise ValueError("RCA_OWNERSHIP_INVALID")

    ids = data["ids"]

    if (
        not all(
            isinstance(value, str)
            and re.fullmatch(r"[0-9a-f]{64}", value)
            for value in ids.values()
        )
        or len(set(ids.values())) != 3
    ):
        raise ValueError("RCA_ROUTER_IDS_INVALID")

    return ids


def ownership():
    """Usar un manifiesto instalado por root, no el HOME del operador."""
    raw = read_protected(
        PREFIX / "private", "ownership.json", 16384, 0, 0o600
    )

    return manifest_ids(decode(raw))


def command_allowed(argv, ids):
    """Admitir solamente las consultas necesarias del adaptador FRR."""

    args = tuple(argv)

    if args in (
        ("ip", "-4", "-o", "addr", "show", "dev", "ens33"),
        ("ip", "-4", "route", "show", "default"),
    ):
        return args

    if args[:2] != ("sudo", "-n"):
        raise ValueError("RCA_COMMAND_DENIED")

    args = args[2:]

    if (
        len(args) == 3
        and args[:2] == ("docker", "inspect")
        and args[2] in frr.NAMES.values()
    ):
        return args

    if (
        len(args) == 6
        and args[:2] == ("docker", "exec")
        and args[2] in ids.values()
        and args[3:] == (
            "vtysh", "-c", "show ip ospf neighbor"
        )
    ):
        return args

    if (
        len(args) == 10
        and args[:2] == ("nsenter", "-t")
        and isinstance(args[2], str)
        and args[2].isdigit()
        and int(args[2]) > 1
        and args[3:9] == (
            "-n", "ip", "-j", "-4", "route", "get"
        )
        and args[9] in frr.LOOPS.values()
    ):
        return args

    raise ValueError("RCA_COMMAND_DENIED")


def fixed_run(ids, *argv):
    """Ejecutar consultas fijas con entorno protegido y tiempo acotado."""
    allowed = command_allowed(argv, ids)

    result = subprocess.run(
        allowed,
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
        env=ENV,
        cwd="/",
        stdin=subprocess.DEVNULL,
    )

    if result.returncode or len(result.stdout) > 262144:
        raise RuntimeError("RCA_FRR_READ_FAILED")

    return result.stdout


def collect_frr(ids):
    """Reutilizar guardas de identidad y parsers del adaptador existente."""
    with patch.object(frr, "ownership", return_value=ids):
        with patch.object(
            frr, "run", side_effect=lambda *a: fixed_run(ids, *a)
        ):
            return frr.collect()


def read_inference(group):
    """Leer el resultado interno sin ejecutar una inferencia adicional."""
    # La fuente de inferencia distingue indisponibilidad de contenido inválido, evitando presentar un corte defectuoso como evidencia válida.
    try:
        raw = read_protected(
            INFERENCE, FILENAME,
            MAX_INFERENCE_BYTES, group, 0o640
        )

        data = decode(raw)

        if (
            data.get("source") != INFERENCE_SOURCE
            or data.get("schema")
                != "NETLAB360_S06_047_NOC_AI_ADAPTER_V1"
            or data.get("mode") != "READ_ONLY_EXPLORATORY"
            or data.get("graph_s05_independent") is not True
            or data.get("network_mutations_authorized") is not False
            or data.get("production_deployment_authorized") is not False
            or not isinstance(data.get("routes"), dict)
            or set(data["routes"]) != {"HQ_A_S1", "HQ_A_S2"}
        ):
            raise ValueError("RCA_INFERENCE_ENVELOPE_INVALID")

        return data, noc.now_utc(), "OK"

    except FileNotFoundError:
        return None, noc.now_utc(), "NOT_STARTED"

    except OSError:
        return None, noc.now_utc(), "UNAVAILABLE"

    except (ValueError, UnicodeError, RecursionError):
        return None, noc.now_utc(), "INVALID"


def verify_worker(raw, request):
    """Recalcular resultados y contrastar las fuentes protegidas recibidas."""
    snapshot = validate(raw)

    if (
        utc(snapshot["window"]["started_at_utc"])
        != utc(request["started_at_utc"])
    ):
        raise ValueError("RCA_WORKER_START_MISMATCH")

    events = snapshot["batch"]["events"]

    expected_frr = [
        event
        for site in frr.SITES
        for event in frr.project_site(
            site, request["frr_records"][site]
        )
    ]

    payload, received, transport = request["inference"]

    expected_ia = noc.ia_events(payload, received)

    if snapshot["batch"]["sources"]["IA_S06"] != transport:
        raise ValueError("RCA_WORKER_TRANSPORT_MISMATCH")

    key = lambda row: row["event_id"]

    for source, expected in (
        ("FRR_S02", expected_frr),
        ("IA_S06", expected_ia),
    ):
        observed = [
            event for event in events
            if event["source"] == source
        ]

        if canonical(sorted(expected, key=key)) != canonical(
            sorted(observed, key=key)
        ):
            raise ValueError("RCA_WORKER_SOURCE_MISMATCH")

    now = datetime.now(timezone.utc)

    age = (
        now - utc(snapshot["evaluated_at_utc"])
    ).total_seconds()

    if not 0 <= age <= 5:
        raise ValueError("RCA_PUBLICATION_WINDOW_INVALID")

    return snapshot


def publish(raw, group):
    """Publicar una versión completa sin modificar la versión anterior."""
    validate(raw)

    info = DIRECTORY.lstat()

    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != 0
        or info.st_gid != group
        or stat.S_IMODE(info.st_mode) != 0o750
    ):
        raise ValueError("RCA_PUBLISH_DIRECTORY_INVALID")

    fd, name = tempfile.mkstemp(
        prefix=".snapshot-", dir=DIRECTORY
    )

    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchown(stream.fileno(), 0, group)
            os.fchmod(stream.fileno(), 0o640)

            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())

        os.replace(name, DIRECTORY / FILENAME)

    finally:
        Path(name).unlink(missing_ok=True)


def run_worker(request, worker):
    """Descender a una identidad sin grupos privilegiados."""
    remaining = 30 - (
        time.monotonic() - request["started_monotonic"]
    )

    if remaining <= 0:
        raise RuntimeError("RCA_WORKER_DEADLINE")

    incoming = canonical(request)

    if not 0 < len(incoming) <= MAX_BYTES:
        raise ValueError("RCA_WORKER_INPUT_SIZE")

    env = {
        **ENV,
        "HOME": worker.pw_dir,
    }

    # El proveedor RCA se ejecuta con identidad de worker y su salida se captura en un temporal con lectura acotada.
    with tempfile.TemporaryFile() as output:
        result = subprocess.run(
            [
                "/usr/bin/python3", "-I", "-B",
                str(PREFIX / "repo/scripts/s08/proveedor_rca.py"),
            ],
            user=worker.pw_uid,
            group=worker.pw_gid,
            extra_groups=[],
            umask=0o077,
            cwd="/",
            env=env,
            input=incoming,
            stdout=output,
            timeout=remaining,
            check=False,
        )

        if result.returncode:
            raise RuntimeError("RCA_WORKER_FAILED")

        output.seek(0)
        raw = output.read(MAX_BYTES + 1)

    if not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("RCA_WORKER_OUTPUT_SIZE")

    return raw


def publish_intent_after_rca(snapshot, group, tick):
    """Intent es complementario y no invalida la publicación RCA."""

    try:

        # Carga diferida para mantener independiente el RCA
        # si la integración complementaria no está disponible.

        from publicar_intent import publish_for_cut

        deadline = min(
            tick + 20,
            time.monotonic() + 8
        )

        result = publish_for_cut(
            snapshot, group, deadline
        )

    except Exception as error:

        # No incluir configuraciones, rutas privadas ni
        # mensajes de excepciones de los lectores privilegiados.

        print(
            "INTENT=OMITIDO ERROR=" + type(error).__name__,
            flush=True
        )

        return False

    print(
        "INTENT=PUBLICADO"
        " CORTE_RCA=" + result["rca_cut_utc"]
        + " CONFIGURACION="
        + result["evaluation"]["configuration_compliance"],
        flush=True
    )

    return True


def main():
    """Adquirir y publicar sin conceder autoridad al resultado."""
    if os.geteuid() != 0 or len(sys.argv) != 1:
        raise RuntimeError("RCA_SUPERVISOR_IDENTITY")

    worker = pwd.getpwnam(ACCOUNT)
    api_group = grp.getgrnam(API).gr_gid

    if (
        worker.pw_uid == 0
        or worker.pw_gid in (0, api_group)
    ):
        raise RuntimeError("RCA_WORKER_IDENTITY_INVALID")

    lock = os.open(LOCK, os.O_RDONLY | os.O_NOFOLLOW)

    # El supervisor verifica tipo, propietario, enlaces y permisos del lock antes de adquirirlo y publicar el nuevo corte.
    try:
        info = os.fstat(lock)

        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != 0
            or info.st_nlink != 1
            or stat.S_IMODE(info.st_mode) != 0o600
        ):
            raise ValueError("RCA_BROKER_LOCK_INVALID")

        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

        except BlockingIOError:
            print("RCA=OMITIDO_BROKER_OCUPADO", flush=True)
            return

        started = acquisition.now()
        tick = time.monotonic()

        ids = ownership()

        records, _ = collect_frr(ids)
        inference = read_inference(api_group)

        request = {
            "started_at_utc": started,
            "started_monotonic": tick,
            "frr_records": records,
            "inference": inference,
        }

        raw = run_worker(request, worker)
        snapshot = verify_worker(raw, request)

        with patch.object(
            frr, "run", side_effect=lambda *a: fixed_run(ids, *a)
        ):
            frr.management()

        publish(raw, api_group)

        print(
            "RCA=PUBLICADO"
            " CORTE=" + snapshot["evaluated_at_utc"]
            + " ESTADO=" + snapshot["diagnosis"]["status"]
            + " BYTES=" + str(len(raw)),
            flush=True
        )

        # El mismo bloqueo sigue adquirido. El diagnóstico
        # RCA ya está publicado antes de auditar los costos.

        publish_intent_after_rca(
            snapshot, api_group, tick
        )

    finally:
        os.close(lock)


if __name__ == "__main__":
    main()
