"""Validación del contrato RCA con observaciones sintéticas."""

from copy import deepcopy
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT / "scripts/s07"))
sys.path.insert(0, str(ROOT / "scripts/s08"))

import contrato_rca as m

from adaptadores_noc import METHODS, ia_events
from test_s07_adaptadores_noc import ia
from test_s07_adquisicion_integrada import baseline, START, END, NOW
from test_s07_correlacion_evidencias import replace
from adquisicion_integrada import evaluate_window


# Construimos una ventana reproducible sustituyendo los eventos de inferencia según el caso.
def fixture(payload=None, transport="OK"):
    batch = baseline()

    if payload is None and transport == "OK":
        payload = ia()
        payload["source"] = m.INFERENCE_SOURCE

    batch["events"] = [
        e for e in batch["events"]
        if e["source"] != "IA_S06"
    ] + ia_events(payload, NOW)

    batch["sources"] = {
        "NOC_S05": "HTTP_OK",
        "PROMETHEUS_S04": "HTTP_OK",
        "FRR_S02": "LOCAL_READ",
        "IA_S06": transport,
    }

    return {
        "batch": batch,
        "window": evaluate_window(batch, START, END, 2),
        "raw": {
            "IA_S06": {
                "payload": payload,
                "received_at_utc": NOW,
                "transport": transport,
            }
        },
    }


def update_window(a, end=END, elapsed=2):
    a["window"] = evaluate_window(
        a["batch"], START, end, elapsed
    )

    return a


# Comprobamos procedencia, vigencia, abstención y rechazo de diagnósticos o autorizaciones alterados.
class RcaContractTests(unittest.TestCase):

    def test_baseline(self):
        s = m.build(fixture())

        self.assertEqual(s["schema"], m.SCHEMA)
        self.assertEqual(s["diagnosis"]["status"], "NO_CANDIDATE")
        self.assertEqual(len(s["correlation"]["evidence"]), 58)
        self.assertEqual(len(s["context"]["groups"]), 18)
        self.assertEqual(s["candidate_incidents"], [])

    def test_roundtrip(self):
        s = m.build(fixture())
        self.assertEqual(m.validate(m.canonical(s)), s)

    def test_no_raw_payload_publication(self):
        s = m.build(fixture())

        self.assertNotIn("raw", s)
        self.assertEqual(
            s["provenance"]["IA_S06"],
            "/run/netlab360-s08-inference/diagnostics.json"
        )

    def test_missing_inference(self):
        s = m.build(fixture(transport="UNAVAILABLE"))

        self.assertEqual(
            s["diagnosis"]["status"],
            "NO_CANDIDATE_WITH_GAPS"
        )

        self.assertEqual(len(s["diagnosis"]["coverage_gaps"]), 2)
        self.assertEqual(s["candidate_incidents"], [])

    def test_wrong_provenance(self):
        a = fixture()
        a["raw"]["IA_S06"]["payload"]["source"] = "OTHER"

        with self.assertRaises(ValueError):
            m.build(a)

    def test_inference_event_mismatch(self):
        a = fixture()
        a["raw"]["IA_S06"]["payload"]["routes"][
            "HQ_A_S1"
        ]["rtt_avg_ms"] = 5

        with self.assertRaises(ValueError):
            m.build(a)

    # Un desacuerdo entre métodos debe conservar el estado desconocido.
    def test_disagreement_abstains(self):
        p = ia()
        p["source"] = m.INFERENCE_SOURCE

        row = p["routes"]["HQ_A_S1"]
        row["methods"]["P95_RTT"] = "DEGRADED"

        row.update(
            state="UNKNOWN",
            consensus="UNKNOWN",
            reason="MODEL_DISAGREEMENT"
        )

        s = m.build(fixture(p))

        self.assertEqual(s["candidate_incidents"], [])
        self.assertEqual(s["diagnosis"]["hypotheses"], [])
        self.assertTrue(s["diagnosis"]["coverage_gaps"])

    # El consenso de degradación exploratoria no basta para confirmar un fallo.
    def test_degradation_remains_unconfirmed(self):
        p = ia()
        p["source"] = m.INFERENCE_SOURCE

        row = p["routes"]["HQ_A_S1"]

        row.update(
            methods={k: "DEGRADED" for k in METHODS},
            state="UNKNOWN",
            consensus="DEGRADED",
            reason="DEGRADATION_INDICATION_UNCONFIRMED"
        )

        s = m.build(fixture(p))

        self.assertEqual(len(s["candidate_incidents"]), 1)

        h = s["diagnosis"]["hypotheses"][0]
        c = s["candidate_incidents"][0]

        self.assertEqual(h["uncertainty"], "LIMITED")
        self.assertFalse(h["confirmed"])
        self.assertFalse(c["confirmed"])
        self.assertIsNone(h["root_cause"])
        self.assertIsNone(c["root_cause"])

    def test_inconsistent_candidate_excluded(self):
        a = fixture()

        replace(
            a["batch"], "FRR_S02", "OSPF-HQ-s1p",
            state="DEGRADED"
        )

        s = m.build(update_window(a))

        self.assertEqual(s["candidate_incidents"], [])
        self.assertEqual(len(s["excluded_candidate_ids"]), 1)

    # Una ventana fuera del contrato temporal impide utilizar el diagnóstico como observación vigente.
    def test_failed_temporal_window(self):
        a = fixture()

        update_window(
            a,
            end="2026-11-24T03:00:40Z",
            elapsed=41
        )

        s = m.build(a)

        self.assertEqual(s["diagnosis"]["status"], "ABSTAIN_WINDOW")
        self.assertEqual(s["candidate_incidents"], [])

        self.assertFalse(
            m.freshness(s, "2026-11-24T03:00:41Z")[
                "usable_as_current"
            ]
        )

    def test_freshness_and_historical(self):
        s = m.build(fixture())
        before = deepcopy(s)

        self.assertEqual(
            m.freshness(s, END)["status"],
            "RECENT_WINDOW"
        )

        old = m.freshness(s, "2026-11-24T03:02:00Z")

        self.assertEqual(old["status"], "HISTORICAL")
        self.assertFalse(old["usable_as_current"])
        self.assertEqual(s, before)

    def test_future_window(self):
        s = m.build(fixture())

        result = m.freshness(s, START)

        self.assertEqual(result["status"], "FUTURE")
        self.assertFalse(result["usable_as_current"])

    def test_tampered_diagnosis(self):
        s = m.build(fixture())
        s["diagnosis"]["status"] = "CONFIRMED"

        with self.assertRaises(ValueError):
            m.validate(m.canonical(s))

    def test_tampered_authorization(self):
        s = m.build(fixture())
        s["network_mutations_authorized"] = True

        with self.assertRaises(ValueError):
            m.validate(m.canonical(s))

    def test_tampered_provenance(self):
        s = m.build(fixture())
        s["provenance"]["IA_S06"] = "OTHER"

        with self.assertRaises(ValueError):
            m.validate(m.canonical(s))

    def test_invalid_json(self):
        for raw in (
            b'{"x":1,"x":2}',
            b'{"x":NaN}',
            b'[]',
            b'',
            b'x' * (m.MAX_BYTES + 1)
        ):
            with self.assertRaises(ValueError):
                m.decode(raw)


if __name__ == "__main__":
    unittest.main()
