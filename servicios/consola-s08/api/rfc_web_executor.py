"""Entrada de systemd para ejecutar exclusivamente una aprobación RFC vinculada."""
import os
import pwd
import socket

from . import rfc_supervised_admin as admin
from .rfc_noop_broker import trusted_dir
from .rfc_supervised_store import SupervisedStore
from .rfc_web_transport import serve


def main():
    """Validamos identidad, custodia y controlador antes de aceptar el descriptor."""
    account = pwd.getpwnam("netlab360-s08-api")
    if os.getuid() != 0 or os.geteuid() != 0 or account.pw_uid <= 0:
        raise SystemExit("INVALID_EXECUTOR_IDENTITY")
    os.umask(0o077)
    admin.trusted_admin()
    with socket.socket(fileno=0) as conn:
        store = SupervisedStore(trusted_dir(admin.STATE, private=True), account.pw_uid)
        serve(conn, store, account.pw_uid)


if __name__ == "__main__":
    main()
