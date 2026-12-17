"""Verificamos sesiones de trazabilidad por un socket privado, sin cambiar UID del broker."""
import json
import os
from pathlib import Path
import pwd
import socket
import stat
import struct
import subprocess

PATH = Path('/run/netlab360-s08-rfc-verify.sock')
LIMIT = 256
ACCOUNT = 'netlab360-s08-api'


def peer_uid(conn):
    """Comprobamos la credencial Unix proporcionada por el núcleo."""
    return struct.unpack('3i',conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize('3i')))[1]


def frame(conn, limit):
    """Aceptamos una única trama terminada en salto de línea y EOF, con límite estricto."""
    data=bytearray()
    while len(data)<=limit:
        part=conn.recv(limit+1-len(data))
        if not part:
            break
        data.extend(part)
    if len(data)>limit or not data.endswith(b'\n') or data.count(b'\n')!=1:
        raise ValueError('INVALID_VERIFIER_FRAME')
    return bytes(data[:-1])


def valid_payload(value):
    """Solo admitimos identidad, digest y nivel de lectura; no comandos ni rutas."""
    import re
    return (type(value) is list and len(value)==3 and type(value[0]) is str
            and re.fullmatch(r'[a-z][a-z0-9_-]{2,31}',value[0]) is not None
            and type(value[1]) is str and re.fullmatch(r'[0-9a-f]{64}',value[1]) is not None
            and value[2] in ('full','summary','approval'))


def trusted_socket():
    """La ruta fija pertenece a systemd/root y no es accesible a cuentas ordinarias."""
    parent=PATH.parent.lstat()
    info=PATH.lstat()
    return (stat.S_ISDIR(parent.st_mode) and parent.st_uid==0 and not parent.st_mode&0o022
            and stat.S_ISSOCK(info.st_mode) and info.st_uid==0 and info.st_gid==0
            and stat.S_IMODE(info.st_mode)==0o600 and PATH.resolve(strict=True)==PATH)


def request(actor,digest,scope):
    """El broker no adquiere capacidades; ante cualquier fallo deniega la lectura."""
    payload=[actor,digest,scope]
    try:
        if os.geteuid()!=0 or not valid_payload(payload) or not trusted_socket():
            return False
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as conn:
            conn.settimeout(10)
            conn.connect(str(PATH))
            if peer_uid(conn)!=0:
                return False
            conn.sendall(json.dumps(payload,separators=(',',':')).encode()+b'\n')
            conn.shutdown(socket.SHUT_WR)
            return frame(conn,16)==b'VALID'
    except (OSError,ValueError,TypeError):
        return False


def verify_sql(payload):
    """Reutilizamos la política SQL existente bajo el UID de aplicación, sin setpriv."""
    from .rfc_supervised_admin import CHECK_TRACE
    result=subprocess.run(['/usr/bin/python3','-I','-S','-B','-c',CHECK_TRACE],
                          input=json.dumps(payload),text=True,capture_output=True,timeout=5,
                          cwd='/',env={'PATH':'/usr/bin:/bin','LC_ALL':'C.UTF-8'})
    return result.returncode==0 and result.stdout=='VALID\n'


def serve(conn,verify=verify_sql):
    """Procesamos una petición del broker root; no registramos identificadores ni digests."""
    answer=b'DENIED\n'
    try:
        conn.settimeout(5)
        if peer_uid(conn)==0:
            payload=json.loads(frame(conn,LIMIT))
            if valid_payload(payload) and verify(payload) is True:
                answer=b'VALID\n'
    except (OSError,ValueError,TypeError,subprocess.SubprocessError):
        pass
    try:
        conn.sendall(answer)
        conn.shutdown(socket.SHUT_WR)
    except OSError:
        pass


def main():
    """Recibimos el descriptor conectado de systemd; nunca abrimos un listener propio."""
    account=pwd.getpwnam(ACCOUNT)
    if account.pw_uid<=0 or os.getuid()!=account.pw_uid or os.geteuid()!=account.pw_uid or os.getegid()!=account.pw_gid:
        raise SystemExit('INVALID_VERIFIER_IDENTITY')
    with socket.socket(fileno=0) as conn:
        serve(conn)


if __name__=='__main__':
    main()

