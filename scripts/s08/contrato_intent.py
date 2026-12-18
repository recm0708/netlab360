"""Contrato de Intent Assurance vinculado con un corte RCA validado."""

from __future__ import annotations

from copy import deepcopy

if __package__:
    from . import contrato_rca as rca
    from .intent_assurance import evaluate
    from .contrato_eventos import utc
else:
    import contrato_rca as rca
    from intent_assurance import evaluate
    from contrato_eventos import utc


SCHEMA = "NETLAB360_S08_INTENT_SNAPSHOT_V1"

MAX_BYTES = rca.MAX_BYTES

AUDIT_SCHEMA = "NETLAB360_S07_CONFIG_AUDIT_V1"

REFERENCE = "S03_CANDIDATE_SOT_MATCHED_S02_COST_PROFILE"

MAX_COST_AGE = 30

AUDIT_KEYS = {
    "schema",
    "mode",
    "started_at_utc",
    "ended_at_utc",
    "reference",
    "rows",
    "historical_rca_causal_link",
    "network_mutations_authorized",
}

ROW_KEYS = {
    "site",
    "interface",
    "expected",
    "observed",
    "observed_at_utc",
    "status",
    "reason",
}


def validate_audit(audit):
    """Rechazar campos no autorizados y observaciones incoherentes."""

    if not isinstance(audit, dict) or set(audit) != AUDIT_KEYS:
        raise ValueError("INTENT_AUDIT_FIELDS")

    if (
        audit["schema"] != AUDIT_SCHEMA
        or audit["reference"] != REFERENCE
        or audit["mode"] != "SEPARATE_READ_ONLY_SOT_AUDIT"
        or audit["historical_rca_causal_link"] is not False
        or audit["network_mutations_authorized"] is not False
        or not isinstance(audit["rows"], list)
        or len(audit["rows"]) != 8
    ):
        raise ValueError("INTENT_AUDIT_CONTRACT")

    start = utc(audit["started_at_utc"])
    end = utc(audit["ended_at_utc"])

    if not 0 <= (end - start).total_seconds() <= 30:
        raise ValueError("INTENT_AUDIT_DURATION")

    # El contrato de costos valida cada fila, su valor observado y su marca temporal antes de evaluar la conformidad.
    for row in audit["rows"]:

        if not isinstance(row, dict) or set(row) != ROW_KEYS:
            raise ValueError("INTENT_COST_FIELDS")

        value = row["observed"]
        stamp = row["observed_at_utc"]

        if value is not None:

            if type(value) is not int or not 1 <= value <= 65535:
                raise ValueError("INTENT_COST_VALUE")

            if stamp is None:
                raise ValueError("INTENT_COST_TIMESTAMP")

        if stamp is not None and not start <= utc(stamp) <= end:
            raise ValueError("INTENT_COST_TIMESTAMP")

        reason = (
            "EXPLICIT_COST_ABSENT_OR_UNVERIFIED"
            if value is None
            else "EXPLICIT_COST_COMPARISON"
        )

        if row["reason"] != reason:
            raise ValueError("INTENT_COST_REASON")

    return deepcopy(audit)


def build(snapshot, audit):
    """Recalcular el resultado a partir de evidencia RCA y costos."""

    snapshot = rca.validate(rca.canonical(snapshot))
    audit = validate_audit(audit)

    acquisition = {
        "batch": snapshot["batch"],
        "window": snapshot["window"],
    }

    result = evaluate(acquisition, audit)

    if result["temporally_aligned"] is not True:
        raise ValueError("INTENT_WINDOW_NOT_ALIGNED")

    freshness = rca.freshness(
        snapshot, audit["ended_at_utc"]
    )

    if freshness["status"] != "RECENT_WINDOW":
        raise ValueError("INTENT_RCA_NOT_RECENT")

    value = {
        "schema": SCHEMA,
        "mode": "READ_ONLY_ADVISORY",
        "evaluated_at_utc": audit["ended_at_utc"],
        "rca_cut_utc": snapshot["evaluated_at_utc"],
        "rca_snapshot": snapshot,
        "cost_audit": audit,
        "evaluation": result,
        "root_cause": None,
        "authorization_evidence": False,
        "approval_granted": False,
        "network_mutations_authorized": False,
    }

    if len(rca.canonical(value)) > MAX_BYTES:
        raise ValueError("INTENT_SIZE_INVALID")

    return value


def validate(raw):
    """Recalcular la totalidad del contrato antes de utilizarlo."""

    value = rca.decode(raw)

    if (
        value.get("schema") != SCHEMA
        or not isinstance(value.get("rca_snapshot"), dict)
        or not isinstance(value.get("cost_audit"), dict)
    ):
        raise ValueError("INTENT_ENVELOPE_INVALID")

    expected = build(
        value["rca_snapshot"],
        value["cost_audit"]
    )

    if rca.canonical(value) != rca.canonical(expected):
        raise ValueError("INTENT_CONTRACT_MISMATCH")

    return expected


def freshness(snapshot, as_of):
    """Separar un resultado vigente de las observaciones conservadas."""

    now = utc(as_of)
    end = utc(snapshot["evaluated_at_utc"])

    rca_state = rca.freshness(
        snapshot["rca_snapshot"], as_of
    )

    # La clasificación temporal separa cortes futuros e históricos de mediciones que todavía pueden respaldar una evaluación vigente.
    if now < end:
        status = "FUTURE"

    # Clasificamos como histórico un resultado cuyo diagnóstico causal no
    # pertenece a la ventana reciente.
    elif rca_state["status"] != "RECENT_WINDOW":
        status = "HISTORICAL"

    # Impedimos utilizar costos vencidos como evidencia operacional actual.
    elif (now - end).total_seconds() > MAX_COST_AGE:
        status = "HISTORICAL"

    else:
        measured = [
            utc(row["observed_at_utc"])
            for row in snapshot["cost_audit"]["rows"]
            if row["observed"] is not None
        ]

        expired = any(
            (now - stamp).total_seconds() > MAX_COST_AGE
            for stamp in measured
        )

        status = "HISTORICAL" if expired else "RECENT_WINDOW"

    return {
        "status": status,
        "checked_at_utc": now.isoformat(),
        "evaluated_at_utc": end.isoformat(),
        "rca_status": rca_state["status"],
        "usable_as_current": status == "RECENT_WINDOW",
        "network_mutations_authorized": False,
    }
