"""Contrastamos extracción exacta, integridad y rechazo de recursos ambiguos."""
import io
from pathlib import Path
import runpy
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HELPER = runpy.run_path(str(ROOT / "scripts/s08/artefactos_observabilidad.py"))


class ArtefactosTests(unittest.TestCase):
    """Ejercitamos archivos sintéticos sin descargar ni iniciar binarios."""
    def test_catalog(self):
        for name in HELPER["CATALOG"]:
            prefix, sha, url = HELPER["identity"](ROOT, name)
            self.assertTrue(prefix.startswith(name + "-"))
            self.assertEqual(len(sha), 64)
            self.assertTrue(url.endswith(prefix + ".tar.gz"))

    def test_regular_and_existing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "release.tar.gz"
            with tarfile.open(archive, "w:gz") as tar:
                member = tarfile.TarInfo("release/bin")
                member.size = 3
                tar.addfile(member, io.BytesIO(b"abc"))
            dest = root / "bin"
            HELPER["extract_one"](archive, "release", "bin", dest)
            self.assertEqual(dest.read_bytes(), b"abc")
            with self.assertRaises(ValueError):
                HELPER["extract_one"](archive, "release", "bin", dest)

    # Rechazamos enlaces simbolicos y miembros duplicados sin publicar archivos.
    def test_symlink_and_duplicate(self):
        for duplicate in (False, True):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                archive = root / "release.tar.gz"
                with tarfile.open(archive, "w:gz") as tar:
                    for _ in range(2 if duplicate else 1):
                        member = tarfile.TarInfo("release/bin")
                        if duplicate:
                            member.size = 3
                            tar.addfile(member, io.BytesIO(b"abc"))
                        else:
                            member.type = tarfile.SYMTYPE
                            member.linkname = "/etc/passwd"
                            tar.addfile(member)
                with self.assertRaises(ValueError):
                    HELPER["extract_one"](archive, "release", "bin", root / "bin")
                self.assertFalse((root / "bin").exists())

    def test_invalid_cached_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "release.tar.gz").write_bytes(b"invalid")
            with self.assertRaises(ValueError):
                HELPER["archive_for"](root, "release", "0" * 64, "https://example.invalid")
