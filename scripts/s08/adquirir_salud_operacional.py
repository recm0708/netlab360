#!/usr/bin/env python3
"""Piloto de adquisición de alcance fijo, ejecutado por el operador autorizado."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "servicios/consola-s08/api"))
import network_health as H

PIN = "/var/lib/netlab360/s07-preflight/router-pin.json"


def run(*args):
    """No usamos shell ni argumentos procedentes de peticiones HTTP."""
    # La modalidad root solo se utiliza desde la copia administrativa; el piloto conserva sudo.
    if os.geteuid() == 0:
        if ROOT != Path("/opt/netlab360-s08-health"):
            raise RuntimeError("PROTECTED_EXECUTION_REQUIRED")
        command = list(args)
    else:
        command = ["sudo", "-n", *args]
    return subprocess.run(command, capture_output=True, text=True, timeout=12, check=False)


def read(*args):
    p = run(*args)
    if p.returncode != 0 or len(p.stdout) > 262144:
        raise RuntimeError("READ_UNAVAILABLE")
    return p.stdout.strip()


def safe(operation):
    """Un error de adquisición se representa como ausencia de información."""
    try:
        return operation()
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, subprocess.SubprocessError):
        return None


def now():
    return datetime.now(timezone.utc).isoformat()


def identities():
    """Exigimos el pin existente; no reinscribimos contenedores ni cambiamos permisos."""
    if read("/usr/bin/stat", "-c", "%U:%G %a %F", "--", PIN) != "root:root 600 regular file":
        raise RuntimeError("PIN_PERMISSIONS")
    if read("/usr/bin/realpath", "-e", "--", PIN) != PIN:
        raise RuntimeError("PIN_PATH")
    pin = json.loads(read("/usr/bin/cat", PIN))
    if pin.get("schema") != "NETLAB360_S07_ROUTER_PIN_V1" or set(pin["ids"]) != set(H.SITES):
        raise RuntimeError("PIN_SCHEMA")
    result = {}
    for site in H.SITES:
        expected = pin["ids"][site]
        if not isinstance(expected, str) or not re.fullmatch(r"[a-f0-9]{64}", expected):
            raise RuntimeError("PIN_ID")
        name = "nl360-s02-r-" + site.lower()
        def inspect():
            row, = json.loads(read("/usr/bin/docker", "inspect", "--type", "container", name))
            if (row["Id"] != expected or row["Name"] != "/"+name or
                    row["HostConfig"]["NetworkMode"] != "none" or
                    type(row["State"]["Running"]) is not bool):
                raise RuntimeError("ROUTER_IDENTITY")
            return row["State"]["Running"]
        result[site] = safe(inspect)
    return result


def measure(namespace, target):
    """Dos paquetes espaciados 200 ms, con espera acotada y sin cambios de configuración."""
    p = run("/usr/sbin/ip", "netns", "exec", namespace, "/usr/bin/ping",
            "-n", "-c", "2", "-i", "0.2", "-W", "1", target)
    return H.ping_result(p.returncode, p.stdout)


# La adquisición contrasta routers, adyacencias, enlaces, VLAN y SDN mediante observaciones del laboratorio; no infiere un estado global sin datos suficientes.
def collect():
    started = now()
    routers = identities()
    ospf = {}
    for site, running in routers.items():
        if running is True:
            def observe():
                return H.parse_neighbors(site, read("/usr/bin/docker", "exec",
                    "nl360-s02-r-"+site.lower(), "vtysh", "-c", "show ip ospf neighbor"))
            ospf[site] = safe(observe)
        elif running is False:
            ospf[site] = dict.fromkeys(H.expected_peers(site), False)
        else:
            ospf[site] = None
    # Cada par corresponde a los dos extremos esperados del mismo enlace.
    wan = {}
    for key, (site, interface, _, _) in H.WAN.items():
        a = (ospf["HQ"] or {}).get(interface)
        b = (ospf[site] or {}).get(interface)
        wan[key] = {"hq_full": a, "branch_full": b, "state": H.link_state(a,b)}
    vlans = {}
    def vlan_probe(item):
        vid, (site, gateway) = item
        result = safe(lambda: measure(f"nl360-s02-h-{site.lower()}-{vid}", gateway)) if routers[site] is not None else None
        return vid, {"site": site, "state": H.sample_state(result), "measurement": result}
    # Limitamos concurrencia y el conjunto de destinos al catálogo local.
    with ThreadPoolExecutor(max_workers=3) as pool:
        vlans.update(pool.map(vlan_probe, H.VLAN.items()))
    sdn = {"ownership_verified": False, "ports": {}, "probes": {}, "controller_connected": None, "state": "UNKNOWN"}
    owner = safe(lambda: read("/usr/bin/ovs-vsctl", "--timeout=5", "get", "Bridge", "br-s05-sdn", "external_ids:netlab360-owner"))
    if owner is not None and owner.strip('"') == "NETLAB360_S05_SDN_V1":
        sdn["ownership_verified"] = True
        # Consultamos solo el controlador asociado al bridge de propiedad verificada.
        def controller():
            value = read("/usr/bin/ovs-vsctl", "--timeout=5", "get", "Bridge", "br-s05-sdn", "controller")
            match = re.fullmatch(r"([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})", value.removeprefix("[").removesuffix("]"))
            if not match:
                raise ValueError("SDN_CONTROLLER_INVENTORY")
            connected = read("/usr/bin/ovs-vsctl", "--timeout=5", "get", "Controller", match[1], "is_connected")
            if connected not in ("true", "false"):
                raise ValueError("SDN_CONTROLLER_VALUE")
            return connected == "true"
        sdn["controller_connected"] = safe(controller)
        for site, number in zip("abc", (1,2,3)):
            port = safe(lambda: read("/usr/bin/ovs-vsctl", "--timeout=5", "get", "Interface", "sdn"+site+"0", "ofport"))
            sdn["ports"][site] = None if port is None else port == str(number)
        # Las rutas fijas no comparten procesos ping; limitamos a dos pruebas simultáneas.
        def sdn_probe(item):
            key, (site, target, allowed) = item
            result = safe(lambda: measure("nl360-s05-sdn-"+site, target))
            return key, {"expected_reachability": allowed,
                "measurement": result, "state": H.sample_state(result, allowed)}
        with ThreadPoolExecutor(max_workers=2) as pool:
            sdn["probes"].update(pool.map(sdn_probe, H.SDN_PROBES.items()))
        connected = sdn["controller_connected"]
        sdn["state"] = H.summarize(["NORMAL" if connected is True else "FAULT" if connected is False else "UNKNOWN", H.summarize(["NORMAL" if p is True else "FAULT" if p is False else "UNKNOWN" for p in sdn["ports"].values()]),
            *[p["state"] for p in sdn["probes"].values()]])
        # Los resultados negativos se acotan a las rutas medidas; no acreditan por sí solos todas las ACL.
    branches = {site: H.branch_state(wan["HQ-"+site+"-P"]["state"], wan["HQ-"+site+"-B"]["state"]) for site in ("S1", "S2")}
    return {"schema": "NETLAB360_NETWORK_HEALTH_PILOT_V1", "started_at_utc": started,
        "observed_at_utc": now(), "routers": routers, "ospf": ospf, "wan": wan,
        "vlans": vlans, "sdn": sdn, "wan_redundancy": branches,
        "scope": "PILOT_ADJACENCY_GATEWAY_SDN_PATHS", "global_state": "UNKNOWN",
        "network_mutations_authorized": False}


def main():
    """El piloto exige un operador y no se instala como servicio root."""
    if os.geteuid() == 0 or len(sys.argv) != 1:
        raise SystemExit("OPERATOR_REQUIRED")
    print(json.dumps(collect(), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
