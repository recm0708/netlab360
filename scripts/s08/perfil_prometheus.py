"""Seleccionamos exclusivamente perfiles de configuración reconocidos."""

from pathlib import Path


def config_for_profile(profile, home):
    """Resolvemos rutas fijas sin descubrir ni sustituir configuraciones ajenas."""
    base = Path(home) / "netlab360-bootstrap"

    if profile == "historico":
        return (
            base / "s06"
            / "recuperacion-prometheus-20261122_232957"
            / "prometheus-runtime.yml"
        )

    if profile == "limpio":
        return base / "prometheus/s04/prometheus-runtime.yml"

    raise ValueError("PROMETHEUS_PROFILE_INVALID")
