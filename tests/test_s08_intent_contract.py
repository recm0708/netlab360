"""Pruebas del contrato y adquisición de Intent Assurance sin red."""

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT / "scripts/s07"))
sys.path.insert(0, str(ROOT / "scripts/s08"))

import contrato_rca as rca
import contrato_intent as intent
import auditoria_intent as protected

from test_s08_rca_contract import fixture
from test_s07_intent_rfc import audit


IDS = {
    "R-HQ": "a" * 64,
    "R-S1": "b" * 64,
    "R-S2": "c" * 64,
}

STAMP = "2026-11-24T03:00:02Z"


def observations(drift=False):
    """Construir un corte sintético con costos explícitos."""

    snapshot = rca.build(fixture())

    costs = audit(drift)
    costs["mode"] = "SEPARATE_READ_ONLY_SOT_AUDIT"

    for row in costs["rows"]:
        row["reason"] = "EXPLICIT_COST_COMPARISON"

    return snapshot, costs


# Contrastamos la evaluación de intención con el estado deseado, la calidad y los límites de autoridad.
class IntentContractTests(unittest.TestCase):

    # Comprobamos el contrato y su serialización, con costos deseados satisfechos y sin aprobación operacional.
    def test_baseline_and_roundtrip(self):
        snapshot, costs = observations()

        value = intent.build(snapshot, costs)

        self.assertEqual(
            intent.validate(rca.canonical(value)),
            value
        )

        self.assertEqual(
            value["evaluation"]["cost_counts"],
            {"COMPLIANT": 8}
        )

        for key in (
            "configuration_compliance",
            "preferred_route_intent",
            "ospf_adjacency_intent",
            "http_observed_availability",
        ):
            self.assertEqual(value["evaluation"][key], "MET")

        self.assertEqual(
            value["evaluation"]["end_to_end_availability"],
            "NOT_MEASURED"
        )

        self.assertFalse(value["approval_granted"])
        self.assertFalse(value["network_mutations_authorized"])

    def test_drift_not_automatic_fault(self):
        value = intent.build(*observations(True))

        self.assertEqual(
            value["evaluation"]["configuration_compliance"],
            "NOT_MET"
        )

        self.assertEqual(
            value["evaluation"]["http_observed_availability"],
            "MET"
        )

        self.assertIsNone(value["root_cause"])

    # Una lectura incompleta no debe convertirse en una coincidencia de costo deseado.
    def test_unknown_cost(self):
        snapshot, costs = observations()

        costs["rows"][0].update(
            observed=None,
            observed_at_utc=None,
            status="UNKNOWN",
            reason="EXPLICIT_COST_ABSENT_OR_UNVERIFIED"
        )

        value = intent.build(snapshot, costs)

        self.assertEqual(
            value["evaluation"]["configuration_compliance"],
            "UNKNOWN"
        )

    def test_forged_evaluation(self):
        value = intent.build(*observations())

        value["evaluation"]["configuration_compliance"] = "UNKNOWN"

        with self.assertRaises(ValueError):
            intent.validate(rca.canonical(value))

    def test_forged_authorization(self):
        value = intent.build(*observations())

        value["approval_granted"] = True

        with self.assertRaises(ValueError):
            intent.validate(rca.canonical(value))

    def test_raw_configuration_rejected(self):
        snapshot, costs = observations()

        costs["rows"][0]["running_config"] = "PRIVATE"

        with self.assertRaises(ValueError):
            intent.build(snapshot, costs)

    def test_duplicate_interface(self):
        snapshot, costs = observations()

        costs["rows"][1] = deepcopy(costs["rows"][0])

        with self.assertRaises(ValueError):
            intent.build(snapshot, costs)

    def test_forged_status(self):
        snapshot, costs = observations()

        costs["rows"][0]["status"] = "NON_COMPLIANT"

        with self.assertRaises(ValueError):
            intent.build(snapshot, costs)

    def test_invalid_cost_timestamp(self):
        snapshot, costs = observations()

        costs["rows"][0]["observed_at_utc"] = (
            "2026-11-24T03:01:00Z"
        )

        with self.assertRaises(ValueError):
            intent.build(snapshot, costs)

    def test_unaligned_audit(self):
        snapshot, costs = observations()

        stamp = "2026-11-24T03:00:20Z"

        costs["started_at_utc"] = stamp
        costs["ended_at_utc"] = stamp

        for row in costs["rows"]:
            row["observed_at_utc"] = stamp

        with self.assertRaisesRegex(ValueError, "ALIGNED"):
            intent.build(snapshot, costs)

    # Verificamos la vigencia de la evaluación sin alterar el registro original.
    def test_freshness(self):
        value = intent.build(*observations())
        original = deepcopy(value)

        self.assertEqual(
            intent.freshness(value, STAMP)["status"],
            "RECENT_WINDOW"
        )

        self.assertEqual(
            intent.freshness(
                value, "2026-11-24T03:02:00Z"
            )["status"],
            "HISTORICAL"
        )

        self.assertEqual(
            intent.freshness(
                value, "2026-11-24T03:00:01Z"
            )["status"],
            "FUTURE"
        )

        self.assertEqual(value, original)

    def test_altered_rca_rejected(self):
        snapshot, costs = observations()

        snapshot["confirmed_incidents"] = 1

        with self.assertRaises(ValueError):
            intent.build(snapshot, costs)


# Comprobamos el acceso al SoT protegido y la lista cerrada de consultas al entorno.
class ProtectedIntentTests(unittest.TestCase):

    # Verificamos que el lector utiliza la ubicación protegida prevista.
    def test_protected_sot_location(self):
        wanted = {
            site: {
                name: 10 if name.endswith("p") else 100
                for name in links
            }
            for site, links in protected.frr.LINKS.items()
        }

        sot = {
            "source_status": "candidate",
            "devices": {
                "R-" + site: {
                    "container": protected.frr.NAMES[site],
                    "wan": [
                        {
                            "interface": name,
                            "ospf_cost": cost,
                        }
                        for name, cost in costs.items()
                    ],
                }
                for site, costs in wanted.items()
            },
        }

        with patch.object(
            protected.supervisor,
            "read_protected",
            return_value=rca.canonical(sot)
        ) as reader:

            self.assertEqual(
                protected.protected_profile(),
                wanted
            )

        reader.assert_called_once_with(
            protected.supervisor.PREFIX / "private",
            "sot-intent.json",
            262144,
            0,
            0o600
        )

    # Exigimos el comando de consulta fijo y su tiempo de espera acotado.
    def test_fixed_config_query(self):
        command = (
            "sudo", "-n", "docker", "exec",
            IDS["R-HQ"], "vtysh", "-c", "show running-config"
        )

        with patch.object(
            protected.subprocess,
            "run",
            return_value=SimpleNamespace(
                returncode=0,
                stdout="interface s1p\n ip ospf cost 10\n"
            )
        ) as run:

            result = protected.guarded_run(IDS, *command)

        self.assertIn("ip ospf cost 10", result)
        self.assertEqual(run.call_args.args[0], command[2:])
        self.assertEqual(run.call_args.kwargs["timeout"], 5)

    # Contrastamos las consultas delimitadas de identidad y gestión.
    def test_management_and_identity_queries(self):
        commands = (
            ("ip", "-4", "route", "show", "default"),
            (
                "sudo", "-n", "docker", "inspect",
                "nl360-s02-r-hq"
            ),
        )

        with patch.object(
            protected.supervisor,
            "fixed_run",
            return_value="OK"
        ) as run:

            for command in commands:
                self.assertEqual(
                    protected.guarded_run(IDS, *command),
                    "OK"
                )

        self.assertEqual(run.call_count, 2)

    # Rechazamos comandos fuera del catálogo antes de invocar el ejecutor.
    def test_disallowed_commands_not_executed(self):
        commands = (
            (
                "sudo", "-n", "docker", "exec", IDS["R-HQ"],
                "vtysh", "-c", "configure terminal"
            ),
            (
                "sudo", "-n", "docker", "exec", "d" * 64,
                "vtysh", "-c", "show running-config"
            ),
            ("sudo", "-n", "docker", "inspect", "other"),
            ("sudo", "-n", "docker", "stop", IDS["R-HQ"]),
            (
                "sudo", "-n", "docker", "exec", IDS["R-HQ"],
                "sh"
            ),
        )

        with patch.object(
            protected.subprocess, "run"
        ) as run, patch.object(
            protected.supervisor, "fixed_run"
        ) as fixed:

            for command in commands:
                with self.subTest(command=command):
                    with self.assertRaises(ValueError):
                        protected.guarded_run(IDS, *command)

        run.assert_not_called()
        fixed.assert_not_called()

    def test_nonroot_cannot_collect(self):
        with patch.object(
            protected.os, "geteuid", return_value=1000
        ), patch.object(
            protected.supervisor, "ownership"
        ) as ownership:

            with self.assertRaises(RuntimeError):
                protected.collect()

        ownership.assert_not_called()

    # Simulamos el fallo de una consulta FRR protegida y exigimos que se propague como error en lugar de aceptar datos incompletos.
    def test_failed_query(self):
        command = (
            "sudo", "-n", "docker", "exec", IDS["R-HQ"],
            "vtysh", "-c", "show running-config"
        )

        with patch.object(
            protected.subprocess,
            "run",
            return_value=SimpleNamespace(
                returncode=1, stdout=""
            )
        ):
            with self.assertRaises(RuntimeError):
                protected.guarded_run(IDS, *command)


if __name__ == "__main__":
    unittest.main()
