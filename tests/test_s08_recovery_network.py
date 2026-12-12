"""Validamos la recuperación sin acceder a Docker ni a la red."""

import importlib.util
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT / "operacion"))

import recuperacion_red as recovery
from recuperacion_preflight import classify


SPEC = importlib.util.spec_from_file_location(
    "sdn_recovery",
    ROOT / "scripts/laboratorio/s05_sdn_ovs_faucet_aislado.py",
)

sdn = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(sdn)


class RecoveryPlanTests(unittest.TestCase):

    def test_guards_precede_mutations(self):

        actions = recovery.plan()

        self.assertEqual(
            [a.kind for a in actions[:4]],
            [
                "cold_boot_guard",
                "preserve_state",
                "start_existing_routers",
                "verify_router_identity",
            ],
        )

    def test_existing_containers_preserved(self):

        actions = recovery.plan()

        commands = [
            " ".join(a.args) for a in actions
        ]

        prohibited = (
            "s02-routers-start.sh",
            "docker rm",
            "docker run",
            " enroll",
            "s05_sdn_ovs_faucet_aislado.py up",
        )

        for command in commands:

            for value in prohibited:

                self.assertNotIn(value, command)

    def test_markers_archived_once(self):

        actions = recovery.plan()

        archives = [
            a.args[0] for a in actions
            if a.kind == "archive_marker"
        ]

        self.assertEqual(
            archives,
            ["WAN", "LAN", "HA",
             "LACP_HQ", "LACP_S1", "LACP_S2"],
        )

        self.assertEqual(
            sum(a.kind == "custody_marker" for a in actions),
            1,
        )

    def test_ha_dependencies_ordered(self):

        actions = recovery.plan()

        baseline = actions.index(
            recovery.Action("wait", ("baseline",))
        )

        ha = actions.index(
            recovery.Action("archive_marker", (
                "HA", recovery.MARKERS["HA"]
            ))
        )

        ready = actions.index(
            recovery.Action("wait", ("ha",))
        )

        lacp = actions.index(
            recovery.Action("archive_marker", (
                "LACP_HQ",
                recovery.MARKERS["LACP_HQ"],
            ))
        )

        self.assertLess(baseline, ha)
        self.assertLess(ha, ready)
        self.assertLess(ready, lacp)

    def test_sdn_before_final_identity_validation(self):

        kinds = [a.kind for a in recovery.plan()]

        self.assertLess(
            kinds.index("custody_marker"),
            kinds.index("recover_existing_sdn"),
        )

        self.assertLess(
            kinds.index("recover_existing_sdn"),
            kinds.index("verify_router_pin"),
        )

    def test_missing_handlers_abort_before_execution(self):

        handler = Mock()

        with self.assertRaises(ValueError):

            recovery.dispatch({
                "cold_boot_guard": handler
            })

        handler.assert_not_called()

    def test_guard_failure_stops_sequence(self):

        handlers = {
            a.kind: Mock() for a in recovery.plan()
        }

        handlers["cold_boot_guard"].side_effect = (
            RuntimeError("BOOT_INVALID")
        )

        with self.assertRaises(RuntimeError):

            recovery.dispatch(handlers)

        handlers["preserve_state"].assert_not_called()

        handlers[
            "start_existing_routers"
        ].assert_not_called()

    def test_partial_failure_stops_without_retry(self):

        handlers = {
            a.kind: Mock() for a in recovery.plan()
        }

        handlers["archive_marker"].side_effect = (
            RuntimeError("ARCHIVE_FAILURE")
        )

        with self.assertRaises(RuntimeError):

            recovery.dispatch(handlers)

        self.assertEqual(
            handlers["archive_marker"].call_count, 1
        )

        handlers[
            "recover_existing_sdn"
        ].assert_not_called()

    def test_simulated_complete_sequence(self):

        seen = []

        def capture(kind):

            def handler(*args):
                seen.append(recovery.Action(kind, args))

            return handler

        handlers = {
            a.kind: capture(a.kind)
            for a in recovery.plan()
        }

        recovery.dispatch(handlers)

        self.assertEqual(tuple(seen), recovery.plan())


class ClassifierTests(unittest.TestCase):

    def setUp(self):

        self.expected = {
            "boot_id": "original",
            "containers": {
                "router": {"id": "one", "image": "img"}
            },
            "namespaces": ["n1"],
            "ovs_bridge": "br",
            "ovs_owner": "owner",
            "ovs_ports": ["port"],
        }

        self.observed = {
            "management_ok": True,
            "boot_id": "new",
            "containers": {
                "router": {
                    "id": "one",
                    "image": "img",
                    "running": False,
                },
            },
            "namespaces": [],
            "ovs": {},
        }

    def test_cold_candidate(self):

        self.assertEqual(
            classify(self.expected, self.observed),
            "ARRANQUE_FRIO_CANDIDATO",
        )

    def test_same_boot_rejected(self):

        self.observed["boot_id"] = "original"

        self.assertEqual(
            classify(self.expected, self.observed),
            "DETENCION_MISMO_ARRANQUE",
        )

    def test_container_id_changed(self):

        self.observed["containers"]["router"]["id"] = (
            "changed"
        )

        self.assertEqual(
            classify(self.expected, self.observed),
            "IDENTIDAD_INCOMPATIBLE",
        )

    def test_foreign_namespace(self):

        self.observed["namespaces"] = ["unknown"]

        self.assertEqual(
            classify(self.expected, self.observed),
            "NAMESPACES_AJENOS",
        )


class SDNRecoveryTests(unittest.TestCase):

    def test_invalid_container_id_is_rejected(self):

        with patch.object(sdn, "root") as root:

            with self.assertRaisesRegex(
                RuntimeError, "CONTAINER_ID_INVALID"
            ):
                sdn.recovery_precheck("invalid")

            root.assert_not_called()

    def test_reuses_controller_and_bridge(self):

        state = {"status": "active"}

        identity = "a" * 64

        with (
            patch.object(
                sdn,
                "recovery_precheck",
                return_value=(state, {}, True),
            ),
            patch.object(sdn, "root") as root,
            patch.object(sdn, "ovs") as ovs,
            patch.object(sdn, "state_write") as write,
            patch.object(
                sdn, "build_and_validate_ports"
            ) as build,
        ):

            sdn.recover_existing(identity)

            root.assert_called_once_with(
                "docker", "start", identity, timeout=40
            )

            ovs.assert_not_called()

            build.assert_called_once_with(reuse=True)

            self.assertEqual(state["status"], "active")

            self.assertEqual(write.call_count, 2)

    def test_creates_only_missing_bridge(self):

        identity = "b" * 64

        state = {"status": "active"}

        with (
            patch.object(
                sdn,
                "recovery_precheck",
                return_value=(state, {}, False),
            ),
            patch.object(sdn, "root") as root,
            patch.object(sdn, "ovs") as ovs,
            patch.object(sdn, "state_write"),
            patch.object(
                sdn, "build_and_validate_ports"
            ) as build,
        ):

            sdn.recover_existing(identity)

            root.assert_called_once_with(
                "docker", "start", identity, timeout=40
            )

            ovs.assert_any_call("add-br", sdn.BRIDGE)

            build.assert_called_once_with(reuse=False)

    def test_failure_preserves_inspection_state(self):

        state = {"status": "active"}

        snapshots = []

        with (
            patch.object(
                sdn,
                "recovery_precheck",
                return_value=(state, {}, True),
            ),
            patch.object(sdn, "root") as root,
            patch.object(sdn, "ovs") as ovs,
            patch.object(
                sdn,
                "state_write",
                side_effect=lambda row: snapshots.append(
                    deepcopy(row)
                ),
            ),
            patch.object(
                sdn,
                "build_and_validate_ports",
                side_effect=RuntimeError("PIPELINE_FAILURE"),
            ),
        ):

            with self.assertRaises(RuntimeError):

                sdn.recover_existing("c" * 64)

            self.assertEqual(
                [row["status"] for row in snapshots],
                ["provisioning", "needs_inspection"],
            )

            self.assertEqual(root.call_count, 1)

            ovs.assert_not_called()

    def test_precheck_failure_has_no_mutations(self):

        with (
            patch.object(
                sdn,
                "recovery_precheck",
                side_effect=RuntimeError("IDENTITY_FAILURE"),
            ),
            patch.object(sdn, "root") as root,
            patch.object(sdn, "ovs") as ovs,
            patch.object(sdn, "state_write") as write,
        ):

            with self.assertRaises(RuntimeError):

                sdn.recover_existing("d" * 64)

            root.assert_not_called()
            ovs.assert_not_called()
            write.assert_not_called()

    def test_replaced_controller_id_rejected(self):

        state = {
            "status": "active",
            "image": sdn.IMAGE,
            "hosts": {
                k: list(v) for k, v in sdn.HOSTS.items()
            },
        }

        import json

        row = {
            "Id": "e" * 64,
            "Name": "/" + sdn.CONTROLLER,
            "Image": "sha256:expected",
            "Config": {
                "Labels": {"netlab360.owner": sdn.OWNER}
            },
        }

        responses = [
            SimpleNamespace(stdout=json.dumps([row])),
            SimpleNamespace(stdout="sha256:expected"),
        ]

        with (
            patch.object(sdn, "state_read", return_value=state),
            patch.object(sdn, "check_image"),
            patch.object(sdn, "root", side_effect=responses),
            patch.object(sdn, "state_write") as write,
        ):

            with self.assertRaisesRegex(
                RuntimeError, "CONTAINER_MISMATCH"
            ):

                sdn.recovery_precheck("f" * 64)

            write.assert_not_called()


if __name__ == "__main__":
    unittest.main()
