"""Broker Unix NOOP, exclusivamente para solicitudes sin autoridad de red."""
import argparse
import grp
import os
from pathlib import Path
import pwd
import socket
import stat
import time

from .rfc_store import Store
from .rfc_noop_transport import serve_one


def trusted_dir(path, private=False):
    """Verificar directorios administrados por root, incluidos sus ancestros."""
    path = Path(path)
    if not path.is_absolute() or path != path.resolve(strict=True):
        raise ValueError('UNSAFE_PATH')
    for parent in (path, *path.parents):
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) & 0o022:
            raise ValueError('UNSAFE_ANCESTOR')
    if private and stat.S_IMODE(path.stat().st_mode) != 0o700:
        raise ValueError('UNSAFE_PRIVATE_MODE')
    return path


def listen(path, gid):
    """Crear un socket nuevo; nunca sustituir un archivo preexistente."""
    path = Path(path)
    trusted_dir(path.parent)
    if path.name != 'rfc-noop.sock' or os.getegid() != gid:
        raise ValueError('INVALID_SOCKET_SCOPE')
    if os.path.lexists(path):
        raise ValueError('SOCKET_ALREADY_EXISTS')
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        listener.bind(str(path))
        path.chmod(0o660)
        info = path.lstat()
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid != 0 or info.st_gid != gid:
            raise ValueError('SOCKET_IDENTITY')
        listener.listen(8)
        listener.settimeout(1)
        return listener
    except BaseException:
        listener.close()
        raise


# El piloto no-op solo se inicia como root en un directorio autorizado bajo /run y vinculado a la identidad de la API.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pilot-dir', required=True, type=Path)
    args = parser.parse_args()
    if os.geteuid() != 0:
        raise SystemExit('ROOT_REQUIRED')
    root = trusted_dir(args.pilot_dir)
    if root.parent != Path('/run') or not root.name.startswith('netlab360-rfc-pilot.'):
        raise ValueError('PILOT_SCOPE_ONLY')
    account = pwd.getpwnam('netlab360-s08-api')
    group = grp.getgrnam('netlab360-s08-api')
    if account.pw_uid <= 0 or account.pw_gid != group.gr_gid:
        raise ValueError('INVALID_API_IDENTITY')
    store = Store(trusted_dir(root/'state', private=True), account.pw_uid)
    # El servicio está limitado por systemd y no contiene adaptadores de intervención.
    with listen(root/'rfc-noop.sock', group.gr_gid) as listener:
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            try:
                conn, _ = listener.accept()
            except TimeoutError:
                continue
            with conn:
                try:
                    serve_one(conn, store)
                except OSError:
                    # Un cliente que se desconecta no termina el broker.
                    continue

if __name__ == '__main__':
    main()
