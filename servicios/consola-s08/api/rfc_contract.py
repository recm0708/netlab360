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


# Exponemos solicitudes adicionales solo mediante el transporte supervisado; NOOP conserva su contrato histórico.
SUPERVISED_EXTRA = (
    Scenario('LAN_PORT_HQ', 'SW-HQ/a120', 'Interrupción del puerto de acceso de servicios HQ', 'Puerto, conectividad y línea base restaurados', 'LAN'),
    Scenario('LAN_PORT_S1', 'SW-S1/a220', 'Interrupción del puerto de acceso de servicios S1', 'Puerto, conectividad y línea base restaurados', 'LAN'),
    Scenario('LAN_PORT_S2', 'SW-S2/a320', 'Interrupción del puerto de acceso de servicios S2', 'Puerto, conectividad y línea base restaurados', 'LAN'),
    Scenario('LAN_SWITCH_HQ', 'SW-HQ/br0', 'Interrupción del bridge LAN HQ', 'Bridge arriba y acceso a las VLAN comprobado', 'LAN'),
    Scenario('LAN_SWITCH_S1', 'SW-S1/br0', 'Interrupción del bridge LAN S1', 'Bridge arriba y acceso a las VLAN comprobado', 'LAN'),
    Scenario('LAN_SWITCH_S2', 'SW-S2/br0', 'Interrupción del bridge LAN S2', 'Bridge arriba y acceso a las VLAN comprobado', 'LAN'),
    Scenario('WAN_BACKUP_S1', 'R-HQ/s1b', 'Pérdida temporal de respaldo HQ–S1', 'Enlace secundario, OSPF y FIB recuperados; principal conservado', 'WAN'),
    Scenario('WAN_BACKUP_S2', 'R-HQ/s2b', 'Pérdida temporal de respaldo HQ–S2', 'Enlace secundario, OSPF y FIB recuperados; principal conservado', 'WAN'),
    Scenario('VLAN_GATEWAY_110', 'R-HQ/trunk0.110', 'Interrupción de la puerta de enlace VLAN 110', 'Puerta de enlace, conectividad y línea base OSPF recuperadas', 'VLAN'),
    Scenario('VLAN_GATEWAY_120', 'R-HQ/trunk0.120', 'Interrupción de la puerta de enlace VLAN 120', 'Puerta de enlace, conectividad y línea base OSPF recuperadas', 'VLAN'),
    Scenario('VLAN_GATEWAY_130', 'R-HQ/trunk0.130', 'Interrupción de la puerta de enlace VLAN 130', 'Puerta de enlace, conectividad y línea base OSPF recuperadas', 'VLAN'),
    Scenario('VLAN_GATEWAY_210', 'R-S1/trunk0.210', 'Interrupción de la puerta de enlace VLAN 210', 'Puerta de enlace, conectividad y línea base OSPF recuperadas', 'VLAN'),
    Scenario('VLAN_GATEWAY_220', 'R-S1/trunk0.220', 'Interrupción de la puerta de enlace VLAN 220', 'Puerta de enlace, conectividad y línea base OSPF recuperadas', 'VLAN'),
    Scenario('VLAN_GATEWAY_230', 'R-S1/trunk0.230', 'Interrupción de la puerta de enlace VLAN 230', 'Puerta de enlace, conectividad y línea base OSPF recuperadas', 'VLAN'),
    Scenario('VLAN_GATEWAY_310', 'R-S2/trunk0.310', 'Interrupción de la puerta de enlace VLAN 310', 'Puerta de enlace, conectividad y línea base OSPF recuperadas', 'VLAN'),
    Scenario('VLAN_GATEWAY_320', 'R-S2/trunk0.320', 'Interrupción de la puerta de enlace VLAN 320', 'Puerta de enlace, conectividad y línea base OSPF recuperadas', 'VLAN'),
    Scenario('VLAN_GATEWAY_330', 'R-S2/trunk0.330', 'Interrupción de la puerta de enlace VLAN 330', 'Puerta de enlace, conectividad y línea base OSPF recuperadas', 'VLAN'),
    Scenario('WAN_PRIMARY_S2', 'R-HQ/s2p', 'Interrupción temporal del enlace principal HQ–S2', 'Enlace, FIB principal y continuidad comprobados', 'WAN'),
    Scenario('WAN_ISOLATE_ALL', 'R-HQ/s1p,s1b,s2p,s2b', 'Aislamiento de los cuatro enlaces WAN', 'Cuatro enlaces, vecinos, rutas y conectividad recuperados', 'WAN'),
    Scenario('ROUTER_ISOLATE_HQ', 'R-HQ / interfaces WAN y trunk0', 'Aislamiento lógico de las interfaces del router HQ', 'Identidad, interfaces, adyacencias y conectividad recuperadas', 'Router'),
    Scenario('ROUTER_ISOLATE_S1', 'R-S1 / interfaces WAN y trunk0', 'Aislamiento lógico de las interfaces del router S1', 'Identidad, interfaces, adyacencias y conectividad recuperadas', 'Router'),
    Scenario('ROUTER_ISOLATE_S2', 'R-S2 / interfaces WAN y trunk0', 'Aislamiento lógico de las interfaces del router S2', 'Identidad, interfaces, adyacencias y conectividad recuperadas', 'Router'),
    Scenario('SITE_ISOLATE_HQ', 'HQ / WAN y bridge LAN', 'Aislamiento lógico WAN/LAN de la sede HQ', 'Interfaces, bridge, rutas y acceso a las VLAN recuperados', 'Sede'),
    Scenario('SITE_ISOLATE_S1', 'S1 / WAN y bridge LAN', 'Aislamiento lógico WAN/LAN de la sede S1', 'Interfaces, bridge, rutas y acceso a las VLAN recuperados', 'Sede'),
    Scenario('SITE_ISOLATE_S2', 'S2 / WAN y bridge LAN', 'Aislamiento lógico WAN/LAN de la sede S2', 'Interfaces, bridge, rutas y acceso a las VLAN recuperados', 'Sede'),
    Scenario('MULTISITE_ISOLATE', 'HQ, S1 y S2 / cuatro WAN y tres bridges', 'Aislamiento lógico WAN/LAN multisede', 'Miembros propios, conectividad y línea base integral de WAN/LAN recuperados', 'Multisede'),
    Scenario('VLAN_SEGMENT_110', 'SW-HQ/a110 y R-HQ/trunk0.110', 'Aislamiento de todos los puertos de acceso y puerta de enlace VLAN 110', 'Puertos, gateway, acceso remoto y VLAN vecinas comprobados', 'Segmento VLAN'),
    Scenario('VLAN_SEGMENT_120', 'SW-HQ/a120,ha-hq21,ha-hq23,s5bond0 y R-HQ/trunk0.120', 'Aislamiento de todos los puertos de acceso y puerta de enlace VLAN 120', 'Puertos, gateway, acceso remoto y VLAN vecinas comprobados', 'Segmento VLAN'),
    Scenario('VLAN_SEGMENT_130', 'SW-HQ/a130 y R-HQ/trunk0.130', 'Aislamiento de todos los puertos de acceso y puerta de enlace VLAN 130', 'Puertos, gateway, acceso remoto y VLAN vecinas comprobados', 'Segmento VLAN'),
    Scenario('VLAN_SEGMENT_210', 'SW-S1/a210 y R-S1/trunk0.210', 'Aislamiento de todos los puertos de acceso y puerta de enlace VLAN 210', 'Puertos, gateway, acceso remoto y VLAN vecinas comprobados', 'Segmento VLAN'),
    Scenario('VLAN_SEGMENT_220', 'SW-S1/a220,ha-s121,s5bond0 y R-S1/trunk0.220', 'Aislamiento de todos los puertos de acceso y puerta de enlace VLAN 220', 'Puertos, gateway, acceso remoto y VLAN vecinas comprobados', 'Segmento VLAN'),
    Scenario('VLAN_SEGMENT_230', 'SW-S1/a230 y R-S1/trunk0.230', 'Aislamiento de todos los puertos de acceso y puerta de enlace VLAN 230', 'Puertos, gateway, acceso remoto y VLAN vecinas comprobados', 'Segmento VLAN'),
    Scenario('VLAN_SEGMENT_310', 'SW-S2/a310 y R-S2/trunk0.310', 'Aislamiento de todos los puertos de acceso y puerta de enlace VLAN 310', 'Puertos, gateway, acceso remoto y VLAN vecinas comprobados', 'Segmento VLAN'),
    Scenario('VLAN_SEGMENT_320', 'SW-S2/a320,s5bond0 y R-S2/trunk0.320', 'Aislamiento de todos los puertos de acceso y puerta de enlace VLAN 320', 'Puertos, gateway, acceso remoto y VLAN vecinas comprobados', 'Segmento VLAN'),
    Scenario('VLAN_SEGMENT_330', 'SW-S2/a330 y R-S2/trunk0.330', 'Aislamiento de todos los puertos de acceso y puerta de enlace VLAN 330', 'Puertos, gateway, acceso remoto y VLAN vecinas comprobados', 'Segmento VLAN'),
    Scenario('HTTP_FRONTEND_DOWN', 'netlab360-s05-ha-frontal-hq.service', 'Indisponibilidad temporal del frontal HTTP HQ', 'Frontal activo, backend HQ seleccionado, ambos backends saludables y acceso IP conservado', 'Servicio HTTP'),
)


def supervised_catalog():
    """Proyectamos las 42 propuestas inertes sin alterar los registros históricos."""
    return catalog() + [dict(asdict(row), execution_enabled=False) for row in SUPERVISED_EXTRA]


def preview(payload, *, supervised=False):
    """Seleccionar exactamente una acción del catálogo, sin argumentos libres."""
    if type(payload) is not dict or set(payload) != {"action"} or type(payload["action"]) is not str:
        raise ValueError("INVALID_RFC_SELECTION")
    selected = [row for row in (supervised_catalog() if supervised else catalog()) if row["action"] == payload["action"]]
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


def supervised_preview(payload):
    """Seleccionamos propuestas ampliadas por contrato interno, nunca por un flag del cliente."""
    return preview(payload, supervised=True)
