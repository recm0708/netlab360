"""Verificamos autorizaciones RFC sin privilegios ni exposición de factores."""
import json
import os
import pwd
import socket

from . import rfc_web_identity
from .rfc_trace_verifier import frame, peer_uid
from .rfc_noop_transport import unique_object

ACCOUNT = "netlab360-s08-api"
LIMIT = 4096


def evaluate(payload, directory, verify=rfc_web_identity.verify):
    """Admitimos exclusivamente el contrato de verificación de identidad."""
    if type(payload) is not dict:
        return False
    if set(payload) != {"consume", "proof"}:
        return False
    if type(payload["consume"]) is not bool:
        return False
    if type(payload["proof"]) is not dict:
        return False
    return verify(
        directory,
        payload["proof"],
        payload["consume"],
    ) is True


def serve(conn, directory, verify=rfc_web_identity.verify,
          identify=peer_uid):
    """Procesamos una trama root y devolvemos solo una decisión acotada."""
    answer = b"DENIED\n"
    try:
        conn.settimeout(10)
        if identify(conn) == 0:
            payload = json.loads(
                frame(conn, LIMIT),
                object_pairs_hook=unique_object,
            )
            if evaluate(payload, directory, verify):
                answer = b"VALID\n"
    except Exception:
        # Denegamos sin reflejar factores, tokens ni excepciones internas.
        pass

    try:
        conn.sendall(answer)
        conn.shutdown(socket.SHUT_WR)
    except OSError:
        pass


def main(directory):
    """Exigimos la identidad Unix fija y un descriptor conectado."""
    account = pwd.getpwnam(ACCOUNT)
    if (
        account.pw_uid <= 0
        or os.getuid() != account.pw_uid
        or os.geteuid() != account.pw_uid
        or os.getegid() != account.pw_gid
    ):
        raise SystemExit("INVALID_WORKER_IDENTITY")

    with socket.socket(fileno=0) as conn:
        serve(conn, directory)
