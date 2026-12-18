"""Lectura protegida de RCA e Intent Assurance, sin adquirir la red."""

from datetime import datetime, timezone
import errno
import importlib
import os

from . import rca_reader as rca


intent = importlib.import_module(
    rca.PACKAGE + ".contrato_intent"
)

contract = importlib.import_module(
    rca.PACKAGE + ".contrato_aiops"
)

FILENAME = "intent.json"


def read_intent():
    """Leer exclusivamente el archivo Intent administrado por root."""

    group = os.getegid()

    parent = os.open(
        rca.DIRECTORY,
        os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    )

    # Abrimos el snapshot mediante un descriptor de directorio comprobado y sin seguir enlaces simbólicos.
    try:

        rca.check_directory(os.fstat(parent), group)

        fd = os.open(
            FILENAME,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=parent
        )

        try:

            rca.check_file(os.fstat(fd), group)

            with os.fdopen(fd, "rb", closefd=False) as stream:
                raw = stream.read(intent.MAX_BYTES + 1)

            if not 0 < len(raw) <= intent.MAX_BYTES:
                raise ValueError("INTENT_INPUT_SIZE")

            return intent.validate(raw)

        finally:
            os.close(fd)

    finally:
        os.close(parent)


def fetch_intent():
    """Distinguir ausencia, error de transporte e integridad."""

    # Distinguimos la ausencia inicial de una publicación de los errores de acceso o integridad de la fuente.
    try:
        return read_intent(), "OK"

    except FileNotFoundError:
        return None, "NOT_STARTED"

    except OSError as error:

        status = (
            "INVALID"
            if error.errno in (errno.ELOOP, errno.ENOTDIR)
            else "UNAVAILABLE"
        )

        return None, status

    except (
        ValueError, TypeError, KeyError,
        IndexError, AttributeError,
        OverflowError, RecursionError
    ):

        return None, "INVALID"


def collect():
    """Proyectar ambos resultados sin conceder acceso al supervisor."""

    snapshot, transport = rca.fetch_snapshot()

    value, intent_transport = fetch_intent()

    checked_at = datetime.now(timezone.utc).isoformat()

    return contract.compose(
        snapshot, transport,
        value, intent_transport,
        checked_at
    )
