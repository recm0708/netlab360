"""Comprobamos la reconstrucción aislada y sus condiciones de seguridad."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('rag_release_test', ROOT / 'scripts/s08/preparar_release_rag.py')
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


# Contrastamos un árbol sintético de aprovisionamiento y rechazamos enlaces ajenos o destinos existentes.
class RagProvisionTests(unittest.TestCase):
    def test_reject_external_engine_link(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'outside').symlink_to('/etc/passwd')
            with self.assertRaises(ValueError):
                release.tree_identity(root)

    def test_reject_existing_destination(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ('repo', 'motor', 'models', 'destination'):
                (root / name).mkdir()
            existing = root / 'destination/keep'
            existing.write_text('conservar')
            with patch.object(release.os, 'geteuid', return_value=1000):
                with self.assertRaises(FileExistsError):
                    release.prepare(root / 'repo', 'a'*40, root / 'motor',
                                    root / 'models', root / 'destination')
            self.assertEqual(existing.read_text(), 'conservar')

    # Construimos una estructura temporal del repositorio, motor y modelos para validar su aprovisionamiento.
    def test_prepare_synthetic_tree(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ('repo', 'motor/bin', 'models/blobs'):
                (root / name).mkdir(parents=True)
            engine = root / 'motor/bin/ollama'
            engine.write_text('motor sintético')
            engine.chmod(0o755)
            (root / 'models/blobs/sample').write_bytes(b'modelo sintetico')
            dest = root / 'destination'
            identity = {'digest': release.DIGEST, 'blobs': {'sample': 1}}
            with patch.object(release.os, 'geteuid', return_value=1000), \
                 patch.object(release, 'git_file', return_value=b'# fixture\n'), \
                 patch.object(release, 'verify_model', return_value=identity):
                report = release.prepare(root / 'repo', 'a'*40, root / 'motor',
                                         root / 'models', dest)
            self.assertEqual(report['provider_files'], 6)
            self.assertEqual(report['units'], 2)
            self.assertEqual(report['package_markers'], 2)
            self.assertEqual((dest / 'opt/netlab360-s08-rag/repo/scripts/__init__.py').read_bytes(), release.MARKER)
            self.assertEqual((dest / 'opt/netlab360-s08-rag/motor/bin/ollama').read_bytes(), engine.read_bytes())
            self.assertEqual((dest / 'var/lib/netlab360-s08-rag/models/blobs/sample').read_bytes(), b'modelo sintetico')
            self.assertEqual((dest / 'etc/netlab360-s08-rag/model.env').stat().st_mode & 0o777, 0o600)
