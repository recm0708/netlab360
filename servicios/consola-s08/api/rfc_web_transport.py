"""Transportamos aprobaciones RFC vinculadas mediante sockets Unix protegidos."""
import json
import os
from pathlib import Path
import pwd
import socket
import stat

from . import rfc_web_approval as approval
from .rfc_trace_verifier import frame, peer_uid
from .rfc_noop_transport import unique_object

ACCOUNT = "netlab360-s08-api"
EXECUTION = Path("/run/netlab360-s08-rfc-execute.sock")
IDENTITY = Path("/run/netlab360-s08-rfc-identity.sock")
LIMIT = 4096


def trusted(path, gid, mode):
    """Comprobamos propietario, permisos, tipo y ruta fija del socket."""
    parent = path.parent.lstat()
    info = path.lstat()
    return (
        path.resolve(strict=True) == path
        and stat.S_ISDIR(parent.st_mode)
        and parent.st_uid == 0
        and not parent.st_mode & 0o022
        and stat.S_ISSOCK(info.st_mode)
        and info.st_uid == 0
        and info.st_gid == gid
        and stat.S_IMODE(info.st_mode) == mode
    )


def exchange(path, payload, gid, mode, timeout):
    """Enviamos una sola trama al receptor root y acotamos su respuesta."""
    raw = json.dumps(
        payload, separators=(",", ":"), ensure_ascii=True
    ).encode() + b"\n"
    if len(raw) > LIMIT or not trusted(path, gid, mode):
        raise ValueError("TRANSPORT_DENIED")

    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(timeout)
        conn.connect(str(path))
        if peer_uid(conn) != 0:
            raise ValueError("PEER_DENIED")
        conn.sendall(raw)
        conn.shutdown(socket.SHUT_WR)
        return frame(conn, 128)


def verify_master(proof, consume):
    """Delegamos la verificación de factores al trabajador sin privilegios."""
    if os.geteuid() != 0:
        return False
    try:
        return exchange(
            IDENTITY,
            {"proof": proof, "consume": consume},
            0, 0o600, 15,
        ) == b"VALID"
    except (OSError, ValueError, TypeError):
        return False


def request(payload):
    """Solicitamos una aprobación vinculada sin aceptar comandos libres."""
    account = pwd.getpwnam(ACCOUNT)
    if os.geteuid() != account.pw_uid:
        raise ValueError("CLIENT_DENIED")

    approval.validate(payload)

    result = exchange(
        EXECUTION, payload,
        account.pw_gid, 0o660, 2400,
    )

    if result not in (
        b"VERIFIED", b"DENIED", b"REVIEW_REQUIRED",
        b"FAILED_NO_STIMULUS",
    ):
        raise ValueError("RESULT_UNCONFIRMED")

    return result.decode("ascii")


def serve(conn, store, uid, execute=approval.approve,
          verify=verify_master, identify=peer_uid):
    """Aceptamos exclusivamente al UID de API y el contrato de aprobación."""
    answer = b"DENIED\n"
    try:
        conn.settimeout(10)
        if identify(conn) == uid and uid > 0:
            payload = json.loads(
                frame(conn, LIMIT),
                object_pairs_hook=unique_object,
            )
            approval.validate(payload)
            try:
                result = execute(
                    store, payload, verify_master=verify
                )
                state = result.get("state")
                if state in ("VERIFIED", "FAILED_NO_STIMULUS", "DENIED"):
                    answer = state.encode("ascii") + b"\n"
                else:
                    answer = b"REVIEW_REQUIRED\n"
            except ValueError as exc:
                # Solo una denegación explícita previa al consumo es concluyente.
                answer = (b"DENIED\n" if str(exc) == "APPROVAL_DENIED"
                          else b"REVIEW_REQUIRED\n")
            except Exception:
                # Una ejecución incierta nunca se presenta como restaurada.
                answer = b"REVIEW_REQUIRED\n"
    except Exception:
        # No reflejamos credenciales, tokens ni excepciones internas.
        pass

    try:
        conn.sendall(answer)
        conn.shutdown(socket.SHUT_WR)
    except OSError:
        pass
