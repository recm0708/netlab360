"""Protocolo Unix de un mensaje para ensayos NOOP; sin servidor instalado."""
import json
import socket
import sqlite3
import struct

from .rfc_store import denied

MAX_MESSAGE = 4096


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("DUPLICATE_KEY")
        result[key] = value
    return result


def peer_uid(conn):
    """Obtener UID del kernel; nunca usar una identidad declarada por JSON."""
    if conn.family != socket.AF_UNIX:
        raise ValueError("UNIX_REQUIRED")
    raw = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    return struct.unpack("3i", raw)[1]


def serve_one(conn, store):
    """Procesar una trama acotada, sin escuchar en puertos ni crear servicios."""
    conn.settimeout(3)
    try:
        uid = peer_uid(conn)
        if uid not in (0, store.uid):
            result = denied("PEER_DENIED")
        else:
            with conn.makefile("rb") as stream:
                raw = stream.readline(MAX_MESSAGE + 1)
            if len(raw) > MAX_MESSAGE or not raw.endswith(b"\n"):
                raise ValueError("INVALID_FRAME")
            message = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
            result = store.dispatch(uid, message)
    except (ValueError, TypeError, UnicodeError, RecursionError, OSError, sqlite3.Error):
        result = denied("INVALID_OR_UNAVAILABLE")
    conn.sendall(json.dumps(result, ensure_ascii=False, allow_nan=False).encode() + b"\n")
