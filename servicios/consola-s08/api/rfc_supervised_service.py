"""Broker persistente de solicitudes; conserva el aislamiento y el almacén NOOP."""
from .rfc_noop_service import open_service, STATE
from .rfc_noop_transport import serve_one
from .rfc_supervised_store import Multiplex, SupervisedStore
from .rfc_supervised_admin import audit_session_valid


def main():
    listener, noop = open_service()
    with listener:
        store = Multiplex(noop, SupervisedStore(STATE, noop.uid, audit_verify=audit_session_valid))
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
