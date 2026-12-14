"""Contrato de diagnóstico RCA, sin adquisición ni acciones de red."""

from __future__ import annotations

import json

if __package__:
    from .adquisicion_integrada import assess
else:
    from adquisicion_integrada import assess
if __package__:
    from .adaptadores_noc import ia_events
else:
    from adaptadores_noc import ia_events
if __package__:
    from .contexto_rca import build_context
else:
    from contexto_rca import build_context
if __package__:
    from .contrato_eventos import utc
else:
    from contrato_eventos import utc
if __package__:
    from .contrato_incidentes import candidates
else:
    from contrato_incidentes import candidates
if __package__:
    from .correlacion_evidencias import correlate
else:
    from correlacion_evidencias import correlate
if __package__:
    from .diagnostico_rca import diagnose
else:
    from diagnostico_rca import diagnose


SCHEMA = "NETLAB360_S08_RCA_SNAPSHOT_V1"

MAX_BYTES = 1_048_576

INFERENCE_SOURCE = "NETLAB360_S08_INTERNAL_INFERENCE"

PROVENANCE = {
    "NOC_S05": "http://127.0.0.1:9130/api/v1/graph",
    "PROMETHEUS_S04": "http://127.0.0.1:9091",
    "FRR_S02": "local:FRR_S02_READONLY",
    "IA_S06": "/run/netlab360-s08-inference/diagnostics.json",
}

ALLOWED_INFERENCE_TRANSPORT = {
    "OK", "INVALID", "UNAVAILABLE", "NOT_STARTED"
}


def canonical(value):
    """Serialización determinista, sin números no finitos."""
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def unique_pairs(items):
    """No aceptar claves JSON duplicadas."""
    result = {}

    for key, value in items:
        if key in result:
            raise ValueError("DUPLICATE_JSON_KEY")
        result[key] = value

    return result


def reject_constant(value):
    raise ValueError("NONFINITE_JSON_NUMBER")


def decode(raw):
    """Decodificar exclusivamente un objeto JSON de tamaño acotado."""
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("RCA_SIZE_INVALID")

    value = json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=unique_pairs,
        parse_constant=reject_constant
    )

    if not isinstance(value, dict):
        raise ValueError("RCA_OBJECT_REQUIRED")

    return value


def verify_inference(acquisition):
    """Contrastar las señales con el snapshot interno realmente leído."""
    batch = acquisition["batch"]
    original = acquisition["raw"]["IA_S06"]

    transport = original["transport"]
    payload = original["payload"]
    received = original["received_at_utc"]

    if (
        transport not in ALLOWED_INFERENCE_TRANSPORT
        or batch["sources"]["IA_S06"] != transport
    ):
        raise ValueError("INFERENCE_TRANSPORT_MISMATCH")

    # Un transporte correcto no basta: la inferencia debe cumplir el esquema, el alcance de solo lectura y el catálogo de rutas autorizado.
    if transport == "OK":
        if (
            not isinstance(payload, dict)
            or payload.get("source") != INFERENCE_SOURCE
            or payload.get("schema")
                != "NETLAB360_S06_047_NOC_AI_ADAPTER_V1"
            or payload.get("mode") != "READ_ONLY_EXPLORATORY"
            or payload.get("graph_s05_independent") is not True
            or payload.get("network_mutations_authorized") is not False
            or payload.get("production_deployment_authorized") is not False
            or not isinstance(payload.get("routes"), dict)
            or set(payload["routes"]) != {"HQ_A_S1", "HQ_A_S2"}
        ):
            raise ValueError("INFERENCE_PROVENANCE_INVALID")

    elif payload is not None:
        raise ValueError("INFERENCE_FAILED_TRANSPORT_WITH_PAYLOAD")

    expected = ia_events(payload, received)

    observed = [
        row for row in batch["events"]
        if row["source"] == "IA_S06"
    ]

    key = lambda row: row["resource_id"]

    if canonical(sorted(expected, key=key)) != canonical(
        sorted(observed, key=key)
    ):
        raise ValueError("INFERENCE_EVENT_MISMATCH")


def derive(batch, window):
    """Reutilizar los motores originales y sus límites de incertidumbre."""
    sources = batch.get("sources")

    if (
        not isinstance(sources, dict)
        or set(sources) != set(PROVENANCE)
        or sources["IA_S06"] not in ALLOWED_INFERENCE_TRANSPORT
        or any(
            not isinstance(status, str)
            or not 0 < len(status) <= 64
            for status in sources.values()
        )
    ):
        raise ValueError("RCA_SOURCE_INVENTORY_INVALID")

    acquisition = {"batch": batch, "window": window}

    context = build_context(acquisition)
    correlation = correlate(acquisition)
    diagnosis = diagnose(acquisition)

    usable = {
        row["event_id"]
        for row in correlation["evidence"]
        if row["usable"]
    }

    original_candidates = candidates(acquisition)

    incidents = [
        row for row in original_candidates
        if row["evidence_event_ids"]
        and set(row["evidence_event_ids"]) <= usable
    ]

    rejected = [
        row["incident_id"]
        for row in original_candidates
        if row not in incidents
    ]

    return {
        "schema": SCHEMA,
        "mode": "READ_ONLY_ADVISORY",
        "evaluated_at_utc": window["ended_at_utc"],
        "authorization_evidence": False,
        "network_mutations_authorized": False,
        "ground_truth": "UNKNOWN",
        "root_cause": None,
        "confirmed_incidents": 0,
        "provenance": dict(PROVENANCE),
        "batch": batch,
        "window": window,
        "context": context,
        "correlation": correlation,
        "diagnosis": diagnosis,
        "candidate_incidents": incidents,
        "excluded_candidate_ids": rejected,
    }


def build(acquisition):
    """Construir el snapshot sin publicar respuestas originales completas."""
    verify_inference(acquisition)

    result = derive(
        acquisition["batch"],
        acquisition["window"]
    )

    if len(canonical(result)) > MAX_BYTES:
        raise ValueError("RCA_SIZE_INVALID")

    return result


def validate(raw):
    """Recalcular las proyecciones y rechazar alteraciones del contrato."""
    value = decode(raw)

    if (
        value.get("schema") != SCHEMA
        or not isinstance(value.get("batch"), dict)
        or not isinstance(value.get("window"), dict)
    ):
        raise ValueError("RCA_ENVELOPE_INVALID")

    expected = derive(value["batch"], value["window"])

    if canonical(expected) != canonical(value):
        raise ValueError("RCA_CONTRACT_MISMATCH")

    return expected


def freshness(snapshot, as_of):
    """Evaluar vigencia sin reescribir las observaciones históricas."""
    window = snapshot["window"]
    now = utc(as_of)
    ended = utc(window["ended_at_utc"])

    rows = []

    if now < ended:
        return {
            "status": "FUTURE",
            "usable_as_current": False,
            "evaluated_at_utc": ended.isoformat(),
            "checked_at_utc": now.isoformat(),
            "rows": rows,
            "network_mutations_authorized": False,
        }

    original = {
        row["event_id"]: row["eligibility"]
        for row in window["rows"]
    }

    for event in snapshot["batch"]["events"]:
        status, age = assess(event, as_of)

        rows.append({
            "event_id": event["event_id"],
            "eligibility_at_window": original[event["event_id"]],
            "eligibility_at_read": status,
            "age_seconds": age,
        })

    expired = any(
        row["eligibility_at_window"] == "ELIGIBLE"
        and row["eligibility_at_read"] != "ELIGIBLE"
        for row in rows
    )

    any_eligible = any(
        row["eligibility_at_read"] == "ELIGIBLE"
        for row in rows
    )

    if not window["temporal_gate"]:
        status = "ABSTAIN_WINDOW"
    elif expired or not any_eligible:
        status = "HISTORICAL"
    else:
        status = "RECENT_WINDOW"

    return {
        "status": status,
        "usable_as_current": status == "RECENT_WINDOW",
        "evaluated_at_utc": ended.isoformat(),
        "checked_at_utc": now.isoformat(),
        "rows": rows,
        "network_mutations_authorized": False,
    }
