"""Probamos contratos de recuperación sin mutar el entorno."""

from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT / "operacion"))

import recuperacion_runtime as runtime
import recuperacion_servicios as services
import recuperacion_unidades as units


class PersistentUnitTests(unittest.TestCase):

    def test_preserves_security_properties(self):

        source = (
            "[Unit]\nTransient=yes\n"
            "[Service]\n"
            "User=netlab360-s08-worker\n"
            "ExecStart=/usr/bin/true\n"
            "NoNewPrivileges=yes\n"
            "CapabilityBoundingSet=CAP_NET_RAW\n"
        )

        self.assertEqual(
            units.persistent_definition(
                units.NONPERSISTENT[0], source
            ),
            source.replace("Transient=yes\n", ""),
        )

    def test_rejects_foreign_unit(self):

        with self.assertRaises(ValueError):
            units.persistent_definition(
                "ssh.service", "[Service]\n"
            )

    def test_rejects_incomplete_service(self):

        with self.assertRaises(ValueError):
            units.persistent_definition(
                units.NONPERSISTENT[0], "[Service]\n"
            )

    def test_rejects_incomplete_socket(self):

        with self.assertRaises(ValueError):
            units.persistent_definition(
                "netlab360-s08-alert-read.socket",
                "[Socket]\n",
            )

    def test_refuses_overwrite(self):

        with tempfile.TemporaryDirectory() as tmp:

            source = Path(tmp) / "source"
            destination = Path(tmp) / "destination"

            source.write_text(
                "[Service]\nExecStart=/usr/bin/true\n"
            )

            destination.write_text("original")

            with self.assertRaises(FileExistsError):
                units.prepare(
                    units.NONPERSISTENT[0],
                    source,
                    destination,
                )

            self.assertEqual(
                destination.read_text(), "original"
            )

    def test_template_uses_cat_not_show(self):

        path = (
            "/etc/systemd/system/" + units.TEMPLATE
        )

        with patch.object(
            runtime, "read",
            return_value=(
                "# " + path
                + "\n[Service]\nExecStart=/usr/bin/true"
            ),
        ) as read:

            self.assertEqual(
                runtime.effective_unit(units.TEMPLATE),
                Path(path),
            )

            read.assert_called_once_with(
                "sudo", "-n", "systemctl",
                "cat", units.TEMPLATE,
            )

    def test_template_rejects_dropins(self):

        source = (
            "# /etc/systemd/system/" + units.TEMPLATE
            + "\n[Service]\n"
            "# /etc/systemd/system/"
            + units.TEMPLATE
            + ".d/override.conf\n[Service]\n"
        )

        with patch.object(
            runtime, "read", return_value=source
        ):

            with self.assertRaisesRegex(
                RuntimeError,
                "TEMPLATE_EFFECTIVE_PATH_INVALID",
            ):
                runtime.effective_unit(units.TEMPLATE)


class ServiceRuntimeTests(unittest.TestCase):

    def test_complete_catalog(self):

        self.assertEqual(
            len(runtime.UNITS_S08), 17
        )

        self.assertEqual(
            len(set(runtime.UNITS_ALL)), 25
        )

    def test_missing_handlers_abort(self):

        handler = Mock()

        with self.assertRaises(ValueError):
            services.dispatch_services({
                "verify_network": handler
            })

        handler.assert_not_called()

    def test_guard_failure_stops_sequence(self):

        handlers = {
            action.kind: Mock()
            for action in services.plan()
        }

        handlers["verify_network"].side_effect = (
            RuntimeError("NETWORK_NOT_READY")
        )

        with self.assertRaises(RuntimeError):
            services.dispatch_services(handlers)

        handlers["start_unit"].assert_not_called()

    def test_foreign_unit_cannot_start(self):

        with patch.object(
            runtime.subprocess, "run"
        ) as run:

            with self.assertRaises(RuntimeError):
                runtime.ServiceRecovery(None).start_unit(
                    "ssh.service"
                )

            run.assert_not_called()

    def test_incomplete_manifest_rejected(self):

        with self.assertRaisesRegex(
            RuntimeError,
            "UNIT_MANIFEST_INCOMPLETE",
        ):
            runtime.verify_unit_manifest({})

    def test_active_boot_unit_rejected(self):

        with patch.object(
            runtime, "read", return_value="active"
        ):

            with self.assertRaisesRegex(
                RuntimeError,
                "UNEXPECTED_BOOT_UNIT_STATE",
            ):
                runtime.verify_quiescent()

    def test_service_handlers_complete(self):

        class Guided:
            verify_management = Mock()

        self.assertEqual(
            set(runtime.ServiceRecovery(Guided()).handlers()),
            {
                action.kind
                for action in services.plan()
            },
        )

    def test_missing_targets_rejected(self):

        with patch.object(
            runtime, "get_json",
            return_value={
                "status": "success",
                "data": {"activeTargets": []},
            },
        ):
            self.assertFalse(
                runtime.prometheus_ready()
            )

    def test_receiver_plain_text(self):

        with (
            patch.object(
                runtime, "get_bytes",
                return_value=b"OK\n",
            ),
            patch.object(
                runtime, "get_json",
                return_value={
                    "status": "success",
                    "data": {
                        "activeAlertmanagers": [{
                            "url":
                            "http://127.0.0.1:9093/api/v2/alerts"
                        }]
                    },
                },
            ),
        ):
            self.assertTrue(
                runtime.alerting_ready()
            )

    @staticmethod
    def rows(value):

        return [
            {
                "metric": {"probe_id": probe},
                "value": [time.time(), str(value)],
            }
            for probe in sorted(runtime.PROBES)
        ]

    def test_fresh_probes_accepted(self):

        with patch.object(
            runtime, "prom_query",
            side_effect=[
                self.rows(1),
                self.rows(time.time()),
            ],
        ):
            self.assertTrue(runtime.probes_ready())

    def test_stale_probes_rejected(self):

        with patch.object(
            runtime, "prom_query",
            side_effect=[
                self.rows(1),
                self.rows(time.time() - 600),
            ],
        ):
            self.assertFalse(runtime.probes_ready())

    def test_failed_probes_rejected(self):

        with patch.object(
            runtime, "prom_query",
            return_value=self.rows(0),
        ):
            self.assertFalse(runtime.probes_ready())

    def test_unknown_probe_rejected(self):

        rows = self.rows(1)

        rows[0]["metric"]["probe_id"] = "foreign"

        with patch.object(
            runtime, "prom_query",
            return_value=rows,
        ):
            self.assertFalse(runtime.probes_ready())



class DropInContractTests(unittest.TestCase):

    def test_console_known_dropin(self):

        unit = runtime.CONSOLE_UNIT

        with patch.object(
            runtime,
            "read",
            side_effect=[
                "/etc/systemd/system/" + unit,
                runtime.CONSOLE_DROPIN,
            ],
        ):

            self.assertEqual(
                runtime.effective_unit(
                    unit, (runtime.CONSOLE_DROPIN,)
                ),
                Path("/etc/systemd/system") / unit,
            )

    def test_unexpected_dropin_rejected(self):

        unit = runtime.CONSOLE_UNIT

        with patch.object(
            runtime,
            "read",
            side_effect=[
                "/etc/systemd/system/" + unit,
                runtime.CONSOLE_DROPIN
                + " /etc/systemd/system/foreign.conf",
            ],
        ):

            with self.assertRaisesRegex(
                RuntimeError, "UNREVIEWED_DROPINS"
            ):

                runtime.effective_unit(
                    unit, (runtime.CONSOLE_DROPIN,)
                )

    def test_required_dropin_missing(self):

        unit = runtime.CONSOLE_UNIT

        with patch.object(
            runtime,
            "read",
            side_effect=[
                "/etc/systemd/system/" + unit,
                "",
            ],
        ):

            with self.assertRaisesRegex(
                RuntimeError, "UNREVIEWED_DROPINS"
            ):

                runtime.effective_unit(
                    unit, (runtime.CONSOLE_DROPIN,)
                )

    def test_missing_dropin_manifest(self):

        manifest = {
            unit: "a" * 64
            for unit in runtime.UNITS_ALL
        }

        with self.assertRaisesRegex(
            RuntimeError, "DROPIN_MANIFEST_INVALID"
        ):

            runtime.verify_unit_manifest(
                manifest, {}
            )

    def test_complete_definition_manifest(self):

        manifest = {
            unit: "a" * 64
            for unit in runtime.UNITS_ALL
        }

        dropins = {
            runtime.CONSOLE_DROPIN: "b" * 64
        }

        def effective(unit, expected):

            wanted = (
                (runtime.CONSOLE_DROPIN,)
                if unit == runtime.CONSOLE_UNIT else ()
            )

            self.assertEqual(expected, wanted)

            return Path("/etc/systemd/system") / unit

        with (
            patch.object(
                runtime, "effective_unit",
                side_effect=effective,
            ),
            patch.object(
                runtime, "verify_definition",
            ) as verify,
        ):

            runtime.verify_unit_manifest(
                manifest, dropins
            )

            self.assertEqual(verify.call_count, 26)

            verify.assert_called_with(
                Path(runtime.CONSOLE_DROPIN),
                "b" * 64,
            )




class ProtectedMetadataTests(unittest.TestCase):

    def test_privileged_metadata(self):

        with patch.object(
            runtime, "read",
            return_value="81a4 0 0",
        ) as read:

            self.assertEqual(
                runtime.protected_metadata(
                    Path(runtime.CONSOLE_DROPIN)
                ),
                (0o100644, 0, 0),
            )

            read.assert_called_once_with(
                "sudo", "-n", "/usr/bin/stat",
                "-c", "%f %u %g", "--",
                runtime.CONSOLE_DROPIN,
            )

    def test_protected_directory_without_operator_access(self):

        import hashlib

        path = Path(runtime.CONSOLE_DROPIN)
        data = b"protected configuration"

        with (
            patch.object(
                Path, "lstat",
                side_effect=PermissionError,
            ),
            patch.object(
                runtime, "read",
                return_value=str(path),
            ),
            patch.object(
                runtime, "protected_metadata",
                side_effect=[
                    (0o100644, 0, 0),
                    *[(0o40700, 0, 0)
                      for _ in path.parents],
                ],
            ),
            patch.object(
                runtime.subprocess, "check_output",
                return_value=data,
            ),
        ):

            runtime.verify_definition(
                path, hashlib.sha256(data).hexdigest()
            )

    def test_foreign_owner_rejected(self):

        path = Path(runtime.CONSOLE_DROPIN)

        with (
            patch.object(
                runtime, "read",
                return_value=str(path),
            ),
            patch.object(
                runtime, "protected_metadata",
                return_value=(0o100644, 1000, 1000),
            ),
        ):

            with self.assertRaisesRegex(
                RuntimeError, "UNIT_OWNERSHIP_INVALID"
            ):

                runtime.verify_definition(
                    path, "a" * 64
                )

    def test_symbolic_path_rejected(self):

        with patch.object(
            runtime, "read",
            return_value="/tmp/foreign.conf",
        ):

            with self.assertRaisesRegex(
                RuntimeError, "UNIT_PATH_NOT_CANONICAL"
            ):

                runtime.verify_definition(
                    Path(runtime.CONSOLE_DROPIN),
                    "a" * 64,
                )

    def test_writable_parent_rejected(self):

        path = Path(runtime.CONSOLE_DROPIN)

        with (
            patch.object(
                runtime, "read",
                return_value=str(path),
            ),
            patch.object(
                runtime, "protected_metadata",
                side_effect=[
                    (0o100644, 0, 0),
                    (0o40777, 0, 0),
                ],
            ),
        ):

            with self.assertRaisesRegex(
                RuntimeError, "UNIT_PARENT_INSECURE"
            ):

                runtime.verify_definition(
                    path, "a" * 64
                )



if __name__ == "__main__":
    unittest.main()
