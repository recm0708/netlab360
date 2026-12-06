#!/usr/bin/env python3
"""Producir un lote acotado S06 para el lector S08, sin publicar ni entrenar."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
ROUTES = ("HQ_A_S1", "HQ_A_S2")
METHODS = ("P95_RTT", "IsolationForest", "LogisticRegression")
FEATURES = {"rtt_avg_ms", "rtt_p95_ms", "rtt_mdev_ms", "loss_pct"}
SOURCE = "NETLAB360_S08_INTERNAL_INFERENCE"
REASONS = {"NORMAL": "BASELINE_AND_UNANIMOUS_NORMAL_SCOPED",
           "DEGRADED": "DEGRADATION_INDICATION_UNCONFIRMED",
           "UNKNOWN": "MODEL_DISAGREEMENT"}


def project_live(route, data, stamp):
    """Conservar el consenso original, sin atribuir verdad de terreno."""
    if (route not in ROUTES or not isinstance(data, dict)
            or data.get("schema") != "NETLAB360_S06_046_FRESH_INFERENCE_V1"
            or data.get("mode") != "FRESH_READONLY_EXPLORATORY"
            or data.get("route") != route
            or data.get("observed_at_utc") != stamp
            or data.get("fresh_telemetry_verified") is not True
            or data.get("ground_truth_label") != "UNKNOWN"
            or any(data.get(k) is not False for k in (
                "network_mutations_authorized", "production_deployment_authorized",
                "new_independent_validation", "model_generalization_demonstrated"))):
        raise ValueError("INFERENCE_SOURCE_INVALID")
    features, predictions = data.get("features"), data.get("predictions")
    explanation = data.get("explanation")
    if (not isinstance(features, dict) or set(features) != FEATURES
            or any(type(v) not in (int, float) or not math.isfinite(v)
                   or not 0 <= v <= 10**9 for v in features.values())
            or features["loss_pct"] != 0
            or not isinstance(explanation, dict)
            or explanation.get("source") != "NETLAB360_REAL_HQ_TO_S1_S2"
            or explanation.get("target") != "nl360-s02-h-hq-120/eth0"
            or explanation.get("scope") != "HQ_CLIENT_EGRESS_NETWORK_STATE"
            or explanation.get("confidence_calibrated") is not False
            or explanation.get("model_generalization_demonstrated") is not False
            or not isinstance(predictions, dict) or set(predictions) != set(METHODS)
            or any(v not in ("NORMAL", "DEGRADED") for v in predictions.values())):
        raise ValueError("INFERENCE_FEATURES_OR_PROVENANCE_INVALID")
    consensus = next(iter(predictions.values())) if len(set(predictions.values())) == 1 else "UNKNOWN"
    state = "NORMAL" if consensus == "NORMAL" else "UNKNOWN"
    if (data.get("binary_consensus") != consensus or data.get("operational_state") != state
            or data.get("reason") != REASONS[consensus]):
        raise ValueError("INFERENCE_CONSENSUS_INVALID")
    return {"route": route, "available": True, "state": state,
            "consensus": consensus, "ground_truth": "UNKNOWN",
            "reason": REASONS[consensus], "observed_at_utc": stamp,
            "rtt_avg_ms": features["rtt_avg_ms"], "loss_pct": features["loss_pct"],
            "methods": {key: predictions[key] for key in METHODS},
            "network_mutations_authorized": False,
            "production_deployment_authorized": False}


def build_snapshot(results, stamp, *, now=None):
    """Las dos rutas deben corresponder al mismo corte real y vigente."""
    if not isinstance(results, dict) or set(results) != set(ROUTES):
        raise ValueError("INFERENCE_ROUTE_SET_INVALID")
    observed = datetime.fromisoformat(stamp)
    current = now if now is not None else datetime.now(timezone.utc)
    if observed.tzinfo is None or current.tzinfo is None:
        raise ValueError("INFERENCE_TIMESTAMP_WITHOUT_ZONE")
    if not 0 <= (current - observed).total_seconds() <= 30:
        raise ValueError("INFERENCE_TIMESTAMP_OUT_OF_RANGE")
    return {"schema": "NETLAB360_S06_047_NOC_AI_ADAPTER_V1",
            "mode": "READ_ONLY_EXPLORATORY", "source": SOURCE,
            "graph_s05_independent": True,
            "production_deployment_authorized": False,
            "network_mutations_authorized": False,
            "routes": {route: project_live(route, results[route], stamp) for route in ROUTES}}


def capture(*, installed=False):
    """Una sola adquisición autorizada; la telemetría histórica queda intacta."""
    if os.geteuid() == 0:
        raise RuntimeError("INFERENCE_MUST_NOT_RUN_AS_ROOT")
    sys.path.insert(0, str(ROOT / "scripts/s06"))
    import telemetria_hq_live as telemetry
    import inferencia_hq_readonly as inference

    if installed:
        # El supervisor usa una copia instalada de solo lectura, no un worktree.
        import medir_rendimiento as measurements
        if ROOT != Path("/opt/netlab360-s08-inference/repo"):
            raise ValueError("UNEXPECTED_INSTALLED_ROOT")
        telemetry.preflight = lambda: measurements.preflight(verify_repo=False)

    snapshot = telemetry.capture_once()
    telemetry.validate_snapshot(snapshot)
    original = telemetry.LATEST
    with tempfile.TemporaryDirectory(prefix="netlab360-s08-inference-") as tmp:
        private = Path(tmp) / "snapshot.json"
        with private.open("x", encoding="utf-8") as stream:
            json.dump(snapshot, stream, ensure_ascii=False, allow_nan=False)
        private.chmod(0o600)
        try:
            telemetry.LATEST = private
            results = {route: inference.infer_live(route) for route in ROUTES}
            telemetry.validate_snapshot(snapshot)
            return build_snapshot(results, snapshot["collected_at_utc"])
        finally:
            telemetry.LATEST = original


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true", required=True)
    parser.add_argument("--installed", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    data = capture(installed=args.installed)
    print(json.dumps(data, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
