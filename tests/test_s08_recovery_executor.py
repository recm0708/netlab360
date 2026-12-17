"""Verificamos la custodia y los contratos del ejecutor guiado."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT / "operacion"))

import recuperacion_guiada as guided
import recuperacion_red as network
import recuperacion_servicios as services


# Aislamos los marcadores en un directorio temporal para comprobar custodia sin acceder al estado operacional.
class RecoveryCustodyTests(unittest.TestCase):

    def setUp(self):

        self.temp = tempfile.TemporaryDirectory()

        self.addCleanup(self.temp.cleanup)

        self.base = Path(self.temp.name).resolve()

        self.source = self.base / "original.json"
        self.dest = self.base / "archive.json"

        self.source.write_text('{"owner":"test"}')

        self.hash = guided.digest(self.source)

    def test_archive_preserves_content(self):

        guided.archive_marker(
            self.source, self.dest, self.hash
        )

        self.assertFalse(self.source.exists())

        self.assertEqual(
            guided.digest(self.dest), self.hash
        )

    def test_hash_mismatch_preserves_source(self):

        with self.assertRaisesRegex(
            RuntimeError, "MARKER_HASH_MISMATCH"
        ):

            guided.archive_marker(
                self.source, self.dest, "bad"
            )

        self.assertTrue(self.source.exists())

        self.assertFalse(self.dest.exists())

    # Una custodia anterior debe permanecer intacta y el origen no debe retirarse si el destino ya existe.
    def test_existing_archive_not_overwritten(self):

        self.dest.write_text("original archive")

        with self.assertRaisesRegex(
            RuntimeError, "MARKER_ARCHIVE_EXISTS"
        ):

            guided.archive_marker(
                self.source, self.dest, self.hash
            )

        self.assertTrue(self.source.exists())

        self.assertEqual(
            self.dest.read_text(), "original archive"
        )

    def test_symbolic_source_rejected(self):

        link = self.base / "symbolic.json"

        link.symlink_to(self.source)

        with self.assertRaises(RuntimeError):

            guided.archive_marker(
                link, self.dest, self.hash
            )

        self.assertTrue(self.source.exists())


# Simulamos el despacho de acciones y verificamos que las guardas impiden iniciar recursos no autorizados.
class RecoveryExecutionTests(unittest.TestCase):

    def test_handlers_cover_catalog(self):

        recovery = guided.GuidedRecovery({
            "reference": {}
        })

        required = {
            action.kind
            for action in network.plan()
        }

        self.assertEqual(
            set(recovery.handlers()), required
        )

    def test_dispatch_integration(self):

        recovery = guided.GuidedRecovery({
            "reference": {}
        })

        with patch.object(
            guided, "dispatch"
        ) as dispatch:

            recovery.apply_network()

        dispatch.assert_called_once()

    # Una guarda de arranque fallida debe impedir que se invoque el inicio de los routers.
    def test_guard_abort_prevents_other_actions(self):

        recovery = guided.GuidedRecovery({
            "reference": {}
        })

        handlers = {
            action.kind: Mock()
            for action in network.plan()
        }

        handlers["cold_boot_guard"].side_effect = (
            RuntimeError("ACTIVE_HOST")
        )

        with patch.object(
            recovery, "handlers",
            return_value=handlers,
        ):

            with self.assertRaises(RuntimeError):

                recovery.apply_network()

        handlers[
            "start_existing_routers"
        ].assert_not_called()

    def test_arm_permissions_fail_closed(self):

        with patch.object(
            guided, "root",
            return_value="root:root 755 directory",
        ) as root:

            with self.assertRaisesRegex(
                RuntimeError, "ARM_DIRECTORY_INSECURE"
            ):

                guided.read_arm()

        self.assertEqual(root.call_count, 1)


# Contrastamos el catálogo y las dependencias sin llamar a systemd ni alterar servicios reales.
class RecoveryServiceTests(unittest.TestCase):

    def test_all_units_unique(self):

        units = [
            unit for _, names in services.STAGES
            for unit in names
        ]

        self.assertEqual(len(units), 19)
        self.assertEqual(len(set(units)), 19)

    def test_network_and_runtime_before_services(self):

        actions = services.plan()

        self.assertEqual(
            [action.kind for action in actions[:3]],
            [
                "verify_network",
                "verify_runtime_directories",
                "verify_installed_units",
            ],
        )

    # Fijamos las precedencias entre receptores, relays, sockets y proveedores; la consola se inicia al final.
    def test_dependencies_ordered(self):

        units = [
            unit for _, names in services.STAGES
            for unit in names
        ]

        # Verificamos el orden relativo de servicios dependientes para impedir
        # una recuperación prematura.
        for before, after in (
            (
                "netlab360-s08-observe-bb-hq.service",
                "netlab360-s08-observe-relay-hq.service",
            ),
            (
                "netlab360-s08-alert-receiver.service",
                "netlab360-s08-alert-am.service",
            ),
            (
                "netlab360-s08-rag.socket",
                "netlab360-s08-rag.service",
            ),
            (
                "netlab360-s08-rfc-verify.socket",
                "netlab360-s08-rfc.service",
            ),
            (
                "netlab360-s08-rfc-identity.socket",
                "netlab360-s08-rfc-execute.socket",
            ),
            (
                "netlab360-s08-rfc-execute.socket",
                "netlab360-s08-console.service",
            ),
        ):

            self.assertLess(
                units.index(before), units.index(after)
            )

        self.assertEqual(
            units[-1], "netlab360-s08-console.service"
        )

    def test_no_infrastructure_mutations_in_services_plan(self):

        actions = services.plan()

        self.assertFalse(
            any(
                "docker" in " ".join(action.args)
                or " enroll" in " ".join(action.args)
                for action in actions
            )
        )


if __name__ == "__main__":
    unittest.main()
