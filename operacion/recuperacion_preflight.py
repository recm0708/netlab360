"""Clasifica escenarios de recuperación sin modificar recursos.

La clasificación no autoriza acciones de red ni sustituye
la validación funcional posterior a la recuperación.
"""

# Rechazamos gestión o identidades incompatibles y recursos ajenos; solo un boot nuevo con contenedores detenidos y sin namespaces es candidato frío.
def classify(expected, observed):

    if not observed["management_ok"]:
        return "GESTION_INCOMPATIBLE"

    actual = observed["containers"]

    if set(actual) != set(expected["containers"]):
        return "CONTENEDORES_INCOMPATIBLES"

    for name, identity in expected["containers"].items():

        if any(
            actual[name][field] != identity[field]
            for field in ("id", "image")
        ):
            return "IDENTIDAD_INCOMPATIBLE"

    namespaces = set(observed["namespaces"])
    required = set(expected["namespaces"])

    if namespaces - required:
        return "NAMESPACES_AJENOS"

    ovs = observed["ovs"]

    if set(ovs) - {expected["ovs_bridge"]}:
        return "OVS_AJENO"

    bridge = ovs.get(expected["ovs_bridge"])

    expected_ports = set(expected["ovs_ports"])

    if bridge is not None:

        if bridge["owner"] != expected["ovs_owner"]:
            return "OVS_PROPIEDAD_INCOMPATIBLE"

        if set(bridge["ports"]) - expected_ports:
            return "OVS_PUERTOS_AJENOS"

    running = {
        name for name, item in actual.items()
        if item["running"]
    }

    if (
        running == set(actual)
        and namespaces == required
        and bridge is not None
        and set(bridge["ports"]) == expected_ports
    ):
        return "ACTIVA_REQUIERE_VALIDACION_FUNCIONAL"

    if not running and not namespaces:

        if observed["boot_id"] == expected["boot_id"]:
            return "DETENCION_MISMO_ARRANQUE"

        return "ARRANQUE_FRIO_CANDIDATO"

    return "ESTADO_PARCIAL_REQUIERE_REVISION"
