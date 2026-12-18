"""Proyección AIOps de lectura con correspondencia temporal explícita."""

from datetime import timedelta
import math

if __package__:
    from . import contrato_rca as rca
    from . import contrato_intent as intent
    from .contrato_eventos import SOURCES, utc
    from .recomendaciones_rca import recommend
    from .catalogo_runbooks import catalog
    from .recuperacion_documental import cite, corpus
else:
    import contrato_rca as rca
    import contrato_intent as intent
    from contrato_eventos import SOURCES, utc
    from recomendaciones_rca import recommend
    from catalogo_runbooks import catalog
    from recuperacion_documental import cite, corpus


SCHEMA = "NETLAB360_S08_AIOPS_RESPONSE_V1"
MAX_RESPONSE = 2097152

TRANSPORT = {
    "OK", "NOT_STARTED", "INVALID", "UNAVAILABLE"
}


def remaining_rca(snapshot, checked_at):
    """Calcular un límite conservador de vigencia en milisegundos."""

    now = utc(checked_at)

    freshness = rca.freshness(snapshot, checked_at)

    if freshness["status"] != "RECENT_WINDOW":
        return 0

    eligible = {
        row["event_id"]
        for row in snapshot["window"]["rows"]
        if row["eligibility"] == "ELIGIBLE"
    }

    limits = [
        utc(event["observed_at_utc"])
        + timedelta(seconds=SOURCES[event["source"]]["max_age"])
        for event in snapshot["batch"]["events"]
        if event["event_id"] in eligible
    ]

    if not limits:
        return 0

    return max(
        0,
        math.floor(
            (min(limits) - now).total_seconds() * 1000
        )
    )


def remaining_intent(value, checked_at):
    """No prolongar la vigencia original de RCA ni de los costos."""

    if intent.freshness(
        value, checked_at
    )["status"] != "RECENT_WINDOW":

        return 0

    stamps = [utc(value["evaluated_at_utc"])]

    stamps.extend(
        utc(row["observed_at_utc"])
        for row in value["cost_audit"]["rows"]
        if row["observed"] is not None
    )

    expiration = min(stamps) + timedelta(
        seconds=intent.MAX_COST_AGE
    )

    remaining = math.floor(
        (expiration - utc(checked_at)).total_seconds() * 1000
    )

    return max(0, min(
        remaining,
        remaining_rca(value["rca_snapshot"], checked_at)
    ))


def catalog_projection():
    """Exponer procedimientos declarativos y sus referencias propias."""

    value = catalog()

    assert value["network_mutations_authorized"] is False

    actions = value["actions"]

    assert len(actions) == 11

    assert all(
        item["execution_authorized"] is False
        for item in actions.values()
    )

    references = sorted({
        ref
        for item in actions.values()
        for ref in item["references"]
    })

    allowed = {
        row["id"] for row in corpus()["entries"]
    }

    if not set(references) <= allowed:
        raise ValueError("AIOPS_REFERENCE_INVALID")

    return {
        "actions": actions,
        "references": [cite(ref) for ref in references],
        "read_only": sum(
            row["mutation"] is False
            for row in actions.values()
        ),
        "blocked_changes": sum(
            row["mutation"] is True
            for row in actions.values()
        ),
        "network_mutations_authorized": False,
    }


def compose(snapshot, transport, intent_value,
            intent_transport, checked_at):
    """Recalcular recomendaciones sin confundir cortes ni autoridad."""

    if transport not in TRANSPORT or intent_transport not in TRANSPORT:
        raise ValueError("AIOPS_TRANSPORT_INVALID")

    checked_at = utc(checked_at).isoformat()

    result = {
        "schema": SCHEMA,
        "mode": "READ_ONLY_ADVISORY",
        "checked_at_utc": checked_at,
        "transport": transport,
        "status": transport,
        "valid_for_ms": 0,
        "cut": None,
        "intent_transport": intent_transport,
        "intent_status": intent_transport,
        "intent_valid_for_ms": 0,
        "intent": None,
        "catalog": catalog_projection(),
        "root_cause": None,
        "confirmed_incidents": 0,
        "ground_truth": "UNKNOWN",
        "authorization_evidence": False,
        "approval_granted": False,
        "network_mutations_authorized": False,
    }

    if transport != "OK" or snapshot is None:

        if intent_transport == "OK":
            result["intent_status"] = "NO_RCA"

        return result

    snapshot = rca.validate(rca.canonical(snapshot))

    freshness = rca.freshness(snapshot, checked_at)

    result["status"] = freshness["status"]

    if freshness["status"] == "FUTURE":

        result["intent_status"] = "NO_RCA"

        return result

    diagnosis = snapshot["diagnosis"]

    advice = recommend({
        "batch": snapshot["batch"],
        "window": snapshot["window"],
    })

    if (
        advice["approval_granted"] is not False
        or advice["network_mutations_authorized"] is not False
        or advice["requires_fresh_evidence"] is not True
    ):
        raise ValueError("AIOPS_AUTHORITY_INVALID")

    hypotheses = diagnosis["hypotheses"]

    if {
        row["hypothesis_id"]
        for row in advice["recommendations"]
    } != {
        row["hypothesis_id"]
        for row in hypotheses
    }:
        raise ValueError("AIOPS_HYPOTHESIS_MISMATCH")

    result["cut"] = {
        "evaluated_at_utc": snapshot["evaluated_at_utc"],
        "diagnosis": diagnosis["status"],
        "hypotheses": hypotheses,
        "candidates": snapshot["candidate_incidents"],
        "coverage_gaps": diagnosis["coverage_gaps"],
        "recommendations": advice,
        "evidence": [
            {
                key: row[key]
                for key in (
                    "event_id",
                    "source",
                    "resource_id",
                    "observed_at_utc",
                )
            }
            for row in snapshot["batch"]["events"]
        ],
        "network_mutations_authorized": False,
    }

    result["valid_for_ms"] = remaining_rca(
        snapshot, checked_at
    )

    # Aceptamos la información de intención únicamente cuando su contrato y
    # contenido corresponden al corte RCA evaluado.
    if intent_transport == "OK" and intent_value is not None:

        intent_value = intent.validate(
            rca.canonical(intent_value)
        )

        # La igualdad del timestamp no basta: contrastamos
        # también el contenido íntegro del corte.

        if (
            intent_value["rca_cut_utc"]
            != snapshot["evaluated_at_utc"]
            or rca.canonical(intent_value["rca_snapshot"])
            != rca.canonical(snapshot)
        ):

            result["intent_status"] = "CUT_MISMATCH"

        else:

            state = intent.freshness(
                intent_value, checked_at
            )

            result["intent_status"] = state["status"]

            if state["status"] != "FUTURE":

                result["intent"] = {
                    "rca_cut_utc": intent_value["rca_cut_utc"],
                    "evaluated_at_utc":
                        intent_value["evaluated_at_utc"],
                    "evaluation": intent_value["evaluation"],
                    "network_mutations_authorized": False,
                }

                result["intent_valid_for_ms"] = remaining_intent(
                    intent_value, checked_at
                )

    raw = rca.canonical(result)

    if len(raw) > MAX_RESPONSE:
        raise ValueError("AIOPS_RESPONSE_SIZE")

    # Normalizamos las tuplas declarativas como listas JSON.
    return rca.decode(raw) if len(raw) <= rca.MAX_BYTES else result
