"""Catálogo fijo de propuestas de intervención; no concede autorización."""
from dataclasses import dataclass, asdict


@dataclass(frozen=True)
class Scenario:
    action: str
    resource: str
    stimulus: str
    restoration: str
    family: str


# Reutilizamos alcances previamente ensayados, no comandos enviados por clientes.
SCENARIOS = (
    Scenario("WAN_PRIMARY", "R-HQ/s1p", "Interrupción temporal del enlace principal HQ-S1", "Enlace arriba y FIB principal comprobados", "WAN"),
    Scenario("OSPF_COST", "R-S1/s1b", "Costo experimental 100 a 150", "Costo 100 y verificación de intención", "WAN"),
    Scenario("HTTP_HA", "netlab360-s05-ha-backend-hq.service", "Indisponibilidad temporal del backend HQ", "Backend HQ activo y seleccionado", "HTTP"),
    Scenario("LACP_MEMBER", "S1: miembro cliente s5c1", "Pérdida temporal de un miembro", "Dos miembros en ambos extremos", "LACP"),
    Scenario("SDN_PORT", "SDN/sdna0", "Interrupción del puerto aislado A", "Puerto arriba, A-B permitido y B-C aislado", "SDN"),
    Scenario("HQ_LATENCY", "nl360-s02-h-hq-120/eth0", "Retardo temporal 40 ms, 35 s", "Cola basal noqueue comprobada", "NETEM"),
)


def catalog():
    """Retornar una proyección nueva; ningún escenario está habilitado."""
    return [dict(asdict(row), execution_enabled=False) for row in SCENARIOS]


def preview(payload):
    """Seleccionar exactamente una acción del catálogo, sin argumentos libres."""
    if type(payload) is not dict or set(payload) != {"action"} or type(payload["action"]) is not str:
        raise ValueError("INVALID_RFC_SELECTION")
    selected = [row for row in catalog() if row["action"] == payload["action"]]
    if len(selected) != 1:
        raise ValueError("UNKNOWN_RFC_ACTION")
    return {
        "schema": "NETLAB360_S08_RFC_PREVIEW_V1",
        "mode": "PREVIEW_ONLY",
        "selection": selected[0],
        "requirements": ["PROTECTED_PREFLIGHT", "SEPARATE_ADMIN_APPROVAL", "SINGLE_USE", "WATCHDOG_BEFORE_CHANGE", "VERIFIED_RESTORATION", "AUDIT"],
        "approval_granted": False,
        "network_mutations_authorized": False,
        "persisted": False,
    }
