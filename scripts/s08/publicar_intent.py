"""Publicación atómica de intención desde el supervisor RCA."""

from datetime import datetime, timezone
from pathlib import Path
import os
import stat
import tempfile
import time

import auditoria_intent as acquisition
import contrato_intent as intent
import contrato_rca as rca
import publicar_rca as supervisor

from contrato_eventos import utc


DIRECTORY = supervisor.DIRECTORY
FILENAME = "intent.json"


def now():
    """Obtener la hora UTC de la validación."""

    return datetime.now(timezone.utc).isoformat()


def check_directory(group):
    """Verificar el directorio protegido de publicación."""

    info = DIRECTORY.lstat()

    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != 0
        or info.st_gid != group
        or stat.S_IMODE(info.st_mode) != 0o750
    ):
        raise ValueError("INTENT_DIRECTORY_INVALID")


def check_freshness(value):
    """No publicar una evaluación vencida o futura."""

    stamp = now()

    freshness = intent.freshness(value, stamp)

    age = (
        utc(stamp) - utc(value["evaluated_at_utc"])
    ).total_seconds()

    if (
        freshness["status"] != "RECENT_WINDOW"
        or not 0 <= age <= 5
    ):
        raise ValueError("INTENT_PUBLICATION_WINDOW_INVALID")


def publish(raw, group):
    """Sustituir únicamente la publicación Intent tras validarla."""

    value = intent.validate(raw)

    check_freshness(value)
    check_directory(group)

    fd, name = tempfile.mkstemp(
        prefix=".intent-", dir=DIRECTORY
    )

    # La publicación de Intent escribe en un temporal con propietario y modo explícitos antes de reemplazar el corte persistente.
    try:

        with os.fdopen(fd, "wb") as stream:

            os.fchown(stream.fileno(), 0, group)
            os.fchmod(stream.fileno(), 0o640)

            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())

        # No sustituir el resultado anterior si ha vencido
        # durante la preparación de la publicación.

        check_freshness(value)

        os.replace(name, DIRECTORY / FILENAME)

    finally:

        Path(name).unlink(missing_ok=True)


def publish_for_cut(snapshot, group, deadline):
    """Auditar y publicar dentro del ciclo RCA ya protegido."""

    if os.geteuid() != 0:
        raise RuntimeError("INTENT_SUPERVISOR_REQUIRED")

    if time.monotonic() >= deadline:
        raise RuntimeError("INTENT_CYCLE_DEADLINE")

    snapshot = rca.validate(rca.canonical(snapshot))

    stamp = now()

    freshness = rca.freshness(snapshot, stamp)

    age = (
        utc(stamp) - utc(snapshot["evaluated_at_utc"])
    ).total_seconds()

    if (
        freshness["status"] != "RECENT_WINDOW"
        or not 0 <= age <= 7
    ):
        raise ValueError("INTENT_RCA_WINDOW_INVALID")

    costs = acquisition.collect(deadline=deadline)

    value = intent.build(snapshot, costs)

    if time.monotonic() >= deadline:
        raise RuntimeError("INTENT_CYCLE_DEADLINE")

    raw = rca.canonical(value)

    publish(raw, group)

    return value
