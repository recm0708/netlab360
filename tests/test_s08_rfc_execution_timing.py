"""Medimos únicamente eventos administrativos verificados; no actuamos sobre la red."""
from contextlib import closing
from datetime import datetime, timezone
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

    def test_persistent_presentation_and_legacy(self):
        """Migramos solo metadatos visuales, sin alterar el digest, los ticks ni inferir fechas históricas."""
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)
            wall=[datetime(2026,12,17,15,0,tzinfo=timezone.utc)]
            kwargs=dict(clock=lambda:5500000000,boot="boot-a",wall_clock=lambda:wall[0])
            store=SupervisedStore(path,997,**kwargs)
            owner={"actor":"fixture","session":"d"*64}
            def request(rid):
                return store.dispatch(997,dict(owner,op="supervised_request",id=rid,action="OSPF_COST"))["request"]
            legacy=request("a"*32)
            store.dispatch(997,dict(owner,op="supervised_cancel",id=legacy["id"]))
            with closing(store.connect()) as db:
                original=[tuple(r) for r in db.execute("SELECT * FROM requests")]
                audit=[tuple(r) for r in db.execute("SELECT * FROM audit")]
                db.execute("DROP TABLE request_presentation")
            store=SupervisedStore(path,997,**kwargs)
            with closing(store.connect()) as db:
                self.assertEqual([tuple(r) for r in db.execute("SELECT * FROM requests")],original)
                self.assertEqual([tuple(r) for r in db.execute("SELECT * FROM audit")],audit)
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],1)
            previous=store.dispatch(997,dict(owner,op="supervised_get",id=legacy["id"]))["request"]
            self.assertEqual(previous["display_seq"],1)
            self.assertIsNone(previous["started_utc"])
            self.assertEqual(previous["digest"],legacy["digest"])
            current=request("b"*32)
            self.assertEqual(current["display_seq"],2)
            self.assertIsNone(current["started_utc"])
            self.assertEqual(request("b"*32),current)
            wall[0]=datetime(2026,12,17,15,1,tzinfo=timezone.utc)
            store.claim(current["id"],current["digest"],lambda *_:True)
            own=store.dispatch(997,dict(owner,op="supervised_get",id=current["id"]))["request"]
            self.assertEqual(own["started_utc"],"2026-12-17T15:01:00Z")
            store.link(current["id"],"c"*32,"e"*64)
            wall[0]=datetime(2026,12,17,15,2,tzinfo=timezone.utc)
            store.finish(current["id"],"VERIFIED","ADMIN_BASELINE_RESTORED")
            store=SupervisedStore(path,997,**kwargs)
            full=rfc_trace.projection(rfc_trace.read(store,"full",0),"full",0)["records"]
            self.assertEqual(full[0]["display_seq"],2)
            self.assertEqual(full[0]["finished_utc"],"2026-12-17T15:02:00Z")
            self.assertIsNone(full[1]["finished_utc"])
            self.assertNotIn("started_utc",full[0])
            summary=rfc_trace.projection(rfc_trace.read(store,"summary",0),"summary",0)["records"]
            self.assertTrue(all(set(r)=={"action","state","count"} for r in summary))
            full[0]["finished_utc"]="2026-13-99T15:02:00Z"
            with self.assertRaises(ValueError):
                rfc_trace.projection({"scope":"full","offset":0,"next_offset":None,"records":full},"full",0)

    def test_civil_clock_does_not_determine_result(self):
        """Un salto hacia atrás del reloj civil no invalida un resultado ni fabrica su fecha."""
        with tempfile.TemporaryDirectory() as tmp:
            wall=[datetime(2026,12,17,15,0,tzinfo=timezone.utc)]
            store=SupervisedStore(Path(tmp),997,clock=lambda:5500000000,boot="boot-a",wall_clock=lambda:wall[0])
            req=store.dispatch(997,dict(actor="fixture",session="d"*64,op="supervised_request",id="c"*32,action="OSPF_COST"))["request"]
            store.claim(req["id"],req["digest"],lambda *_:True)
            wall[0]=datetime(2026,12,17,14,59,tzinfo=timezone.utc)
            result=store.finish(req["id"],"FAILED_NO_STIMULUS","ADMIN_TERMINAL_RECONCILED")
            self.assertEqual(result["state"],"FAILED_NO_STIMULUS")
            full=rfc_trace.projection(rfc_trace.read(store,"full",0),"full",0)
            self.assertIsNone(full["records"][0]["finished_utc"])


if __name__ == "__main__":
    unittest.main()
