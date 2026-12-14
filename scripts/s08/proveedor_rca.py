"""Adquisición y cálculo RCA sin privilegios de intervención."""

from __future__ import annotations

from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]

# Directorios propios y fijos de la instalación.
sys.path.insert(0, str(ROOT / "scripts/s07"))
sys.path.insert(0, str(ROOT / "scripts/s08"))

import adquisicion_integrada as acquisition
import adaptador_frr as frr
import adaptador_prometheus as prom
import adaptadores_noc as noc

from contrato_eventos import normalize_batch
from contrato_rca import MAX_BYTES, build, canonical, decode


def assemble(
    started, ended, elapsed, frr_records,
    graph, inference, prometheus
):
    """Normalizar las cuatro fuentes sin alterar sus fechas originales."""

    if set(frr_records) != set(frr.SITES):
        raise ValueError("FRR_INVENTORY_INVALID")

    events = [
        event
        for site in frr.SITES
        for event in frr.project_site(site, frr_records[site])
    ]

    raw = {"FRR_S02": frr_records}
    sources = {"FRR_S02": "LOCAL_READ"}

    # Cada proveedor aporta su observación original, estado de transporte y eventos proyectados; así se conserva la procedencia para correlación.
    for source, observation, projector in (
        ("NOC_S05", graph, noc.graph_events),
        ("IA_S06", inference, noc.ia_events),
        ("PROMETHEUS_S04", prometheus, prom.project),
    ):
        payload, received, transport = observation

        raw[source] = {
            "payload": payload,
            "received_at_utc": received,
            "transport": transport,
        }

        sources[source] = transport
        events.extend(projector(payload, received))

    batch = normalize_batch(events)
    batch.update(mode="READ_ONLY", sources=sources)

    window = acquisition.evaluate_window(
        batch, started, ended, elapsed
    )

    return build({
        "raw": raw,
        "batch": batch,
        "window": window,
    })


def collect(request):
    """Leer únicamente NOC y Prometheus; recibir FRR e IA del supervisor."""

    if set(request) != {
        "started_at_utc", "started_monotonic",
        "frr_records", "inference",
    }:
        raise ValueError("RCA_WORKER_REQUEST_INVALID")

    stamp = request["started_monotonic"]

    if (
        type(stamp) not in (int, float)
        or not 0 <= time.monotonic() - stamp <= 30
    ):
        raise ValueError("RCA_WORKER_WINDOW_INVALID")

    graph = noc.read_source("NOC_S05")
    prometheus = prom.read_prometheus()

    ended = acquisition.now()
    elapsed = time.monotonic() - stamp

    return assemble(
        started=request["started_at_utc"],
        ended=ended,
        elapsed=elapsed,
        frr_records=request["frr_records"],
        graph=graph,
        inference=request["inference"],
        prometheus=prometheus,
    )


def main():
    """Canal fijo de entrada y salida, sin parámetros de comandos."""
    if len(sys.argv) != 1:
        raise ValueError("RCA_WORKER_ARGUMENTS_INVALID")

    request = decode(sys.stdin.buffer.read(MAX_BYTES + 1))
    result = collect(request)
    raw = canonical(result)

    if not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("RCA_WORKER_OUTPUT_INVALID")

    sys.stdout.buffer.write(raw)


if __name__ == "__main__":
    main()
