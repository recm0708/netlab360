"""Validamos la disponibilidad OpenFlow sin modificar recursos de red."""

import importlib.util
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

SOURCE = (
    Path(__file__).resolve().parents[1]
    / "scripts/laboratorio/s05_sdn_ovs_faucet_aislado.py"
)

SPEC = importlib.util.spec_from_file_location(
    "netlab360_sdn_readiness_test", SOURCE
)

sdn = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sdn)

UUID = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

class OpenFlowReadinessTests(unittest.TestCase):

    """Simulamos la disponibilidad del controlador autorizado sin crear bridges, enlaces ni recursos de red."""
    def test_expected_controller_connected(self):
        """Comprobamos que la conexión corresponde al controlador asociado al bridge previsto y no a otro controlador disponible."""
        # Simulamos la identidad del controlador y el estado de conexión para
        # acreditar el contrato de consulta OpenFlow.
        with patch.object(
            sdn, "ovs",
            side_effect=[
                "[" + UUID + "]",
                '"tcp:127.0.0.1:16653"',
                "true",
            ],
        ) as ovs:
            self.assertTrue(sdn.openflow_connected())
            ovs.assert_any_call(
                "get", "Bridge", sdn.BRIDGE, "controller"
            )
            ovs.assert_any_call(
                "get", "Controller", UUID, "is_connected"
            )

    def test_expected_controller_disconnected(self):
        with patch.object(
            sdn, "ovs",
            side_effect=[
                "[" + UUID + "]",
                '"tcp:127.0.0.1:16653"',
                "false",
            ],
        ):
            self.assertFalse(sdn.openflow_connected())

    def test_missing_controller(self):
        with patch.object(sdn, "ovs", return_value="[]"):
            self.assertFalse(sdn.openflow_connected())

    def test_foreign_controller_rejected(self):
        with patch.object(
            sdn, "ovs",
            side_effect=[
                "[" + UUID + "]",
                '"tcp:127.0.0.1:19999"',
            ],
        ):
            with self.assertRaisesRegex(
                RuntimeError, "SDN_CONTROLLER_TARGET_MISMATCH"
            ):
                sdn.openflow_connected()

    def test_multiple_controllers_rejected(self):
        with patch.object(
            sdn, "ovs",
            return_value="[" + UUID + ", " + UUID + "]",
        ):
            with self.assertRaisesRegex(
                RuntimeError, "SDN_CONTROLLER_REFERENCE_INVALID"
            ):
                sdn.openflow_connected()

    def test_invalid_state_rejected(self):
        with patch.object(
            sdn, "ovs",
            side_effect=[
                "[" + UUID + "]",
                '"tcp:127.0.0.1:16653"',
                "invalid",
            ],
        ):
            with self.assertRaisesRegex(
                RuntimeError, "SDN_CONTROLLER_STATE_INVALID"
            ):
                sdn.openflow_connected()

    def test_delayed_connection(self):
        """Reproducimos una conexión tardía mediante un reloj simulado y exigimos disponibilidad antes del plazo de recuperación."""
        clock = [0.0]

        def sleep(seconds):
            clock[0] += seconds

        with (
            patch.object(
                sdn.time, "monotonic",
                side_effect=lambda: clock[0],
            ),
            patch.object(sdn.time, "sleep", side_effect=sleep),
            patch.object(
                sdn, "openflow_connected",
                side_effect=lambda: clock[0] >= 30,
            ),
        ):
            sdn.wait_openflow(timeout=90)

        self.assertGreaterEqual(clock[0], 30)
        self.assertLess(clock[0], 90)

    def test_timeout_without_network_mutation(self):
        """Agotamos el presupuesto temporal sin ejecutar comandos privilegiados ni reconstruir recursos."""
        clock = [0.0]

        def sleep(seconds):
            clock[0] += seconds

        # Utilizamos un reloj simulado para verificar el agotamiento del plazo
        # sin esperar ni intervenir el controlador real.
        with (
            patch.object(
                sdn.time, "monotonic",
                side_effect=lambda: clock[0],
            ),
            patch.object(sdn.time, "sleep", side_effect=sleep),
            patch.object(
                sdn, "openflow_connected", return_value=False
            ),
            patch.object(sdn, "root") as root,
        ):
            with self.assertRaisesRegex(
                RuntimeError, "no establecieron canal OpenFlow"
            ):
                sdn.wait_openflow(timeout=12)

            root.assert_not_called()

        self.assertEqual(clock[0], 12)

    def test_transient_query_timeout(self):
        """Simulamos una consulta temporalmente agotada y comprobamos que la espera continúa hasta confirmar la conexión."""
        clock = [0.0]

        def sleep(seconds):
            clock[0] += seconds

        # Reproducimos consultas transitoriamente vencidas para comprobar la
        # tolerancia del mecanismo de espera.
        with (
            patch.object(
                sdn.time, "monotonic",
                side_effect=lambda: clock[0],
            ),
            patch.object(sdn.time, "sleep", side_effect=sleep),
            patch.object(
                sdn, "openflow_connected",
                side_effect=[
                    subprocess.TimeoutExpired("ovs-vsctl", 1),
                    False,
                    True,
                ],
            ),
        ):
            sdn.wait_openflow(timeout=90)

    def test_identity_error_not_retried(self):
        """Impedimos que un controlador con identidad incompatible sea tratado como un problema transitorio de disponibilidad."""
        # Exigimos rechazo inmediato cuando la identidad del controlador no
        # coincide, sin tratarlo como retraso recuperable.
        with (
            patch.object(
                sdn, "openflow_connected",
                side_effect=RuntimeError(
                    "SDN_CONTROLLER_TARGET_MISMATCH"
                ),
            ) as check,
            patch.object(sdn.time, "sleep") as sleep,
        ):
            with self.assertRaisesRegex(
                RuntimeError, "SDN_CONTROLLER_TARGET_MISMATCH"
            ):
                sdn.wait_openflow()

            check.assert_called_once()
            sleep.assert_not_called()

if __name__ == "__main__":
    unittest.main()
