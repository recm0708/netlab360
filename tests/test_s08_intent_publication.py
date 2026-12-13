"""Validamos publicación de intención y conservación del RCA."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import stat
import sys
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT / "scripts/s07"))
sys.path.insert(0, str(ROOT / "scripts/s08"))

import auditoria_intent as acquisition
import contrato_intent as intent
import contrato_rca as rca
import publicar_intent as publisher
import publicar_rca as supervisor

from test_s08_intent_contract import observations, STAMP


# Verificamos publicación atómica, vigencia y separación entre resultados RCA e intención.
class IntentPublicationTests(unittest.TestCase):

    def setUp(self):
        self.snapshot, self.costs = observations()
        self.value = intent.build(
            self.snapshot, self.costs
        )
        self.raw = rca.canonical(self.value)

    # Comprobamos que la publicación conserva los datos esperados y no deja residuos temporales.
    def test_atomic_publication(self):

        with TemporaryDirectory() as directory:

            path = Path(directory)

            original = path / "diagnostics.json"
            original.write_bytes(b"RCA_ORIGINAL")

            with (
                patch.object(publisher, "DIRECTORY", path),
                patch.object(publisher, "check_directory"),
                patch.object(publisher, "now", return_value=STAMP),
                patch.object(publisher.os, "fchown")
            ):
                publisher.publish(self.raw, 123)

            target = path / "intent.json"

            self.assertEqual(
                intent.validate(target.read_bytes()),
                self.value
            )

            self.assertEqual(
                stat.S_IMODE(target.stat().st_mode),
                0o640
            )

            self.assertEqual(
                original.read_bytes(),
                b"RCA_ORIGINAL"
            )

            self.assertFalse(
                list(path.glob(".intent-*"))
            )

    # Simulamos un fallo de sustitución y exigimos conservar el resultado previo.
    def test_failed_replacement_preserves_previous(self):

        with TemporaryDirectory() as directory:

            path = Path(directory)
            target = path / "intent.json"
            target.write_bytes(b"PREVIOUS")

            with (
                patch.object(publisher, "DIRECTORY", path),
                patch.object(publisher, "check_directory"),
                patch.object(publisher, "now", return_value=STAMP),
                patch.object(publisher.os, "fchown"),
                patch.object(
                    publisher.os,
                    "replace",
                    side_effect=OSError("TEST")
                )
            ):

                with self.assertRaises(OSError):
                    publisher.publish(self.raw, 123)

            self.assertEqual(
                target.read_bytes(),
                b"PREVIOUS"
            )

            self.assertFalse(
                list(path.glob(".intent-*"))
            )

    def test_stale_publication_rejected(self):

        with (
            patch.object(
                publisher, "now",
                return_value="2026-11-24T03:02:00Z"
            ),
            patch.object(publisher, "check_directory") as check
        ):

            with self.assertRaisesRegex(ValueError, "WINDOW"):
                publisher.publish(self.raw, 123)

        check.assert_not_called()

    # Rechazamos una proyección que atribuye aprobación antes de comprobar siquiera el directorio de publicación.
    def test_invalid_contract_not_published(self):

        altered = dict(self.value)
        altered["approval_granted"] = True

        with patch.object(
            publisher, "check_directory"
        ) as check:

            with self.assertRaises(ValueError):
                publisher.publish(
                    rca.canonical(altered), 123
                )

        check.assert_not_called()

    # Vinculamos la adquisición y publicación de intención al mismo corte observado.
    def test_publish_for_same_cut(self):

        deadline = time.monotonic() + 30

        with (
            patch.object(publisher.os, "geteuid", return_value=0),
            patch.object(publisher, "now", return_value=STAMP),
            patch.object(
                acquisition, "collect",
                return_value=self.costs
            ) as collect,
            patch.object(publisher, "publish") as publish
        ):

            value = publisher.publish_for_cut(
                self.snapshot, 123, deadline
            )

        self.assertEqual(value, self.value)

        collect.assert_called_once_with(
            deadline=deadline
        )

        publish.assert_called_once_with(
            self.raw, 123
        )

    # Una observación RCA vencida impide iniciar la auditoría de intención.
    def test_stale_rca_does_not_start_audit(self):

        with (
            patch.object(publisher.os, "geteuid", return_value=0),
            patch.object(
                publisher, "now",
                return_value="2026-11-24T03:02:00Z"
            ),
            patch.object(acquisition, "collect") as collect
        ):

            with self.assertRaisesRegex(ValueError, "WINDOW"):
                publisher.publish_for_cut(
                    self.snapshot, 123,
                    time.monotonic() + 30
                )

        collect.assert_not_called()

    # Verificamos que un plazo agotado impida consultar la propiedad de los recursos y realizar lecturas privilegiadas.
    def test_acquisition_deadline_before_privileged_reads(self):

        with (
            patch.object(acquisition.os, "geteuid", return_value=0),
            patch.object(
                acquisition.supervisor, "ownership"
            ) as ownership
        ):

            with self.assertRaisesRegex(RuntimeError, "DEADLINE"):
                acquisition.collect(
                    deadline=time.monotonic() - 1
                )

        ownership.assert_not_called()

    # Comprobamos que el fallo de intención se registra sin propagarlo al resultado RCA.
    def test_intent_failure_does_not_propagate(self):

        with (
            patch.object(
                publisher,
                "publish_for_cut",
                side_effect=RuntimeError("PRIVATE_CONFIG")
            ),
            patch("builtins.print") as output
        ):

            result = supervisor.publish_intent_after_rca(
                self.snapshot,
                123,
                time.monotonic()
            )

        self.assertFalse(result)

        output.assert_called_once_with(
            "INTENT=OMITIDO ERROR=RuntimeError",
            flush=True
        )

    # Verificamos el orden de publicación para preservar la disponibilidad del resultado RCA.
    def test_rca_publication_priority(self):

        source = (
            ROOT / "scripts/s08/publicar_rca.py"
        ).read_text(encoding="utf-8")

        main = source.split("def main():", 1)[1]

        self.assertLess(
            main.index("publish(raw, api_group)"),
            main.index("publish_intent_after_rca(")
        )

        self.assertLess(
            main.index("publish_intent_after_rca("),
            main.index("os.close(lock)")
        )


if __name__ == "__main__":
    unittest.main()
