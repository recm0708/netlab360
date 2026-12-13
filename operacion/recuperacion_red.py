#!/usr/bin/env python3
"""Organizamos la recuperación de una instalación existente.

Conservamos los contenedores y las identidades protegidas.
Los contratos de ejecución se integran posteriormente con
la custodia y las guardas del orquestador.
"""

import argparse
from dataclasses import dataclass
from typing import Callable

from reconstruir import (
    HA_SERVICES,
    OBSERVABILITY,
    network_steps,
    service_steps,
)


@dataclass(frozen=True)
class Action:

    kind: str
    args: tuple[str, ...]


MARKERS = {
    "WAN": "s02/wan-links-state.json",
    "LAN": "s02/lan-vlan-state.json",
    "HA": "s05/ha/state.json",
    "LACP_HQ": "s05/lacp-multisede/state-hq.json",
    "LACP_S1": "s05/lacp-multisede/state-s1.json",
    "LACP_S2": "s05/lacp-multisede/state-s2.json",
    "SDN": "s05/sdn-faucet/state-sdn.json",
}

ROUTERS = (
    "nl360-s02-r-hq",
    "nl360-s02-r-s1",
    "nl360-s02-r-s2",
)


def component(name):
    """Reutilizamos el catálogo de construcción existente."""

    actions = [
        Action("archive_marker", (name, MARKERS[name]))
    ]

    actions.extend(
        Action(kind, tuple(argv))
        for kind, argv in network_steps(name)
    )

    return actions


def plan():
    """Describimos el orden de recuperación sin ejecutar acciones."""

    result = [
        Action("cold_boot_guard", ()),
        Action("preserve_state", ()),
        Action("start_existing_routers", ROUTERS),
        Action("verify_router_identity", ()),
    ]

    result.extend(component("WAN"))

    result.append(Action("command", (
        "python3",
        "scripts/validacion/validar_ospf_s02.py",
    )))

    result.extend(component("LAN"))

    result.append(Action("command", (
        "python3",
        "scripts/validacion/validar_lan_s02.py",
    )))

    result.extend(
        Action(kind, tuple(argv))
        for kind, argv in service_steps(OBSERVABILITY)
    )

    result.append(Action("wait", ("baseline",)))

    result.extend(component("HA"))

    result.extend(
        Action(kind, tuple(argv))
        for kind, argv in service_steps(HA_SERVICES)
    )

    result.append(Action("wait", ("ha",)))

    for name in ("LACP_HQ", "LACP_S1", "LACP_S2"):
        result.extend(component(name))

    # Conservamos el marcador SDN para validar la propiedad.
    # Su custodia se realiza antes de reconstruir los enlaces.

    result.extend((
        Action("custody_marker", ("SDN", MARKERS["SDN"])),
        Action("recover_existing_sdn", ()),
        Action("verify_router_pin", ()),
        Action("command", ("bash", "operacion/estado.sh")),
        Action("verify_management", ()),
    ))

    return tuple(result)


def dispatch(handlers: dict[str, Callable]):
    """Aplicamos el catálogo mediante ejecutores explícitos.

    Exigimos todos los manejadores antes de comenzar.
    Detenemos la secuencia ante el primer error y no
    reintentamos automáticamente operaciones parciales.
    """

    actions = plan()

    missing = {action.kind for action in actions} - set(handlers)

    if missing:
        raise ValueError(
            "RECOVERY_HANDLERS_MISSING: "
            + ",".join(sorted(missing))
        )

    if any(
        not callable(handlers[action.kind])
        for action in actions
    ):
        raise ValueError("RECOVERY_HANDLER_INVALID")

    for action in actions:
        handlers[action.kind](*action.args)


# La interfaz CLI solo enumera el catálogo; no invoca manejadores ni aplica la recuperación.
def main():

    parser = argparse.ArgumentParser(description=__doc__)

    parser.add_argument(
        "--plan",
        action="store_true",
        required=True,
    )

    parser.parse_args()

    for index, action in enumerate(plan(), 1):

        print(
            f"{index:02d}. {action.kind}: "
            + " ".join(action.args)
        )

    print(f"ACCIONES_PLANIFICADAS={len(plan())}")
    print("RECUPERACION_APLICADA=NO")
    print("EJECUTOR_PROTEGIDO_INTEGRADO=NO")


if __name__ == "__main__":
    main()
