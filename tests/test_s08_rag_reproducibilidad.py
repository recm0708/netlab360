"""Comprobamos los verificadores operacionales con artefactos sintéticos."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
VERIFY = ROOT / 'scripts/s08/verificar_modelo_rag.py'
COMPARE = ROOT / 'scripts/s08/comparar_systemd_rag.py'
TYPE = 'application/vnd.docker.distribution.manifest.v2+json'
TAG = '4b-instruct-2507-q4_K_M'


# Verificamos el modelo RAG y sus archivos contra el inventario esperado, rechazando corrupción y enlaces externos.
class ReproducibilityTests(unittest.TestCase):
    def fixture(self, root):
        blobs = root / 'blobs'
        blobs.mkdir()
        def blob(raw, media):
            digest = hashlib.sha256(raw).hexdigest()
            (blobs / ('sha256-' + digest)).write_bytes(raw)
            return {'digest': 'sha256:' + digest, 'size': len(raw), 'mediaType': media}
        config = blob(b'{}', 'application/vnd.docker.container.image.v1+json')
        weights = blob(b'synthetic-model', 'application/vnd.ollama.image.model')
        child = {'schemaVersion': 2, 'mediaType': TYPE, 'config': config, 'layers': [weights]}
        leaf = blob(json.dumps(child).encode(), TYPE)
        legacy = root / 'manifests/registry.ollama.ai/library/qwen3' / TAG
        legacy.parent.mkdir(parents=True)
        legacy.write_text(json.dumps({**child, 'layers': [weights, leaf]}))
        tag = root / 'manifests-v2/ollama.com/library/qwen3' / TAG
        tag.parent.mkdir(parents=True)
        tag.symlink_to(os.path.relpath(blobs / ('sha256-' + leaf['digest'][7:]), tag.parent))
        return leaf['digest'][7:], blobs / ('sha256-' + weights['digest'][7:]), tag

    def execute(self, root, digest):
        return subprocess.run([sys.executable, '-I', '-B', str(VERIFY), str(root), digest],
                              capture_output=True, text=True, timeout=20)

    def test_rag_model_valid(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            digest, _, _ = self.fixture(root)
            result = self.execute(root, digest)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)['digest'], digest)

    def test_rag_model_corrupt_blob(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            digest, weight, _ = self.fixture(root)
            weight.write_bytes(b'corrupt')
            self.assertNotEqual(self.execute(root, digest).returncode, 0)

    def test_rag_model_link_outside(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            digest, _, tag = self.fixture(root)
            tag.unlink()
            tag.symlink_to('/etc/passwd')
            self.assertNotEqual(self.execute(root, digest).returncode, 0)

    def test_rag_systemd_dynamic_fields_only(self):
        with tempfile.TemporaryDirectory() as directory:
            before, after = (Path(directory) / n for n in ('before', 'after'))
            text = 'TimersMonotonic={ OnUnitActiveUSec=5min ; next_elapse=10 }\nUser=netlab360-s08-api\n'
            before.write_text(text)
            after.write_text(text.replace('next_elapse=10', 'next_elapse=20'))
            def compare():
                return subprocess.run([sys.executable, '-I', '-B', str(COMPARE), str(before), str(after)],
                                      capture_output=True, text=True, timeout=20)
            self.assertEqual(compare().returncode, 0)
            after.write_text(text.replace('5min', '10min'))
            self.assertNotEqual(compare().returncode, 0)
