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


# Contrastamos la transformación de unidades y sus restricciones sin instalar definiciones reales.
class PersistentUnitTests(unittest.TestCase):

    # Solo se elimina Transient=yes; la identidad, capacidades y aislamiento deben permanecer idénticos.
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

    # La preparación exclusiva no puede sobrescribir una copia anterior de la unidad.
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

    # Una plantilla se consulta mediante cat y no requiere una instancia concreta del servicio.
    def test_template_uses_cat_not_show(self):

        path = (
            "/etc/systemd/system/" + units.TEMPLATE
        )

        # Sustituimos la lectura de una definición systemd para contrastar su
        # tratamiento sin consultar archivos instalados.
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

    # Una definición adicional no autorizada debe impedir la aceptación de la plantilla.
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


# Simulamos los contratos de arranque, sondas, alertas y comprobaciones negativas de los servicios.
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

    # Simulamos el fallo de la guarda de red y verificamos que la secuencia no llegue al inicio de unidades.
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

    # El receptor devuelve texto OK; contrastamos además el destino exacto publicado por Prometheus.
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
    def rows(value, expected=runtime.PROBES):

        return [
            {
                "metric": {"probe_id": probe},
                "value": [time.time(), str(value)],
            }
            for probe in sorted(expected)
        ]

    def test_fresh_probes_accepted(self):

        with patch.object(
            runtime, "prom_query",
            side_effect=[
                self.rows(1),
                self.rows(time.time()),
                self.rows(1, runtime.BACKENDS),
                self.rows(time.time(), runtime.BACKENDS),
            ],
        ):
            self.assertTrue(runtime.probes_ready())

    def test_missing_or_stale_backend_rejected(self):
        """La salud del frontal no sustituye las dos observaciones independientes."""
        for rows in ([], self.rows(1, {"s2-backend-hq"})):
            with patch.object(runtime, "prom_query", side_effect=[self.rows(1), self.rows(time.time()), rows]):
                self.assertFalse(runtime.probes_ready())
        with patch.object(runtime, "prom_query", side_effect=[self.rows(1), self.rows(time.time()), self.rows(1, runtime.BACKENDS), self.rows(time.time()-600, runtime.BACKENDS)]):
            self.assertFalse(runtime.probes_ready())

    def test_target_inventory_requires_backends(self):
        """Verificamos un exportador, cinco sondas SLO y dos destinos de backend."""
        rows=[{"labels":{"job":"netlab360-s04-multisede"},"health":"up"}]
        for job, identifiers in ((runtime.JOB,runtime.PROBES),(runtime.BACKEND_JOB,runtime.BACKENDS)):
            rows.extend({"labels":{"job":job,"probe_id":name},"health":"up"} for name in identifiers)
        for targets, wanted in ((rows,True),(rows[:-1],False)):
            with patch.object(runtime,"get_json",return_value={"status":"success","data":{"activeTargets":targets}}):
                self.assertEqual(runtime.prometheus_ready(),wanted)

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



# Exigimos el complemento previsto de la consola y rechazamos faltantes o adicionales.
class DropInContractTests(unittest.TestCase):

    # Aceptamos la ruta efectiva de consola solo con su complemento RFC autorizado.
    def test_console_known_dropin(self):

        unit = runtime.CONSOLE_UNIT

        # Representamos una definición efectiva con el complemento autorizado
        # de la consola.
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

    # Incluso con el complemento esperado presente, rechazamos una segunda definición no revisada.
    def test_unexpected_dropin_rejected(self):

        unit = runtime.CONSOLE_UNIT

        # Contrastamos el rechazo de complementos ajenos agregados a la
        # definición efectiva.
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

    # La ausencia del complemento previsto invalida la definición efectiva.
    def test_required_dropin_missing(self):

        unit = runtime.CONSOLE_UNIT

        # Simulamos una unidad sin el complemento esperado para comprobar las
        # restricciones de recuperación.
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

    # Contrastamos las 25 unidades y el complemento con sus hashes, sin acceder al systemd del anfitrión.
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

        # Sustituimos la adquisición de unidades efectivas para verificar el
        # alcance de las definiciones comprobadas.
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




# Simulamos metadatos privilegiados para verificar el contrato sin cambiar permisos ni ejecutar sudo real.
class ProtectedMetadataTests(unittest.TestCase):

    # La consulta stat devuelve modo completo hexadecimal y UID/GID numéricos; se conserva la ruta protegida.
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

    # Una denegación lstat al operador no impide la lectura autorizada de metadatos y contenido.
    def test_protected_directory_without_operator_access(self):

        import hashlib

        path = Path(runtime.CONSOLE_DROPIN)
        data = b"protected configuration"

        # Reproducimos una denegación de lectura de metadatos para comprobar
        # el tratamiento seguro de la ruta.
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

    # Una definición con propietario no administrativo debe rechazarse antes de leer su contenido.
    def test_foreign_owner_rejected(self):

        path = Path(runtime.CONSOLE_DROPIN)

        # Representamos metadatos de un propietario no autorizado para
        # verificar la guarda de custodia.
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

    # Rechazamos una definición cuya ruta efectiva no coincide con la ruta canónica protegida.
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

    # Un directorio padre escribible por terceros invalida la definición aunque el archivo sea root.
    def test_writable_parent_rejected(self):

        path = Path(runtime.CONSOLE_DROPIN)

        # Simulamos las respuestas sucesivas de metadatos protegidos para
        # comprobar la validación de las definiciones.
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
