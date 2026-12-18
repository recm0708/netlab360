"""Comprobamos el ciclo de vida Unix del relay sin mutar la infraestructura."""
import importlib.util
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "netlab360_relay_restart", ROOT / "scripts/s08/sondas_continuas.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class RelayRestartTests(unittest.TestCase):
    """Contrastamos recursos Unix reales en directorios temporales privados."""

    def setUp(self):
        """Preparamos un directorio independiente para cada caso."""
        temporary = tempfile.TemporaryDirectory(prefix="nl360-")
        self.addCleanup(temporary.cleanup)
        self.runtime = Path(temporary.name).resolve()
        self.directory = self.runtime / "hq"
        self.directory.mkdir(mode=0o700)
        self.path = self.directory / "probe.sock"

    def bind(self):
        """Creamos un socket privado con identidad equivalente a la operacional."""
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(listener.close)
        listener.bind(str(self.path))
        self.path.chmod(0o600)
        listener.listen(1)
        return listener

    def test_stale_socket_removed(self):
        """Recuperamos el socket dejado por un proceso que ya no escucha."""
        self.bind().close()
        with MODULE.relay_guard(self.path):
            self.assertFalse(self.path.exists())

    def test_live_socket_preserved(self):
        """Conservamos un listener aunque no haya adquirido nuestro lock."""
        self.bind()
        inode = self.path.lstat().st_ino
        with self.assertRaisesRegex(RuntimeError, "RELAY_SOCKET_ACTIVE"):
            with MODULE.relay_guard(self.path):
                self.fail("No debe adquirirse")
        self.assertEqual(self.path.lstat().st_ino, inode)

    def test_regular_file_preserved(self):
        """Rechazamos archivos regulares en la ruta del socket."""
        self.path.write_text("conservar")
        with self.assertRaisesRegex(RuntimeError, "RELAY_SOCKET_UNSAFE"):
            MODULE.remove_stale_socket(self.path)
        self.assertEqual(self.path.read_text(), "conservar")

    def test_symlink_preserved(self):
        """No seguimos ni retiramos enlaces simbólicos."""
        target = self.directory / "other"
        target.write_text("conservar")
        self.path.symlink_to(target)
        with self.assertRaisesRegex(RuntimeError, "RELAY_SOCKET_UNSAFE"):
            MODULE.remove_stale_socket(self.path)
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(target.read_text(), "conservar")

    def test_parallel_start_blocked(self):
        """Exigimos exclusión mutua incluso si todavía no existe el socket."""
        with MODULE.relay_guard(self.path):
            with self.assertRaisesRegex(RuntimeError, "RELAY_ALREADY_RUNNING"):
                with MODULE.relay_guard(self.path):
                    self.fail("No debe adquirirse")
        with MODULE.relay_guard(self.path):
            self.assertFalse(self.path.exists())

    def test_untrusted_directory_rejected(self):
        """No operamos en un directorio con permisos más amplios."""
        self.directory.chmod(0o755)
        with self.assertRaisesRegex(RuntimeError, "RELAY_DIRECTORY_UNSAFE"):
            with MODULE.relay_guard(self.path):
                self.fail("No debe adquirirse")

    def test_two_consecutive_starts(self):
        """Abrimos y cerramos dos servidores Unix reales sin dejar sockets."""
        with patch.object(MODULE, "RUNTIME", self.runtime), patch.object(
            MODULE.Relay, "serve_forever", return_value=None
        ):
            for _ in range(2):
                MODULE.relay("HQ")
                self.assertFalse(self.path.exists())

    def test_exception_releases_socket(self):
        """Liberamos el socket al salir por una excepción del servidor."""
        with patch.object(MODULE, "RUNTIME", self.runtime), patch.object(
            MODULE.Relay, "serve_forever", side_effect=RuntimeError("SIMULATED")
        ):
            with self.assertRaisesRegex(RuntimeError, "SIMULATED"):
                MODULE.relay("HQ")
        self.assertFalse(self.path.exists())
        with MODULE.relay_guard(self.path):
            self.assertFalse(self.path.exists())
