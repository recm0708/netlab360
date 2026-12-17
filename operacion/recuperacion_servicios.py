"""Definimos el orden de recuperación de los servicios S08."""

from recuperacion_red import Action


STAGES = (
    (
        "adquisicion",
        (
            "netlab360-s08-observe-bb-hq.service",
            "netlab360-s08-observe-bb-s2.service",
            "netlab360-s08-observe-relay-hq.service",
            "netlab360-s08-observe-relay-s2.service",
            "netlab360-s08-observe-gateway.service",
        ),
    ),
    (
        "alertas",
        (
            "netlab360-s08-alert-receiver.service",
            "netlab360-s08-alert-am.service",
            "netlab360-s08-alert-read.socket",
        ),
    ),
    (
        "diagnostico",
        (
            "netlab360-s08-probe.socket",
            "netlab360-s08-inference.timer",
            "netlab360-s08-rca.timer",
        ),
    ),
    (
        "proveedores",
        (
            "netlab360-s08-grafana.service",
            "netlab360-s08-rag.socket",
            "netlab360-s08-rag.service",
            "netlab360-s08-rfc-verify.socket",
            "netlab360-s08-rfc.service",
            "netlab360-s08-rfc-identity.socket",
            "netlab360-s08-rfc-execute.socket",
        ),
    ),
    (
        "consola",
        (
            "netlab360-s08-console.service",
        ),
    ),
)


def plan():
    """Separamos preparación, inicio y validación de cada grupo."""

    result = [
        Action("verify_network", ()),
        Action("verify_runtime_directories", ()),
        Action("verify_installed_units", ()),
    ]

    for stage, units in STAGES:

        for unit in units:

            result.append(
                Action("start_unit", (unit,))
            )

        result.append(
            Action("verify_stage", (stage,))
        )

    result.append(
        Action("verify_endpoints", ())
    )

    return tuple(result)


def dispatch_services(handlers):
    """Ejecutamos exclusivamente los manejadores del catálogo."""

    actions = plan()

    required = {action.kind for action in actions}

    if required - set(handlers):
        raise ValueError("SERVICE_HANDLERS_MISSING")

    if any(not callable(handlers[k]) for k in required):
        raise ValueError("SERVICE_HANDLER_INVALID")

    for action in actions:
        handlers[action.kind](*action.args)
