"""Medimos únicamente eventos administrativos verificados; no actuamos sobre la red."""
import hashlib
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "servicios/consola-s08/api"
NAME = "netlab360_s08_execution_timing_test"
spec = importlib.util.spec_from_file_location(NAME, PACKAGE / "__init__.py", submodule_search_locations=[str(PACKAGE)])
module = importlib.util.module_from_spec(spec)
sys.modules[NAME] = module
spec.loader.exec_module(module)
from netlab360_s08_execution_timing_test.rfc_supervised_store import execution_timing, SupervisedStore, canonical
from netlab360_s08_execution_timing_test import rfc_trace


class ExecutionTimingTests(unittest.TestCase):
    """Contrastamos tiempos administrativos verificables sin ejecutar intervenciones sobre la red."""
    def setUp(self):
        self.binding = {"id": "a"*32, "action": "OSPF_COST", "boot": "boot-a", "created": 0, "expires": 120000000000, "baseline": {}}
        digest = hashlib.sha256(canonical(self.binding).encode()).hexdigest()
        self.row = {"admin_id": self.binding["id"], "action": "OSPF_COST", "admin_digest": digest, "state": "LINKED"}
        self.journal = {"schema": "NETLAB360_ADMIN_RFC_V1", "binding": self.binding, "digest": digest, "state": "EXECUTING", "events": [
            {"state":"PENDING", "boot":"boot-a", "tick":0},
            {"state":"EXECUTING", "boot":"boot-a", "tick":3000000000}]}

    def timing(self, boot="boot-a", now=5500000000):
        return execution_timing(self.row, self.journal, boot, now)

    def test_live_excludes_pending_time(self):
        self.assertEqual(self.timing(), {"execution_ms":2500, "execution_live":True})

    def test_historical_verification_same_boot(self):
        self.journal["state"]="VERIFIED"
        self.journal["events"].append({"state":"VERIFIED","boot":"boot-a","tick":9000000000})
        self.journal["outcome"]={"restored":True,"stimulus_observed":True}
        self.row["state"]="VERIFIED"
        self.assertEqual(self.timing("boot-b", 1), {"execution_ms":6000, "execution_live":False})
        self.journal["outcome"]["restored"]=False
        self.assertIsNone(self.timing()["execution_ms"])

    def test_invalid_or_uncertain_timing_is_unknown(self):
        self.assertIsNone(self.timing("boot-b")["execution_ms"])
        self.assertIsNone(self.timing(now=1)["execution_ms"])
        self.row["state"]="EXPIRED"
        self.assertIsNone(self.timing()["execution_ms"])
        self.row["state"]="LINKED"
        self.journal["digest"]="b"*64
        self.assertIsNone(self.timing()["execution_ms"])

    def test_readonly_projection_and_scope(self):
        """Verificamos la medición de solo lectura, su alcance y la exclusión de datos administrativos privados."""
        with tempfile.TemporaryDirectory() as tmp:
            store=SupervisedStore(Path(tmp), 997, clock=lambda:5500000000, boot="boot-a", journal_reader=lambda _:self.journal)
            rid="c"*32
            owner={"actor":"fixture","session":"d"*64}
            req=store.dispatch(997,dict(owner,op="supervised_request",id=rid,action="OSPF_COST"))["request"]
            store.claim(rid,req["digest"],lambda *_:True)
            store.link(rid,self.row["admin_id"],self.row["admin_digest"])
            own=store.dispatch(997,dict(owner,op="supervised_get",id=rid))["request"]
            self.assertEqual(own["execution_ms"],2500)
            full=rfc_trace.projection(rfc_trace.read(store,"full",0),"full",0)
            self.assertEqual(full["records"][0]["execution_ms"],2500)
            self.assertNotIn("admin_digest",full["records"][0])
            summary=rfc_trace.projection(rfc_trace.read(store,"summary",0),"summary",0)
            self.assertNotIn("execution_ms",summary["records"][0])
            full["records"][0]["execution_ms"]=-1
            with self.assertRaises(ValueError):
                rfc_trace.projection(full,"full",0)


if __name__ == "__main__":
    unittest.main()
