"""Servicio permanente de solicitudes NOOP sin capacidad de intervención."""
import grp
import os
from pathlib import Path
import pwd
import stat

from .rfc_noop_broker import listen, trusted_dir
from .rfc_noop_transport import serve_one
from .rfc_store import Store

RUNTIME = Path('/run/netlab360-s08-rfc')
STATE = Path('/var/lib/netlab360-s08-rfc')
ACCOUNT = 'netlab360-s08-api'


def open_service():
    """Comprobar la identidad, los directorios fijos y el socket nuevo."""
    account = pwd.getpwnam(ACCOUNT)
    group = grp.getgrnam(ACCOUNT)
    if (os.geteuid() != 0 or account.pw_uid <= 0 or
            account.pw_gid != group.gr_gid or os.getegid() != group.gr_gid):
        raise ValueError('INVALID_SERVICE_IDENTITY')
    runtime = trusted_dir(RUNTIME)
    info = runtime.stat()
    if stat.S_IMODE(info.st_mode) != 0o750 or info.st_gid != group.gr_gid:
        raise ValueError('INVALID_RUNTIME_MODE')
    state = trusted_dir(STATE, private=True)
    store = Store(state, account.pw_uid)
    return listen(runtime/'rfc-noop.sock', group.gr_gid), store


def main():
    """Procesar mensajes acotados; systemd administra el ciclo de vida."""
    listener, store = open_service()
    with listener:
        while True:
            try:
                conn, _ = listener.accept()
            except TimeoutError:
                continue
            with conn:
                try:
                    serve_one(conn, store)
                except OSError:
                    continue


if __name__ == '__main__':
    main()
