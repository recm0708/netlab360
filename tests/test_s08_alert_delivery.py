"""Pruebas del historial de notificaciones y configuración autorizada."""
from pathlib import Path
import runpy
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
R = runpy.run_path(str(ROOT / "scripts/s08/recibir_alertas.py"))


def alert(name="NETLAB360S08ProbeFailed", phase="s08", status="firing"):
    labels = {"alertname": name, "phase": phase, "probe_id": "hq-s1-icmp",
              "laboratory": "netlab360-lab"}
    return {"labels": labels, "status": status, "startsAt": "2026-01-01T00:00:00Z",
            "endsAt": "2026-01-01T00:01:00Z"}


def payload(*rows):
    return {"version": "4", "receiver": "netlab360-local", "truncatedAlerts": 0,
            "status": "firing", "alerts": list(rows)}


# Contrastamos el contrato de entrega de alertas y el descubrimiento del destino permitido.
class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "history.sqlite3"
        R["initialize"](self.path)

    def test_deduplicate_and_resolve(self):
        self.assertEqual(R["record"](self.path, payload(alert())), 1)
        self.assertEqual(R["record"](self.path, payload(alert())), 0)
        self.assertEqual(R["record"](self.path, payload(alert(status="resolved"))), 1)
        history = R["inspect"](self.path, "operational")
        self.assertEqual(history["total"], 2)
        self.assertEqual({r["status"] for r in history["records"]}, {"firing", "resolved"})
        self.assertEqual(len({r["fingerprint"] for r in history["records"]}), 1)

    def test_synthetic_separate(self):
        row = alert("NETLAB360S08Validation", "validation")
        row["labels"].update(synthetic="true", run_id="1234567890abcdef")
        R["record"](self.path, payload(row))
        self.assertEqual(R["inspect"](self.path, "operational")["total"], 0)
        self.assertEqual(R["inspect"](self.path, "validation")["total"], 1)

    def test_reject_unknown_and_atomic(self):
        with self.assertRaises(ValueError):
            R["record"](self.path, payload(alert(), alert("Unapproved")))
        self.assertEqual(R["inspect"](self.path, "operational")["total"], 0)

    def test_reject_truncated(self):
        data = payload(alert())
        data["truncatedAlerts"] = 1
        with self.assertRaises(ValueError):
            R["record"](self.path, data)

    def test_resolved_without_firing_does_not_invent(self):
        R["record"](self.path, payload(alert(status="resolved")))
        result = R["inspect"](self.path, "operational")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["records"][0]["status"], "resolved")

    def test_router_delivery_and_resolution(self):
        """Conservamos activación, resolución y rechazo de identidad cruzada en SQLite temporal."""
        labels={'alertname':'NETLAB360S04RouterStopped','phase':'s04','laboratory':'netlab360-lab','router':'R-S2','site':'S2','severity':'critical'}
        row=alert();row['labels']=labels
        self.assertEqual(R['record'](self.path,payload(row)),1)
        self.assertEqual(R['record'](self.path,payload(dict(row,status='resolved'))),1)
        with self.assertRaises(ValueError):
            R['record'](self.path,payload(dict(row,labels={**labels,'site':'HQ'})))
        self.assertEqual(R['inspect'](self.path,'operational')['total'],2)

    def test_backend_delivery_scope(self):
        """Verificamos recepción, resolución y rechazo de destino cruzado en base temporal."""
        labels={'alertname':'NETLAB360S08BackendUnreachable','phase':'s08','laboratory':'netlab360-lab','job':'netlab360-s08-backends','origin':'S2','module':'backend_hq','probe_id':'s2-backend-hq','backend':'BACKEND_HQ','site':'HQ','severity':'warning'}
        row=alert();row['labels']=labels
        self.assertEqual(R['record'](self.path,payload(row)),1)
        self.assertEqual(R['record'](self.path,payload(dict(row,status='resolved'))),1)
        with self.assertRaises(ValueError):
            R['record'](self.path,payload(dict(row,labels={**labels,'backend':'BACKEND_S1'})))
        self.assertEqual(R['inspect'](self.path,'operational')['total'],2)

    def test_s04_accepted(self):
        row = alert("NETLAB360S04WANAdminDown", "s04")
        row["labels"] = {"alertname": "NETLAB360S04WANAdminDown", "phase": "s04",
                         "site": "HQ", "interface": "s1p", "severity": "warning"}
        self.assertEqual(R["record"](self.path, payload(row)), 1)


class ConfigTests(unittest.TestCase):
    def test_render_preserves_rules(self):
        path = ROOT / "scripts/s08/desplegar_alertas.py"
        # Cargar en un intérprete separado para no mezclar módulos api.
        import subprocess
        import sys
        code = """
import runpy, sys
from pathlib import Path
m = runpy.run_path(sys.argv[1])
original = "rule_files:\\n  - s04.yml\\n  - s08.yml\\nscrape_configs: []\\n"
final = m["render"](original, Path("/private/secret"))
assert final.startswith(original)
assert "127.0.0.1:9093" in final
assert "password_file: /private/secret" in final
temporary = m["render"](original, Path("/private/secret"), Path("/tmp/test.yml"))
assert "  - /tmp/test.yml" in temporary
assert "  - /tmp/test.yml" not in final
rule = m["validation_rule"]("1234567890abcdef", 1000)
assert 'synthetic: "true"' in rule
assert "for: 10s" in rule
assert "vector(time()) < 1000" in rule
try:
    m["render"](final, Path("/private/secret"))
except ValueError:
    pass
else:
    raise AssertionError("Duplicate alerting accepted")
"""
        subprocess.run([sys.executable, "-I", "-B", "-c", code, str(path)],
                       check=True, timeout=10)

    # Comprobamos el descubrimiento de destinos por el procedimiento de despliegue de alertas.
    def test_destination_discovery(self):
        path = ROOT / "scripts/s08/desplegar_alertas.py"
        import subprocess
        import sys
        code = """
import runpy, sys
m = runpy.run_path(sys.argv[1])
ready = m["destination_ready"]
for rows, expected in (
    ([], False),
    ([{"url": "http://127.0.0.1:9093/api/v2/alerts"}], True),
    ([{"url": "http://127.0.0.1:9999/api/v2/alerts"}], False),
    ([{"url": "http://127.0.0.1:9093/api/v2/alerts"}] * 2, False),
):
    ready.__globals__["query"] = lambda path: {"activeAlertmanagers": rows}
    assert ready() is expected
"""
        subprocess.run([sys.executable, "-I", "-B", "-c", code, str(path)],
                       check=True, timeout=10)


if __name__ == "__main__":
    unittest.main()
