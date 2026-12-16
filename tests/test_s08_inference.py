"""Pruebas de inferencia exploratoria y abstención sin ejecutar modelos."""
from datetime import datetime, timedelta
import importlib.util
from pathlib import Path
import os
import json
import stat
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
package = ROOT / "servicios/consola-s08/api"
spec = importlib.util.spec_from_file_location(
    "netlab360_s08_inference", package / "__init__.py", submodule_search_locations=[str(package)])
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
from netlab360_s08_inference import inference_reader as m, contracts

NOW = "2026-01-01T00:00:10+00:00"
STAMP = "2026-01-01T00:00:05+00:00"


def fixture():
    return {"schema":"NETLAB360_S06_047_NOC_AI_ADAPTER_V1",
            "mode":"READ_ONLY_EXPLORATORY","network_mutations_authorized":False,
            "production_deployment_authorized":False,"graph_s05_independent":True,
            "routes":{route:{"route":route,"available":True,"ground_truth":"UNKNOWN",
                             "network_mutations_authorized":False,
                             "production_deployment_authorized":False,
                             "methods":{method:"NORMAL" for method in m.adapter.METHODS},
                             "consensus":"NORMAL","state":"NORMAL",
                             "reason":"BASELINE_AND_UNANIMOUS_NORMAL_SCOPED",
                             "rtt_avg_ms":1.25,"loss_pct":0,"observed_at_utc":STAMP}
                      for route in ("HQ_A_S1","HQ_A_S2")}}


# Validamos la proyección de inferencia exploratoria, su alcance de solo lectura y el tratamiento de instantáneas inválidas.
class InferenceTests(unittest.TestCase):
    def test_scope(self):
        rows = m.project(fixture(),NOW,"OK")
        self.assertEqual(len(rows),2)
        self.assertTrue(all(r["kind"]=="INFERENCE" and r["quality"]=="VALID" for r in rows))
        self.assertTrue(all(r["details"]["ground_truth"]=="UNKNOWN" for r in rows))
        self.assertTrue(all(r["state"]=="NORMAL" and r["network_mutations_authorized"] is False for r in rows))

    def test_degradation_is_unconfirmed(self):
        p = fixture()
        for row in p["routes"].values():
            row.update(methods={method:"DEGRADED" for method in m.adapter.METHODS},
                       consensus="DEGRADED",state="UNKNOWN",reason="DEGRADATION_INDICATION_UNCONFIRMED")
        rows = m.project(p,NOW,"OK")
        self.assertTrue(all(r["state"]=="UNKNOWN" and r["details"]["consensus"]=="DEGRADED" for r in rows))

    def test_disagreement(self):
        p = fixture()
        row = p["routes"]["HQ_A_S1"]
        row["methods"]["P95_RTT"]="DEGRADED"
        row.update(consensus="UNKNOWN",state="UNKNOWN",reason="MODEL_DISAGREEMENT")
        rows = m.project(p,NOW,"OK")
        self.assertEqual((rows[0]["quality"],rows[0]["state"]),("VALID","UNKNOWN"))

    def test_absence(self):
        p = fixture()
        p["routes"]={}
        for payload, transport in ((p,"OK"),(None,"UNAVAILABLE")):
            rows = m.project(payload,NOW,transport)
            self.assertTrue(all(r["quality"]=="MISSING" and r["details"]=={} for r in rows))

    def test_authorization_rejected(self):
        p = fixture()
        p["network_mutations_authorized"]=True
        self.assertTrue(all(r["quality"]=="INVALID" for r in m.project(p,NOW,"OK")))

    def test_stale_future(self):
        p = fixture()
        p["routes"]["HQ_A_S1"]["observed_at_utc"]=(datetime.fromisoformat(NOW)-timedelta(seconds=31)).isoformat()
        p["routes"]["HQ_A_S2"]["observed_at_utc"]=(datetime.fromisoformat(NOW)+timedelta(seconds=1)).isoformat()
        rows = m.project(p,NOW,"OK")
        self.assertEqual([r["quality"] for r in rows],["STALE","FUTURE"])
        self.assertTrue(all(r["details"]=={} and r["state"]=="UNKNOWN" for r in rows))

    def test_contract_never_confirms_degradation(self):
        for state in ("DEGRADED","FAULT","RECOVERY"):
            row=contracts.source_metadata(source="IA_S06",transport="OK",
                observed_at_utc=STAMP,received_at_utc=NOW,state=state)
            self.assertEqual(row["state"],"UNKNOWN")

    def test_fixed_snapshot(self):
        with patch.object(m,"fetch_snapshot",return_value=(fixture(),NOW,"OK")) as fetch:
            with patch.object(m.readers,"_fetch_fixed") as http:
                self.assertEqual(len(m.collect()),2)
                fetch.assert_called_once_with()
                http.assert_not_called()

    def test_snapshot_metadata(self):
        folder = SimpleNamespace(st_uid=0,st_mode=stat.S_IFDIR|0o750)
        file = SimpleNamespace(st_uid=0,st_gid=42,st_nlink=1,
                               st_mode=stat.S_IFREG|0o640,st_size=100)
        m._check_directory(folder)
        m._check_file(file,42)
        for key,value in (("st_uid",1),("st_gid",43),("st_nlink",2),
                          ("st_mode",stat.S_IFREG|0o660),("st_size",m.MAX_BYTES+1)):
            bad = SimpleNamespace(**{**vars(file),key:value})
            with self.assertRaises(ValueError):
                m._check_file(bad,42)
        for mode in (stat.S_IFDIR|0o770,stat.S_IFLNK|0o750):
            with self.assertRaises(ValueError):
                m._check_directory(SimpleNamespace(st_uid=0,st_mode=mode))

    # Contrastamos la lectura del corte de inferencia y el rechazo de archivos
    # ambiguos o enlaces simbólicos.
    def test_snapshot_read_and_link_rejection(self):
        # Ejercitamos la apertura de archivos en un directorio aislado; los
        # permisos de propietario se contrastan en pruebas independientes.
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            payload = {**fixture(),"source":m.SOURCE}
            file = directory / m.FILENAME
            file.write_text(json.dumps(payload),encoding="utf-8")
            # Los metadatos de propietario root se prueban por separado;
            # aquí se ejercita la apertura real sin requerir privilegios.
            with patch.object(m,"DIRECTORY",directory), patch.object(m,"_check_directory"), patch.object(m,"_check_file"):
                self.assertEqual(m._read_snapshot(),payload)
                file.write_text('{"source":1,"source":2}',encoding="utf-8")
                self.assertEqual(m.fetch_snapshot()[2],"INVALID")
                file.unlink()
                self.assertEqual(m.fetch_snapshot()[2],"NOT_STARTED")
                target = directory / "target.json"
                target.write_text(json.dumps(payload),encoding="utf-8")
                file.symlink_to(target)
                self.assertEqual(m.fetch_snapshot()[2],"INVALID")

    # Construimos observaciones sintéticas por ruta para comprobar el contrato del productor.
    def test_internal_producer_contract(self):
        spec = importlib.util.spec_from_file_location(
            "s08_preparar_inferencia", ROOT / "scripts/s08/preparar_inferencia.py")
        producer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(producer)
        raw = {}
        # Construimos respuestas de inferencia exploratoria con límites
        # explícitos de generalización y autorización operacional.
        for route in producer.ROUTES:
            raw[route] = {"schema":"NETLAB360_S06_046_FRESH_INFERENCE_V1",
                          "mode":"FRESH_READONLY_EXPLORATORY","route":route,
                          "observed_at_utc":STAMP,"fresh_telemetry_verified":True,
                          "ground_truth_label":"UNKNOWN",
                          "network_mutations_authorized":False,
                          "production_deployment_authorized":False,
                          "new_independent_validation":False,
                          "model_generalization_demonstrated":False,
                          "features":{"rtt_avg_ms":0.123456,"rtt_p95_ms":0.2,
                                      "rtt_mdev_ms":0.01,"loss_pct":0},
                          "predictions":{method:"NORMAL" for method in producer.METHODS},
                          "binary_consensus":"NORMAL","operational_state":"NORMAL",
                          "reason":producer.REASONS["NORMAL"],
                          "explanation":{"source":"NETLAB360_REAL_HQ_TO_S1_S2",
                                         "target":"nl360-s02-h-hq-120/eth0",
                                         "scope":"HQ_CLIENT_EGRESS_NETWORK_STATE",
                                         "confidence_calibrated":False,
                                         "model_generalization_demonstrated":False}}
        raw["HQ_A_S1"]["predictions"]["P95_RTT"] = "DEGRADED"
        raw["HQ_A_S1"].update(binary_consensus="UNKNOWN",operational_state="UNKNOWN",
                             reason=producer.REASONS["UNKNOWN"])
        batch = producer.build_snapshot(raw,STAMP,now=datetime.fromisoformat(NOW))
        rows = m.project(batch,NOW,"OK")
        self.assertEqual([r["state"] for r in rows],["UNKNOWN","NORMAL"])
        self.assertTrue(all(r["quality"]=="VALID" for r in rows))
        self.assertEqual(rows[0]["details"]["rtt_avg_ms"],0.123456)
        with self.assertRaises(ValueError):
            producer.build_snapshot(raw,STAMP,now=datetime.fromisoformat(STAMP)+timedelta(seconds=31))
        raw["HQ_A_S1"]["operational_state"] = "NORMAL"
        with self.assertRaises(ValueError):
            producer.build_snapshot(raw,STAMP,now=datetime.fromisoformat(NOW))
        raw["HQ_A_S1"]["operational_state"] = "UNKNOWN"
        raw["HQ_A_S2"]["network_mutations_authorized"] = True
        with self.assertRaises(ValueError):
            producer.build_snapshot(raw,STAMP,now=datetime.fromisoformat(NOW))

    # Comprobamos la publicación válida y rechazamos estados, métricas y fechas inconsistentes.
    def test_publisher_contract(self):
        spec = importlib.util.spec_from_file_location(
            "s08_publicar_inferencia", ROOT / "scripts/s08/publicar_inferencia.py")
        publisher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(publisher)
        payload = {**fixture(),"source":m.SOURCE}
        self.assertEqual(publisher.validate(json.dumps(payload).encode(),
                                             now=datetime.fromisoformat(NOW)),payload)
        for key, value in (("consensus","DEGRADED"),("state","UNKNOWN"),
                           ("loss_pct",1),("rtt_avg_ms",float("inf")),
                           ("observed_at_utc","2025-01-01T00:00:00+00:00")):
            bad = {**fixture(),"source":m.SOURCE}
            bad["routes"]["HQ_A_S1"][key] = value
            with self.assertRaises(ValueError):
                publisher.validate(json.dumps(bad).encode(),now=datetime.fromisoformat(NOW))
        with self.assertRaises(ValueError):
            publisher.validate(b'{"source":1,"source":2}',now=datetime.fromisoformat(NOW))
        with self.assertRaises(ValueError):
            publisher.validate(b" "*32769,now=datetime.fromisoformat(NOW))

    # Contrastamos permisos acotados y unidades de inferencia, sin permitir cambios de qdisc.
    def test_periodic_service_policy(self):
        directory = ROOT / "servicios/consola-s08/systemd"
        policy = (directory / "inference.sudoers").read_text()
        self.assertIn("NOPASSWD:NOSETENV:",policy)
        self.assertNotIn("*",policy)
        self.assertNotIn("netlab360-s08-api ALL",policy)
        self.assertEqual(policy.count("ping -n -c 3"),2)
        self.assertIn("s06-hq-controlador.py status",policy)
        self.assertNotIn("qdisc add",policy)
        service = (directory / "netlab360-s08-inference.service").read_text()
        timer = (directory / "netlab360-s08-inference.timer").read_text()
        self.assertIn("Type=oneshot",service)
        self.assertIn("KillMode=control-group",service)
        self.assertIn("ProtectHome=yes",service)
        self.assertIn("ProtectSystem=strict",service)
        writable = [line.split("=",1)[1].split() for line in service.splitlines()
                    if line.startswith("ReadWritePaths=")]
        self.assertEqual(writable,[["/run/netlab360-s08-inference",
                                    "/run/netlab360-s06-hq/lock"]])
        self.assertIn("OnUnitInactiveSec=12s",timer)
        self.assertIn("Persistent=false",timer)


AVAILABLE = all(importlib.util.find_spec(name) is not None for name in ("fastapi","httpx","pydantic"))
if AVAILABLE:
    from fastapi.testclient import TestClient
    from netlab360_s08_inference import storage, security, sessions
    from netlab360_s08_inference.main import create_app


# Probamos autorización HTTP con datos inyectados y almacenamiento temporal.
@unittest.skipUnless(AVAILABLE and os.geteuid()!=0,"API S08 con dependencias y sin root")
# Verificamos el acceso protegido a las proyecciones de diagnóstico inteligente.
class InferenceHttpTests(unittest.TestCase):
    def test_protected_diagnostics(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)/"estado"
            storage.initialize(directory)
            storage.migrate(directory)
            security.create_user(directory,"viewer","synthetic test phrase only","VIEWER")
            token=sessions.issue(directory,"viewer")["token"]
            # Contrastamos autenticación y selección de rutas diagnósticas
            # antes de adquirir observaciones del proveedor simulado.
            with TestClient(create_app(directory),base_url="http://127.0.0.1:9140") as client:
                with patch.object(m,"collect",return_value=m.project(fixture(),NOW,"OK")) as collect:
                    self.assertEqual(client.get("/api/v1/diagnostics").status_code,401)
                    collect.assert_not_called()
                    client.cookies.set("netlab360_session",token)
                    self.assertEqual(client.get("/api/v1/diagnostics?route=other").status_code,400)
                    collect.assert_not_called()
                    response=client.get("/api/v1/diagnostics")
                    self.assertEqual(response.status_code,200)
                    rows=response.json()["observations"]
                    self.assertEqual(len(rows),2)
                    self.assertEqual(rows[0]["details"]["rtt_avg_ms"],1.25)
                    self.assertEqual(rows[0]["details"]["ground_truth"],"UNKNOWN")
                    self.assertEqual(client.post("/api/v1/diagnostics").status_code,405)
                    collect.assert_called_once()


if __name__ == "__main__":
    unittest.main()
