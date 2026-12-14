"""Contrato de observación funcional de los recursos de la red multisede."""
from datetime import datetime, timezone
import re

# Identidades y extremos establecidos por el IPAM y las configuraciones FRR.
SITES = ("HQ", "S1", "S2")
ROUTER_IDS = dict(zip(SITES, ("10.79.0.1", "10.79.0.2", "10.79.0.3")))
WAN = {
    "HQ-S1-P": ("S1", "s1p", "10.78.0.1", "10.78.0.2"),
    "HQ-S1-B": ("S1", "s1b", "10.78.0.5", "10.78.0.6"),
    "HQ-S2-P": ("S2", "s2p", "10.78.0.9", "10.78.0.10"),
    "HQ-S2-B": ("S2", "s2b", "10.78.0.13", "10.78.0.14"),
}
VLAN = {str((i+1)*100+j): (site, f"10.{70+i}.{j}.1")
        for i, site in enumerate(SITES) for j in (10, 20, 30)}
SDN_PROBES = {"A-B": ("a", "198.18.41.12", True),
              "B-A": ("b", "198.18.41.11", True),
              "A-C": ("a", "198.18.41.13", False),
              "C-A": ("c", "198.18.41.11", False)}


def expected_peers(site):
    """Relacionamos interfaz y dirección vecina con su router esperado."""
    result = {}
    for _, (branch, interface, hq_ip, branch_ip) in WAN.items():
        if site == "HQ":
            result[interface] = (ROUTER_IDS[branch], branch_ip)
        elif site == branch:
            result[interface] = (ROUTER_IDS["HQ"], hq_ip)
    return result


def parse_neighbors(site, output):
    """Aceptamos una tabla FRR reconocida; un formato inválido no prueba caída."""
    expected = expected_peers(site)
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    header = [i for i, line in enumerate(lines)
              if line.startswith("Neighbor ID") and "State" in line and "Interface" in line]
    if len(header) != 1:
        raise ValueError("OSPF_HEADER_UNRECOGNIZED")
    result = dict.fromkeys(expected, False)
    seen = set()
    for line in lines[header[0]+1:]:
        # FRR puede incluir Up Time además de Dead Time; fijamos identidad y extremos, no las columnas de tiempo.
        parts = line.split()
        if len(parts) < 6 or not parts[1].isdigit():
            raise ValueError("OSPF_ROW_UNRECOGNIZED")
        rid, _, state = parts[:3]
        matches = [(parts[i-1], value) for i, value in enumerate(parts[3:], 3)
                   if value.split(":", 1)[0] in expected]
        if len(matches) != 1:
            raise ValueError("OSPF_INTERFACE_UNRECOGNIZED")
        address, raw_interface = matches[0]
        interface = raw_interface.split(":", 1)[0]
        if interface not in expected or interface in seen or expected[interface] != (rid, address):
            raise ValueError("OSPF_IDENTITY_MISMATCH")
        if not re.fullmatch(r"(?:Full|Down|Init|Attempt|2-Way|ExStart|Exchange|Loading)/\S+", state, re.I):
            raise ValueError("OSPF_STATE_UNRECOGNIZED")
        seen.add(interface)
        result[interface] = state.split("/", 1)[0].lower() == "full"
    return result


def ping_result(code, output):
    """Diferenciamos respuesta, pérdida medida y ejecución inválida."""
    rows = re.findall(r"(\d+) packets transmitted, (\d+) (?:packets )?received", output)
    if len(rows) != 1:
        return None
    tx, rx = map(int, rows[0])
    if tx != 2 or not 0 <= rx <= tx:
        return None
    if code == 0 and rx > 0:
        return {"sent": tx, "received": rx, "loss_pct": (tx-rx)*100/tx}
    if code == 1 and rx == 0:
        return {"sent": tx, "received": rx, "loss_pct": 100.0}
    return None


def sample_state(value, allowed=True):
    """Una pérdida parcial degrada; un silencio esperado no prueba una ACL por sí solo."""
    if value is None:
        return "UNKNOWN"
    if allowed:
        return {0: "FAULT", 1: "DEGRADED", 2: "NORMAL"}[value["received"]]
    return "FAULT" if value["received"] else "NORMAL"


def link_state(a, b):
    """Solo dos vecinos Full acreditan una adyacencia bilateral."""
    if a is False or b is False:
        return "FAULT"
    if a is True and b is True:
        return "NORMAL"
    return "UNKNOWN"


def branch_state(primary, backup):
    """No declaramos una sede caída a partir de un solo enlace."""
    if primary == backup == "NORMAL":
        return "NORMAL"
    if primary == backup == "FAULT":
        return "FAULT"
    if "NORMAL" in (primary, backup) and "FAULT" in (primary, backup):
        return "DEGRADED"
    return "UNKNOWN"


def summarize(values):
    """El fallo observado prevalece; la evidencia incompleta nunca se vuelve normal."""
    states = tuple(values)
    if not states or any(x not in ("NORMAL", "DEGRADED", "FAULT", "UNKNOWN") for x in states):
        return "UNKNOWN"
    for state in ("FAULT", "DEGRADED", "UNKNOWN"):
        if state in states:
            return state
    return "NORMAL"


def fresh(stamp, now, ttl=60):
    """Rechazamos marcas ausentes, futuras y vencidas al consumir el corte."""
    try:
        instant = datetime.fromisoformat(stamp)
        if instant.tzinfo is None or now.tzinfo is None:
            return False
        return 0 <= (now.astimezone(timezone.utc)-instant.astimezone(timezone.utc)).total_seconds() <= ttl
    except (ValueError, TypeError, AttributeError, OverflowError):
        return False
