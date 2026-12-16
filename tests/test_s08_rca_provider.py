"""Controles del proveedor RCA sin privilegios ni adquisición real."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import os
import stat
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT / "scripts/s07"))
sys.path.insert(0, str(ROOT / "scripts/s08"))

import proveedor_rca as provider
import publicar_rca as supervisor
import contrato_rca as contract

from test_s07_adaptadores_noc import graph, ia
from test_s07_adaptador_prometheus import fixture
from test_s07_adaptador_frr import record
from test_s07_adquisicion_integrada import START, END, NOW
from test_s08_rca_contract import fixture as rca_fixture


IDS = {
    "R-HQ": "a" * 64,
    "R-S1": "b" * 64,
    "R-S2": "c" * 64,
}


# Construimos observaciones de inferencia con la procedencia exigida por el contrato RCA.
def observations():
    payload = ia()
    payload["source"] = contract.INFERENCE_SOURCE

    return {
        "started": START,
        "ended": END,
        "elapsed": 2,
        "frr_records": {
            site: record(site)
            for site in ("HQ", "S1", "S2")
        },
        "graph": (graph(), NOW, "HTTP_OK"),
        "inference": (payload, NOW, "OK"),
        "prometheus": (fixture(), NOW, "HTTP_OK"),
    }


# Validamos observaciones simuladas sin adquirir datos de la infraestructura real.
class ProviderTests(unittest.TestCase):

    def test_baseline(self):
        snapshot = provider.assemble(**observations())

        self.assertEqual(len(snapshot["batch"]["events"]), 58)
        self.assertEqual(len(snapshot["context"]["groups"]), 18)

        self.assertEqual(
            snapshot["diagnosis"]["status"], "NO_CANDIDATE"
        )

        self.assertFalse(snapshot["network_mutations_authorized"])

    def test_missing_inference(self):
        args = observations()
        args["inference"] = (None, NOW, "NOT_STARTED")

        snapshot = provider.assemble(**args)

        self.assertEqual(
            snapshot["diagnosis"]["status"],
            "NO_CANDIDATE_WITH_GAPS"
        )

        self.assertEqual(
            len(snapshot["diagnosis"]["coverage_gaps"]), 2
        )

    def test_missing_router_record_rejected(self):
        args = observations()
        del args["frr_records"]["HQ"]

        with self.assertRaises(ValueError):
            provider.assemble(**args)

    # Comprobamos la adquisición de las fuentes previstas y que el trabajador no usa el lector privilegiado.
    def test_collect_complete_worker_path(self):
        args = observations()

        request = {
            "started_at_utc": START,
            "started_monotonic": 100.0,
            "frr_records": args["frr_records"],
            "inference": args["inference"],
        }

        # Fijamos el reloj monotónico para contrastar los límites temporales
        # de adquisición del proveedor.
        with patch.object(
            provider.time, "monotonic", return_value=102.0
        ):
            # Fijamos el instante de adquisición y sustituimos la fuente NOC
            # por evidencia controlada.
            with patch.object(
                provider.acquisition, "now", return_value=END
            ):
                with patch.object(
                    provider.noc, "read_source",
                    return_value=args["graph"]
                ) as noc_reader:
                    with patch.object(
                        provider.prom, "read_prometheus",
                        return_value=args["prometheus"]
                    ) as prom_reader:
                        with patch.object(
                            provider.frr, "collect"
                        ) as privileged_reader:
                            result = provider.collect(request)

        noc_reader.assert_called_once_with("NOC_S05")
        prom_reader.assert_called_once_with()
        privileged_reader.assert_not_called()

        self.assertEqual(len(result["batch"]["events"]), 58)

        self.assertEqual(
            result["diagnosis"]["status"],
            "NO_CANDIDATE"
        )

        self.assertEqual(
            result,
            provider.assemble(**args)
        )

    # La ausencia de inferencia no debe fabricar incidentes candidatos.
    def test_collect_missing_inference_worker_path(self):
        args = observations()

        request = {
            "started_at_utc": START,
            "started_monotonic": 100.0,
            "frr_records": args["frr_records"],
            "inference": (None, NOW, "NOT_STARTED"),
        }

        # Aislamos el tiempo y las fuentes de adquisición para contrastar el
        # comportamiento del proveedor con entradas de prueba.
        with patch.object(
            provider.time, "monotonic", return_value=102.0
        ):
            with patch.object(
                provider.acquisition, "now", return_value=END
            ):
                with patch.object(
                    provider.noc, "read_source",
                    return_value=args["graph"]
                ):
                    with patch.object(
                        provider.prom, "read_prometheus",
                        return_value=args["prometheus"]
                    ):
                        result = provider.collect(request)

        self.assertEqual(
            result["diagnosis"]["status"],
            "NO_CANDIDATE_WITH_GAPS"
        )

        self.assertEqual(
            len(result["diagnosis"]["coverage_gaps"]),
            2
        )

        self.assertEqual(result["candidate_incidents"], [])

    # Comprobamos el canal de comunicación del trabajador y la forma de las entradas.
    def test_worker_json_channel(self):
        from io import BytesIO
        from types import SimpleNamespace

        args = observations()

        request = {
            "started_at_utc": START,
            "started_monotonic": 100.0,
            "frr_records": args["frr_records"],
            "inference": args["inference"],
        }

        incoming = BytesIO(contract.canonical(request))
        outgoing = BytesIO()

        # Simulamos la invocación del trabajador sin modificar los argumentos
        # del proceso operacional.
        with patch.object(
            provider.sys, "argv", ["proveedor_rca.py"]
        ):
            # Entregamos la solicitud serializada mediante una entrada
            # estándar simulada.
            with patch.object(
                provider.sys, "stdin",
                SimpleNamespace(buffer=incoming)
            ):
                # Capturamos exclusivamente la salida estándar del trabajador
                # para comprobar su contrato.
                with patch.object(
                    provider.sys, "stdout",
                    SimpleNamespace(buffer=outgoing)
                ):
                    # Controlamos el reloj de ejecución para contrastar la
                    # duración y vigencia de la respuesta.
                    with patch.object(
                        provider.time, "monotonic",
                        return_value=102.0
                    ):
                        with patch.object(
                            provider.acquisition, "now",
                            return_value=END
                        ):
                            with patch.object(
                                provider.noc, "read_source",
                                return_value=args["graph"]
                            ):
                                with patch.object(
                                    provider.prom, "read_prometheus",
                                    return_value=args["prometheus"]
                                ):
                                    provider.main()

        result = contract.validate(outgoing.getvalue())

        self.assertEqual(
            result,
            provider.assemble(**args)
        )

    def test_worker_rejects_extra_parameters(self):
        with self.assertRaises(ValueError):
            provider.collect({"command": "ip link set"})

    # Contrastamos la identidad de los recursos y el alcance del manifiesto protegido.
    def test_ownership_manifest(self):
        data = {
            "owner": supervisor.frr.OWNER,
            "ids": IDS,
        }

        self.assertEqual(supervisor.manifest_ids(data), IDS)

        for key, value in (
            ("owner", "OTHER"),
            ("ids", {"R-HQ": "a" * 64}),
        ):
            bad = {**data, key: value}

            with self.assertRaises(ValueError):
                supervisor.manifest_ids(bad)

    # Verificamos que la identidad de recursos se obtiene del manifiesto protegido previsto.
    def test_private_manifest_location(self):
        data = {
            "owner": supervisor.frr.OWNER,
            "ids": IDS,
        }

        with patch.object(
            supervisor, "read_protected",
            return_value=contract.canonical(data)
        ) as reader:
            self.assertEqual(supervisor.ownership(), IDS)

        reader.assert_called_once_with(
            supervisor.PREFIX / "private",
            "ownership.json", 16384, 0, 0o600
        )

    def test_duplicate_router_ids_rejected(self):
        data = {
            "owner": supervisor.frr.OWNER,
            "ids": {
                "R-HQ": "a" * 64,
                "R-S1": "a" * 64,
                "R-S2": "c" * 64,
            },
        }

        with self.assertRaises(ValueError):
            supervisor.manifest_ids(data)

    # Verificamos que la lista cerrada de lecturas rechaza operaciones ajenas.
    def test_commands_allowed(self):
        commands = (
            ("ip", "-4", "-o", "addr", "show", "dev", "ens33"),
            ("ip", "-4", "route", "show", "default"),
            ("sudo", "-n", "docker", "inspect", "nl360-s02-r-hq"),
            ("sudo", "-n", "docker", "exec", IDS["R-HQ"],
             "vtysh", "-c", "show ip ospf neighbor"),
            ("sudo", "-n", "nsenter", "-t", "123", "-n",
             "ip", "-j", "-4", "route", "get", "10.79.0.2"),
        )

        for command in commands:
            with self.subTest(command=command):
                result = supervisor.command_allowed(command, IDS)
                self.assertNotIn("sudo", result)

    # Rechazamos consultas fuera del catálogo de comandos permitido.
    def test_commands_denied(self):
        commands = (
            ("sudo", "-n", "docker", "stop", IDS["R-HQ"]),
            ("sudo", "-n", "docker", "inspect", "other"),
            ("sudo", "-n", "docker", "exec", IDS["R-HQ"], "sh"),
            ("sudo", "-n", "docker", "exec", "d" * 64,
             "vtysh", "-c", "show ip ospf neighbor"),
            ("sudo", "-n", "docker", "exec", IDS["R-HQ"],
             "vtysh", "-c", "configure terminal"),
            ("sudo", "-n", "nsenter", "-t", "1", "-n",
             "ip", "-j", "-4", "route", "get", "10.79.0.2"),
            ("sudo", "-n", "nsenter", "-t", "123", "-n",
             "ip", "-j", "-4", "route", "get", "8.8.8.8"),
            ("ip", "link", "set", "ens33", "down"),
        )

        for command in commands:
            with self.subTest(command=command):
                with self.assertRaises(ValueError):
                    supervisor.command_allowed(command, IDS)

    def test_denied_command_not_executed(self):
        with patch.object(supervisor.subprocess, "run") as run:
            with self.assertRaises(ValueError):
                supervisor.fixed_run(
                    IDS, "ip", "link", "set", "ens33", "down"
                )

            run.assert_not_called()

    # Diferenciamos ausencia, datos inválidos y observaciones conservadas.
    def test_inference_absent(self):
        with patch.object(
            supervisor, "read_protected",
            side_effect=FileNotFoundError
        ):
            payload, received, status = supervisor.read_inference(100)

        self.assertIsNone(payload)
        self.assertEqual(status, "NOT_STARTED")

    def test_inference_invalid(self):
        for raw in (b'{"source":"OTHER"}', b'{"x":1,"x":2}'):
            with patch.object(
                supervisor, "read_protected", return_value=raw
            ):
                payload, _, status = supervisor.read_inference(100)

            self.assertIsNone(payload)
            self.assertEqual(status, "INVALID")

    def test_inference_preserves_original_data(self):
        payload = observations()["inference"][0]

        with patch.object(
            supervisor, "read_protected",
            return_value=contract.canonical(payload)
        ):
            observed, _, status = supervisor.read_inference(100)

        self.assertEqual(status, "OK")
        self.assertEqual(observed, payload)

    # Contrastamos el resultado del trabajador con las fuentes utilizadas para su elaboración.
    def test_worker_source_contrast(self):
        args = observations()
        snapshot = provider.assemble(**args)

        request = {
            "started_at_utc": START,
            "frr_records": args["frr_records"],
            "inference": args["inference"],
        }

        fixed = datetime.fromisoformat(END)

        # Fijamos el instante de verificación para comprobar la
        # correspondencia entre solicitud y respuesta del trabajador.
        with patch.object(supervisor, "datetime") as clock:
            clock.now.return_value = fixed

            self.assertEqual(
                supervisor.verify_worker(
                    contract.canonical(snapshot), request
                ),
                snapshot
            )

            bad = deepcopy(request)
            bad["inference"] = (None, NOW, "NOT_STARTED")

            with self.assertRaises(ValueError):
                supervisor.verify_worker(
                    contract.canonical(snapshot), bad
                )

    # Una publicación fuera de la ventana temporal debe rechazarse.
    def test_worker_expired_publication_rejected(self):
        args = observations()
        snapshot = provider.assemble(**args)

        request = {
            "started_at_utc": START,
            "frr_records": args["frr_records"],
            "inference": args["inference"],
        }

        fixed = datetime.fromisoformat(END) + timedelta(seconds=6)

        with patch.object(supervisor, "datetime") as clock:
            clock.now.return_value = fixed

            with self.assertRaisesRegex(ValueError, "PUBLICATION_WINDOW"):
                supervisor.verify_worker(
                    contract.canonical(snapshot), request
                )

    # Comprobamos la publicación atómica y la conservación del estado válido ante errores.
    def test_atomic_publication(self):
        raw = contract.canonical(contract.build(rca_fixture()))

        # Preparamos un directorio temporal y metadatos controlados para
        # contrastar la custodia de los artefactos RCA.
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            path.chmod(0o750)

            original_lstat = Path.lstat

            def metadata(self):
                result = original_lstat(self)

                if self == path:
                    from types import SimpleNamespace

                    return SimpleNamespace(
                        st_mode=result.st_mode,
                        st_uid=0,
                        st_gid=os.getgid(),
                    )

                return result

            with patch.object(supervisor, "DIRECTORY", path):
                with patch.object(Path, "lstat", metadata):
                    with patch.object(supervisor.os, "fchown"):
                        supervisor.publish(raw, os.getgid())

            published = path / supervisor.FILENAME

            self.assertEqual(published.read_bytes(), raw)
            self.assertEqual(
                stat.S_IMODE(published.stat().st_mode), 0o640
            )

            self.assertEqual(list(path.iterdir()), [published])

    def test_invalid_publication_does_not_replace(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            previous = path / supervisor.FILENAME
            previous.write_bytes(b"previous")

            with patch.object(supervisor, "DIRECTORY", path):
                with self.assertRaises(ValueError):
                    supervisor.publish(b"{}", os.getgid())

            self.assertEqual(previous.read_bytes(), b"previous")


if __name__ == "__main__":
    unittest.main()
