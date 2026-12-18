"""Verificamos los perfiles de aprovisionamiento sin ejecutar desplegadores."""

from pathlib import Path
import runpy
import unittest

ROOT = Path(__file__).resolve().parents[1]

SELECT = runpy.run_path(
    str(ROOT / "scripts/s08/perfil_prometheus.py")
)["config_for_profile"]


# Verificamos la selección de configuraciones histórica y limpia, el rechazo de perfiles desconocidos y la retención prevista de Prometheus.
class ProvisionProfileTests(unittest.TestCase):
    def test_historical_profile(self):
        self.assertEqual(
            SELECT("historico", "/home/example"),
            Path(
                "/home/example/netlab360-bootstrap/s06/"
                "recuperacion-prometheus-20261122_232957/"
                "prometheus-runtime.yml"
            ),
        )

    def test_clean_profile(self):
        self.assertEqual(
            SELECT("limpio", "/home/example"),
            Path(
                "/home/example/netlab360-bootstrap/"
                "prometheus/s04/prometheus-runtime.yml"
            ),
        )

    def test_unknown_profile_rejected(self):
        for value in ("", "otro", "../config"):
            with self.assertRaises(ValueError):
                SELECT(value, "/home/example")

    def test_retention_contract(self):
        unit = (
            ROOT / "operacion/plantillas/"
            "netlab360-s04-prometheus.service"
        ).read_text(encoding="utf-8")

        self.assertIn("--storage.tsdb.retention.time=180d", unit)
        self.assertNotIn("--storage.tsdb.retention.time=1d ", unit)


if __name__ == "__main__":
    unittest.main()
