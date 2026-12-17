"""Comprobamos el receptor RFC sin intervenir la infraestructura."""
import json
from pathlib import Path
import socket
import sys
import threading
import unittest

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1]
        / "servicios" / "consola-s08"),
)

from api import rfc_web_transport as transport


class TransportTests(unittest.TestCase):
    """Validamos identidad del par, contrato y resultados terminales."""

    def setUp(self):
        """Construimos factores e identificadores exclusivamente sintéticos."""
        self.payload = {
            "id": "a" * 32,
            "digest": "b" * 64,
            "token": "c" * 43,
            "csrf": "d" * 43,
            "password": "synthetic",
            "code": "123456",
        }

    def exchange(self, raw, uid=1001, state="VERIFIED",
                 fail=False):
        """Simulamos el receptor y contamos las ejecuciones solicitadas."""
        calls = []

        def execute(store, payload, **kwargs):
            """Registramos la invocación sin utilizar recursos reales."""
            calls.append(payload)
            if fail:
                raise RuntimeError("synthetic failure")
            return {"state": state}

        client, server = socket.socketpair()
        thread = threading.Thread(
            target=transport.serve,
            args=(server, None, 1001),
            kwargs={
                "execute": execute,
                "identify": lambda conn: uid,
            },
        )

        with client, server:
            client.settimeout(5)
            thread.start()
            client.sendall(raw)
            client.shutdown(socket.SHUT_WR)
            result = client.recv(128)
            thread.join(5)
            self.assertFalse(thread.is_alive())

        return result, len(calls)

    def encoded(self):
        return json.dumps(self.payload).encode() + b"\n"

    def test_verified(self):
        self.assertEqual(
            self.exchange(self.encoded()),
            (b"VERIFIED\n", 1),
        )

    def test_wrong_peer(self):
        self.assertEqual(
            self.exchange(self.encoded(), uid=1002),
            (b"DENIED\n", 0),
        )

    def test_root_is_not_api(self):
        self.assertEqual(
            self.exchange(self.encoded(), uid=0),
            (b"DENIED\n", 0),
        )

    def test_arbitrary_action(self):
        self.payload["action"] = "arbitrary"
        self.assertEqual(
            self.exchange(self.encoded()),
            (b"DENIED\n", 0),
        )

    def test_invalid_digest(self):
        self.payload["digest"] = "invalid"
        self.assertEqual(
            self.exchange(self.encoded()),
            (b"DENIED\n", 0),
        )

    def test_invalid_factor(self):
        self.payload["code"] = "invalid"
        self.assertEqual(
            self.exchange(self.encoded()),
            (b"DENIED\n", 0),
        )

    def test_multiple_frames(self):
        self.assertEqual(
            self.exchange(self.encoded() + b"{}\n"),
            (b"DENIED\n", 0),
        )

    def test_oversized(self):
        self.assertEqual(
            self.exchange(b"x" * 4097 + b"\n"),
            (b"DENIED\n", 0),
        )

    def test_uncertain(self):
        self.assertEqual(
            self.exchange(self.encoded(), fail=True),
            (b"REVIEW_REQUIRED\n", 1),
        )

    def test_nonterminal(self):
        self.assertEqual(
            self.exchange(self.encoded(), state="LINKED"),
            (b"REVIEW_REQUIRED\n", 1),
        )

    def test_no_stimulus(self):
        self.assertEqual(
            self.exchange(
                self.encoded(), state="FAILED_NO_STIMULUS"
            ),
            (b"FAILED_NO_STIMULUS\n", 1),
        )


if __name__ == "__main__":
    unittest.main()
