#!/usr/bin/env python3
"""Supervisor de publicación: arbitraje, proceso no privilegiado y snapshot atómico."""
from __future__ import annotations

from datetime import datetime, timezone
import fcntl
import grp
import json
import math
import os
from pathlib import Path
import pwd
import signal
import stat
import subprocess
import tempfile

PREFIX = Path("/opt/netlab360-s08-inference")
DIRECTORY = Path("/run/netlab360-s08-inference")
LOCK = Path("/run/netlab360-s08-broker/active.lock")
ACCOUNT = "netlab360-s08-infer"
API = "netlab360-s08-api"
MAX_BYTES = 32768
ROUTES = ("HQ_A_S1", "HQ_A_S2")
METHODS = {"P95_RTT", "IsolationForest", "LogisticRegression"}
REASONS = {"NORMAL": "BASELINE_AND_UNANIMOUS_NORMAL_SCOPED",
           "DEGRADED": "DEGRADATION_INDICATION_UNCONFIRMED",
           "UNKNOWN": "MODEL_DISAGREEMENT"}


def pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("DUPLICATE_KEY")
        result[key] = value
    return result


def invalid_constant(value):
    raise ValueError("NONFINITE_JSON")


def validate(raw, *, now=None):
    """Validar el lote sin ejecutar ni deserializar modelos como root."""
    if not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("INFERENCE_SIZE_INVALID")
    data = json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid_constant)
    if (not isinstance(data, dict) or set(data) != {
            "schema", "mode", "source", "graph_s05_independent",
            "production_deployment_authorized", "network_mutations_authorized", "routes"}
            or data["schema"] != "NETLAB360_S06_047_NOC_AI_ADAPTER_V1"
            or data["mode"] != "READ_ONLY_EXPLORATORY"
            or data["source"] != "NETLAB360_S08_INTERNAL_INFERENCE"
            or data["graph_s05_independent"] is not True
            or data["network_mutations_authorized"] is not False
            or data["production_deployment_authorized"] is not False
            or not isinstance(data["routes"], dict) or set(data["routes"]) != set(ROUTES)):
        raise ValueError("INFERENCE_ENVELOPE_INVALID")
    stamps = set()
    # Cada ruta de inferencia debe cumplir el contrato exacto de campos, alcance no mutante y marcas temporales con zona horaria.
    for route, row in data["routes"].items():
        if (not isinstance(row, dict) or set(row) != {
                "route", "available", "state", "consensus", "ground_truth", "reason",
                "observed_at_utc", "rtt_avg_ms", "loss_pct", "methods",
                "network_mutations_authorized", "production_deployment_authorized"}
                or row["route"] != route or row["available"] is not True
                or row["ground_truth"] != "UNKNOWN"
                or row["network_mutations_authorized"] is not False
                or row["production_deployment_authorized"] is not False
                or any(type(row[k]) not in (int, float) or not math.isfinite(row[k])
                       for k in ("rtt_avg_ms", "loss_pct"))
                or not 0 <= row["rtt_avg_ms"] <= 10**9 or row["loss_pct"] != 0
                or not isinstance(row["methods"], dict) or set(row["methods"]) != METHODS
                or any(v not in ("NORMAL", "DEGRADED") for v in row["methods"].values())):
            raise ValueError("INFERENCE_ROW_INVALID")
        predictions = set(row["methods"].values())
        consensus = next(iter(predictions)) if len(predictions) == 1 else "UNKNOWN"
        if (row["consensus"] != consensus or row["reason"] != REASONS[consensus]
                or row["state"] != ("NORMAL" if consensus == "NORMAL" else "UNKNOWN")):
            raise ValueError("INFERENCE_CONSENSUS_INVALID")
        stamp = datetime.fromisoformat(row["observed_at_utc"])
        if stamp.tzinfo is None:
            raise ValueError("INFERENCE_TIMESTAMP_INVALID")
        stamps.add(stamp)
    current = now if now is not None else datetime.now(timezone.utc)
    if len(stamps) != 1 or not 0 <= (current-next(iter(stamps))).total_seconds() <= 30:
        raise ValueError("INFERENCE_STALE_OR_MIXED")
    return data


def publish(raw, group):
    """El lector jamás posee permiso de escritura sobre el resultado."""
    validate(raw)
    info = DIRECTORY.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_gid != group
            or stat.S_IMODE(info.st_mode) != 0o750):
        raise ValueError("UNTRUSTED_PUBLISH_DIRECTORY")
    fd, name = tempfile.mkstemp(prefix=".snapshot-", dir=DIRECTORY)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchown(stream.fileno(), 0, group)
            os.fchmod(stream.fileno(), 0o640)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, DIRECTORY / "diagnostics.json")
    finally:
        Path(name).unlink(missing_ok=True)


# El supervisor de inferencia exige root, separa las identidades del worker y la API y obtiene el lock del broker antes de publicar.
def main():
    if os.geteuid() != 0:
        raise RuntimeError("SUPERVISOR_REQUIRES_ROOT")
    worker = pwd.getpwnam(ACCOUNT)
    group = grp.getgrnam(API).gr_gid
    if worker.pw_uid == 0 or worker.pw_gid == group:
        raise RuntimeError("WORKER_IDENTITY_INVALID")
    lock = os.open(LOCK, os.O_RDONLY | os.O_NOFOLLOW)
    # La publicación no compite con un broker ocupado: valida la custodia del lock y utiliza adquisición no bloqueante.
    try:
        info = os.fstat(lock)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0
                or stat.S_IMODE(info.st_mode) != 0o600):
            raise RuntimeError("UNTRUSTED_BROKER_LOCK")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("INFERENCIA=OMITIDA_BROKER_OCUPADO", flush=True)
            return
        env = {"PATH": "/usr/sbin:/usr/bin", "HOME": worker.pw_dir,
               "LANG": "C.UTF-8", "OPENBLAS_NUM_THREADS": "1",
               "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
        # stdout no es un archivo que el worker pueda abrir por nombre.
        with tempfile.TemporaryFile() as output:
            with subprocess.Popen(
                    [str(PREFIX / "venv/bin/python"), "-I", "-B",
                     str(PREFIX / "repo/scripts/s08/preparar_inferencia.py"),
                     "--collect", "--installed"], user=worker.pw_uid, group=worker.pw_gid,
                    extra_groups=[], umask=0o077, cwd=PREFIX, env=env,
                    stdin=subprocess.DEVNULL, stdout=output, start_new_session=True) as child:
                try:
                    result = child.wait(timeout=28)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid, signal.SIGKILL)
                    child.wait()
                    raise RuntimeError("WORKER_TIMEOUT") from None
                if result != 0:
                    raise RuntimeError("WORKER_FAILED")
            output.seek(0)
            raw = output.read(MAX_BYTES + 1)
        data = validate(raw)
        publish(raw, group)
        print("INFERENCIA=PUBLICADA CORTE=" +
              data["routes"]["HQ_A_S1"]["observed_at_utc"], flush=True)
    finally:
        os.close(lock)


if __name__ == "__main__":
    main()
