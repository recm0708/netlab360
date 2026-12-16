"""Preparamos definiciones persistentes desde unidades efectivas.

Este módulo no instala unidades, no inicia servicios y no
modifica la configuración de systemd.
"""

from pathlib import Path
import re

NONPERSISTENT = (
    "netlab360-s04-prometheus.service",
    "netlab360-s08-alert-am.service",
    "netlab360-s08-alert-read.socket",
    "netlab360-s08-alert-receiver.service",
    "netlab360-s08-grafana.service",
    "netlab360-s08-observe-bb-hq.service",
    "netlab360-s08-observe-bb-s2.service",
    "netlab360-s08-observe-gateway.service",
    "netlab360-s08-observe-relay-hq.service",
    "netlab360-s08-observe-relay-s2.service",
)

TEMPLATE = "netlab360-s08-alert-read@.service"

# Convertimos definiciones transitorias permitidas en persistentes, retirando solo el indicador Transient y comprobando su sección operativa.
def persistent_definition(name, text):

    if name not in {*NONPERSISTENT, TEMPLATE}:
        raise ValueError("UNIT_NOT_ALLOWED")

    section = None
    result = []

    # Conservamos las directivas originales y retiramos exclusivamente el
    # indicador de unidad transitoria dentro de su sección.
    for line in text.splitlines():

        value = line.strip()

        if value.startswith("[") and value.endswith("]"):
            section = value

        # Eliminamos únicamente el indicador interno de
        # creación transitoria; no alteramos el confinamiento.
        if (
            section == "[Unit]"
            and value == "Transient=yes"
        ):
            continue

        result.append(line)

    output = "\n".join(result) + "\n"

    if name.endswith(".service"):

        if "[Service]" not in output:
            raise ValueError("SERVICE_SECTION_MISSING")

        if not re.search(
            r"^ExecStart=.+", output, re.MULTILINE
        ):
            raise ValueError("EXECSTART_MISSING")

    if name.endswith(".socket"):

        if "[Socket]" not in output:
            raise ValueError("SOCKET_SECTION_MISSING")

        if not re.search(
            r"^ListenStream=.+", output, re.MULTILINE
        ):
            raise ValueError("SOCKET_ADDRESS_MISSING")

    return output

# Creamos una copia exclusiva de la definición preparada; rechazamos fuentes simbólicas y no sustituimos un destino existente.
def prepare(name, source, destination):

    source = Path(source)
    destination = Path(destination)

    if not source.is_file() or source.is_symlink():
        raise ValueError("SOURCE_UNIT_INVALID")

    output = persistent_definition(
        name, source.read_text(encoding="utf-8")
    )

    with destination.open("x", encoding="utf-8") as handle:
        handle.write(output)

    destination.chmod(0o600)
