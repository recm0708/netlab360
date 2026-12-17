"""Validamos el contrato y aislamiento del trabajador RFC web."""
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

from api import rfc_web_worker as worker


class WorkerTests(unittest.TestCase):
    """Comprobamos el transporte sin credenciales ni recursos reales."""

    def exchange(self, raw, uid=0, accepted=True):
        """Simulamos un par Unix y registramos llamadas al verificador."""
        calls = []

        def verify(directory, proof, consume):
            """Registramos exclusivamente los argumentos sintéticos."""
            calls.append((directory, proof, consume))
            return accepted

        client, server = socket.socketpair()

        thread = threading.Thread(
            target=worker.serve,
            args=(server, "/synthetic"),
            kwargs={
                "verify": verify,
                "identify": lambda conn: uid,
            },
        )

        with client, server:
            client.settimeout(5)
            thread.start()
            client.sendall(raw)
            client.shutdown(socket.SHUT_WR)
            answer = client.recv(64)
            thread.join(5)
            self.assertFalse(thread.is_alive())

        return answer, calls

    def test_root_peer(self):
        payload = {"consume": True, "proof": {}}
        answer, calls = self.exchange(
            json.dumps(payload).encode() + b"\n"
        )
        self.assertEqual(answer, b"VALID\n")
        self.assertEqual(len(calls), 1)

    def test_nonroot_peer(self):
        answer, calls = self.exchange(
            b'{"consume":true,"proof":{}}\n',
            uid=1000,
        )
        self.assertEqual(answer, b"DENIED\n")
        self.assertEqual(calls, [])

    def test_rejected_identity(self):
        answer, _ = self.exchange(
            b'{"consume":true,"proof":{}}\n',
            accepted=False,
        )
        self.assertEqual(answer, b"DENIED\n")

    def test_duplicate_key(self):
        answer, calls = self.exchange(
            b'{"consume":true,"consume":false,"proof":{}}\n'
        )
        self.assertEqual(answer, b"DENIED\n")
        self.assertEqual(calls, [])

    def test_arbitrary_command(self):
        answer, calls = self.exchange(
            b'{"consume":true,"proof":{},"command":"test"}\n'
        )
        self.assertEqual(answer, b"DENIED\n")
        self.assertEqual(calls, [])

    def test_invalid_consume(self):
        answer, calls = self.exchange(
            b'{"consume":1,"proof":{}}\n'
        )
        self.assertEqual(answer, b"DENIED\n")
        self.assertEqual(calls, [])

    def test_multiple_frames(self):
        answer, calls = self.exchange(
            b'{"consume":true,"proof":{}}\n{}\n'
        )
        self.assertEqual(answer, b"DENIED\n")
        self.assertEqual(calls, [])

    def test_missing_terminator(self):
        answer, calls = self.exchange(
            b'{"consume":true,"proof":{}}'
        )
        self.assertEqual(answer, b"DENIED\n")
        self.assertEqual(calls, [])

    def test_oversized_frame(self):
        answer, calls = self.exchange(
            b"x" * (worker.LIMIT + 1) + b"\n"
        )
        self.assertEqual(answer, b"DENIED\n")
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
