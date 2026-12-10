"""Comprobamos las guardas del broker temporal sin activar servicios."""
import importlib
import importlib.util
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT/'servicios/consola-s08/api'
NAME = 'netlab360_s08_rfc_broker_test'
spec = importlib.util.spec_from_file_location(NAME, PKG/'__init__.py', submodule_search_locations=[str(PKG)])
module = importlib.util.module_from_spec(spec)
sys.modules[NAME] = module
spec.loader.exec_module(module)
broker = importlib.import_module(NAME+'.rfc_noop_broker')

# Rechazamos rutas relativas, ancestros inseguros, sockets ajenos y grupos inesperados.
class BrokerTests(unittest.TestCase):
    def test_relative_path(self):
        with self.assertRaises(ValueError):
            broker.trusted_dir(Path('.'))

    def test_untrusted_ancestor(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                broker.trusted_dir(Path(d))

    def test_wrong_socket_name(self):
        with patch.object(broker, 'trusted_dir'):
            with self.assertRaises(ValueError):
                broker.listen(Path('/run/other.sock'), os.getegid())

    def test_existing_path_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'rfc-noop.sock'
            p.write_text('original')
            with patch.object(broker, 'trusted_dir'):
                with self.assertRaises(ValueError):
                    broker.listen(p, os.getegid())
            self.assertEqual(p.read_text(), 'original')

    def test_existing_symlink_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'rfc-noop.sock'
            p.symlink_to(Path(d)/'absent')
            with patch.object(broker, 'trusted_dir'):
                with self.assertRaises(ValueError):
                    broker.listen(p, os.getegid())
            self.assertTrue(p.is_symlink())

    def test_wrong_group_rejected(self):
        with patch.object(broker, 'trusted_dir'):
            with self.assertRaises(ValueError):
                broker.listen(Path('/run/rfc-noop.sock'), os.getegid()+1)

if __name__ == '__main__':
    unittest.main()
