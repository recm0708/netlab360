"""Contrastamos los puntos de control sin modificar la red real."""

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "operacion"))

import recuperacion_autonoma as auto

class RecoveryCheckpointTests(unittest.TestCase):

    """Contrastamos las transiciones de contratos, marcadores y puntos de control sin ejecutar operaciones sobre la infraestructura."""
    def setUp(self):
        """Preparamos referencias anterior y siguiente con hashes sintéticos para verificar continuidad e invariantes de identidad."""
        self.old = {
            "revision": "a" * 40,
            "reference": {
                "boot_id": "previous",
                "identity": "protected",
            },
            "markers_sha256": {
                name: "a" * 64 for name in auto.MARKERS
            },
        }

        self.new = auto.next_contract(
            self.old,
            {name: "b" * 64 for name in auto.MARKERS},
            "current",
        )

        self.record = {
            "schema": "NETLAB360_RECOVERY_PROGRESS_V1",
            "phase": "NETWORK_READY",
            "boot_id": "current",
            "previous_contract": self.old,
            "next_contract": self.new,
        }

    def test_resume_same_boot(self):
        self.assertEqual(
            auto.checkpoint_contract(
                self.record, self.old, "current"
            ),
            self.new,
        )

    def test_resume_after_contract_publication(self):
        self.assertEqual(
            auto.checkpoint_contract(
                self.record, self.new, "current"
            ),
            self.new,
        )

    def test_previous_committed_boot(self):
        self.assertEqual(
            auto.checkpoint_contract(
                self.record, self.new, "another"
            ),
            self.new,
        )

    def test_previous_uncommitted_boot_rejected(self):
        with self.assertRaisesRegex(
            RuntimeError, "PREVIOUS_BOOT_UNCOMMITTED"
        ):
            auto.checkpoint_contract(
                self.record, self.old, "another"
            )

    def test_partial_network_not_repeated(self):
        self.record["phase"] = "NETWORK_STARTED"
        with self.assertRaisesRegex(
            RuntimeError, "PARTIAL_NETWORK_REVIEW_REQUIRED"
        ):
            auto.checkpoint_contract(
                self.record, self.old, "current"
            )

    def test_modified_contract_rejected(self):
        foreign = deepcopy(self.old)
        foreign["revision"] = "c" * 40

        with self.assertRaisesRegex(
            RuntimeError, "CONTRACT_MISMATCH"
        ):
            auto.checkpoint_contract(
                self.record, foreign, "current"
            )

    def test_checkpoint_cannot_change_identity(self):
        self.new["reference"]["identity"] = "foreign"

        with self.assertRaisesRegex(
            RuntimeError, "CONTENT_INVALID"
        ):
            auto.checkpoint_contract(
                self.record, self.old, "current"
            )

    def test_missing_marker_rejected(self):
        with self.assertRaisesRegex(
            RuntimeError, "MARKERS_INVALID"
        ):
            auto.next_contract(self.old, {}, "current")

    def test_service_readiness_retry_only_once(self):
        """Admitimos un único reintento de disponibilidad después de contrastar operaciones pendientes y gestión administrativa."""
        recovery = Mock()
        service = Mock()
        service.apply.side_effect = [
            RuntimeError("RECOVERY_READINESS_TIMEOUT:OSError"),
            None,
        ]

        with (
            patch.object(auto, "ServiceRecovery", return_value=service),
            patch.object(auto, "verify_transactions") as check,
        ):
            auto.start_services(recovery)

        self.assertEqual(service.apply.call_count, 2)
        check.assert_called_once()
        recovery.verify_management.assert_called_once()

    def test_service_integrity_error_not_retried(self):
        """Impedimos reintentos cuando el error corresponde a contenido protegido incompatible."""
        recovery = Mock()
        service = Mock()
        service.apply.side_effect = RuntimeError(
            "UNIT_CONTENT_CHANGED"
        )

        with patch.object(
            auto, "ServiceRecovery", return_value=service
        ):
            with self.assertRaisesRegex(
                RuntimeError, "UNIT_CONTENT_CHANGED"
            ):
                auto.start_services(recovery)

        service.apply.assert_called_once()

    def test_unresolved_operation_blocks_retry(self):
        """Rechazamos la continuación automática cuando permanece una operación administrativa sin resolver."""
        recovery = Mock()
        service = Mock()
        service.apply.side_effect = RuntimeError(
            "RECOVERY_READINESS_TIMEOUT:OSError"
        )

        with (
            patch.object(auto, "ServiceRecovery", return_value=service),
            patch.object(
                auto, "verify_transactions",
                side_effect=RuntimeError("PENDING_OPERATION"),
            ),
        ):
            with self.assertRaisesRegex(
                RuntimeError, "PENDING_OPERATION"
            ):
                auto.start_services(recovery)

        service.apply.assert_called_once()

    def test_second_timeout_is_not_repeated(self):
        """Limitamos el reintento de servicios para impedir ciclos indefinidos ante una dependencia que continúa indisponible."""
        recovery = Mock()
        service = Mock()
        service.apply.side_effect = RuntimeError(
            "RECOVERY_READINESS_TIMEOUT:OSError"
        )

        with (
            patch.object(auto, "ServiceRecovery", return_value=service),
            patch.object(auto, "verify_transactions"),
        ):
            with self.assertRaisesRegex(
                RuntimeError, "RECOVERY_READINESS_TIMEOUT"
            ):
                auto.start_services(recovery)

        self.assertEqual(service.apply.call_count, 2)

class RecoveryExecutionTests(unittest.TestCase):

    """Reproducimos la ejecución completa y las interrupciones del orquestador mediante contratos temporales y ejecutores simulados."""
    def setUp(self):
        """Aislamos los contratos y puntos de control en un directorio temporal, sustituyendo todas las operaciones reales por dobles de prueba."""
        from contextlib import ExitStack
        from tempfile import TemporaryDirectory

        self.stack = ExitStack()
        self.addCleanup(self.stack.close)

        temp = self.stack.enter_context(TemporaryDirectory())
        self.admin = Path(temp)
        (self.admin / "state").mkdir()

        self.contract_path = self.admin / "contract.json"

        self.old = {
            "schema": "NETLAB360_S08_AUTONOMOUS_PREPARATION_V1",
            "revision": "a" * 40,
            "reference": {"boot_id": "previous"},
            "marker_paths": dict(auto.MARKERS),
            "markers_sha256": {
                name: "a" * 64 for name in auto.MARKERS
            },
            "unit_sha256": {},
            "dropin_sha256": {},
            "autonomous_authorized": True,
            "safeguard_confirmed": True,
        }

        self.hashes = {
            name: "b" * 64 for name in auto.MARKERS
        }

        self.new = auto.next_contract(
            self.old, self.hashes, "current"
        )

        self.stack.enter_context(
            patch.object(auto, "ADMIN", self.admin)
        )

        self.stack.enter_context(
            patch.object(auto, "BOOTSTRAP", self.admin)
        )

        fixed = {
            "verify_source": "a" * 40,
            "boot_id": "current",
            "secure_path": None,
            "verify_pin": None,
            "verify_unit_manifest": None,
            "observe": {},
            "verify_markers": None,
            "verify_transactions": None,
            "verify_quiescent": None,
            "digest": "b" * 64,
            "verify_live_network": None,
        }

        for name, value in fixed.items():
            self.stack.enter_context(
                patch.object(auto, name, return_value=value)
            )

        self.classify = self.stack.enter_context(
            patch.object(auto, "classify")
        )

        self.recovery = Mock()

        self.stack.enter_context(
            patch.object(
                auto, "AutonomousRecovery",
                return_value=self.recovery,
            )
        )

        self.services = self.stack.enter_context(
            patch.object(auto, "start_services")
        )

        auto.atomic_json(self.contract_path, self.old)

        self.args = SimpleNamespace(
            boot=True, check=False
        )

    def record(self, phase="NETWORK_READY"):
        data = {
            "schema": "NETLAB360_RECOVERY_PROGRESS_V1",
            "phase": phase,
            "boot_id": "current",
            "previous_contract": self.old,
        }

        if phase == "NETWORK_READY":
            data["next_contract"] = self.new

        auto.save_progress(data)

    def test_complete_cold_execution(self):
        self.classify.return_value = "ARRANQUE_FRIO_CANDIDATO"

        auto.run_recovery(self.args)

        self.recovery.apply_network.assert_called_once()
        self.services.assert_called_once()

        import json
        self.assertEqual(
            json.loads(self.contract_path.read_text()),
            self.new,
        )
        self.assertIsNone(auto.load_progress())

    def test_failure_then_resume_services(self):
        """Interrumpimos el inicio de servicios después de acreditar la red y comprobamos que la reanudación no repite su reconstrucción."""
        self.classify.return_value = "ARRANQUE_FRIO_CANDIDATO"

        self.services.side_effect = [
            RuntimeError("SIMULATED_SERVICE_FAILURE"),
            None,
        ]

        with self.assertRaisesRegex(
            RuntimeError, "SIMULATED_SERVICE_FAILURE"
        ):
            auto.run_recovery(self.args)

        self.assertEqual(
            auto.load_progress()["phase"],
            "NETWORK_READY",
        )

        self.classify.return_value = (
            "ACTIVA_REQUIERE_VALIDACION_FUNCIONAL"
        )

        auto.run_recovery(self.args)

        self.recovery.apply_network.assert_called_once()
        self.assertEqual(self.services.call_count, 2)
        self.assertIsNone(auto.load_progress())

    def test_partial_network_requires_review(self):
        self.record("NETWORK_STARTED")

        self.classify.return_value = (
            "ESTADO_PARCIAL_REQUIERE_REVISION"
        )

        with self.assertRaisesRegex(
            RuntimeError, "PARTIAL_NETWORK_REVIEW_REQUIRED"
        ):
            auto.run_recovery(self.args)

        self.recovery.apply_network.assert_not_called()
        self.services.assert_not_called()

    def test_resume_after_contract_committed(self):
        self.record()
        auto.atomic_json(self.contract_path, self.new)

        self.classify.return_value = (
            "ACTIVA_REQUIERE_VALIDACION_FUNCIONAL"
        )

        auto.run_recovery(self.args)

        self.recovery.apply_network.assert_not_called()
        self.services.assert_called_once()
        self.assertIsNone(auto.load_progress())

    def test_invalid_live_state_blocks_resume(self):
        self.record()

        self.classify.return_value = (
            "IDENTIDAD_INCOMPATIBLE"
        )

        with self.assertRaisesRegex(
            RuntimeError, "CHECKPOINT_NETWORK_INCOMPLETE"
        ):
            auto.run_recovery(self.args)

        self.services.assert_not_called()
        self.recovery.apply_network.assert_not_called()

if __name__ == "__main__":
    unittest.main()
