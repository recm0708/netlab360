"""Ensayamos transiciones persistentes, privilegios y transporte Unix sin red."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import importlib
import importlib.util
import json
import os
from pathlib import Path
import socket
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "servicios/consola-s08/api"
NAME = "netlab360_s08_rfc_noop_test"
spec = importlib.util.spec_from_file_location(NAME, PACKAGE / "__init__.py", submodule_search_locations=[str(PACKAGE)])
module = importlib.util.module_from_spec(spec)
sys.modules[NAME] = module
spec.loader.exec_module(module)
store_mod = importlib.import_module(NAME + ".rfc_store")
transport = importlib.import_module(NAME + ".rfc_noop_transport")
contract = importlib.import_module(NAME + ".rfc_contract")
RID = "a" * 32
UID = 1000


# Ejercitamos el ciclo RFC NOOP sobre almacenamiento temporal y reloj controlado, incluidos caducidad, vinculación y cambios de catálogo sin mutación.
class NoopTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.tick = 1
        self.store = self.reopen()

    def reopen(self, boot="boot-a"):
        return store_mod.Store(self.path, UID, boot_id=boot, clock=lambda: self.tick)

    def request(self, action="WAN_PRIMARY", rid=RID):
        return self.store.dispatch(UID, {"op":"request", "id":rid, "action":action})

    def approve(self, digest, uid=0, rid=RID):
        return self.store.dispatch(uid, {"op":"approve_noop", "id":rid, "digest":digest})

    def events(self):
        with closing(self.store.connect()) as db:
            return [tuple(row) for row in db.execute("SELECT uid,event FROM audit ORDER BY seq")]

    def test_all_scenarios_noop(self):
        for i, row in enumerate(contract.catalog()):
            rid = f"{i:032x}"
            value = self.request(row["action"], rid)
            self.assertTrue(value["ok"])
            result = self.approve(value["request"]["digest"], rid=rid)
            self.assertEqual(result["request"]["state"], "CONSUMED_NOOP")
            for flag in ("approval_granted", "network_mutations_authorized", "execution_enabled"):
                self.assertIs(result[flag], False)

    def test_reopen_persists(self):
        value = self.request()
        self.store = self.reopen()
        self.assertEqual(self.request(), value)
        self.assertTrue(self.approve(value["request"]["digest"])["ok"])
        self.store = self.reopen()
        self.assertEqual(self.request()["request"]["state"], "CONSUMED_NOOP")
        self.assertEqual(self.events(), [(UID,"REQUESTED"),(0,"CONSUMED_NOOP")])

    def test_replay_and_conflict(self):
        a = self.request()
        self.assertEqual(self.request(), a)
        self.assertEqual(self.request("HTTP_HA")["reason"], "ID_CONFLICT")
        d = a["request"]["digest"]
        self.assertTrue(self.approve(d)["ok"])
        self.assertEqual(self.approve(d)["reason"], "NOT_PENDING")
        self.assertEqual(len(self.events()), 2)

    def test_roles(self):
        d = self.request()["request"]["digest"]
        self.assertEqual(self.approve(d, UID)["reason"], "ROLE_DENIED")
        self.assertEqual(self.approve(d, UID+1)["reason"], "PEER_DENIED")
        self.assertEqual(self.store.dispatch(0,{"op":"request","id":RID,"action":"WAN_PRIMARY"})["reason"],"ROLE_DENIED")
        self.assertEqual(self.store.dispatch(0,{"op":"cancel","id":RID})["reason"],"ROLE_DENIED")

    def test_digest_binding(self):
        a = self.request()["request"]
        b = self.request("HTTP_HA", "b"*32)["request"]
        self.assertEqual(self.approve(b["digest"])["reason"], "DIGEST_MISMATCH")
        self.assertTrue(self.approve(a["digest"])["ok"])

    def test_expiry_boundary(self):
        d = self.request()["request"]["digest"]
        self.tick += store_mod.TTL_NS
        self.assertEqual(self.approve(d)["reason"], "NOT_PENDING")
        self.assertEqual(self.request()["request"]["state"],"EXPIRED")
        self.assertEqual(self.events()[-1],(0,"EXPIRED"))

    def test_boot_change(self):
        d = self.request()["request"]["digest"]
        self.store = self.reopen("boot-b")
        self.assertEqual(self.approve(d)["reason"],"NOT_PENDING")
        self.assertEqual(self.request()["request"]["state"],"EXPIRED")

    def test_clock_reversal(self):
        d = self.request()["request"]["digest"]
        self.tick = 0
        self.assertEqual(self.approve(d)["reason"],"NOT_PENDING")

    def test_cancel(self):
        d = self.request()["request"]["digest"]
        self.assertEqual(self.store.dispatch(UID,{"op":"cancel","id":RID})["request"]["state"],"CANCELLED")
        self.assertFalse(self.approve(d)["ok"])

    def test_concurrent_consumption(self):
        d = self.request()["request"]["digest"]
        with ThreadPoolExecutor(max_workers=8) as pool:
            values = list(pool.map(lambda _: self.approve(d), range(8)))
        self.assertEqual(sum(v["ok"] for v in values),1)
        self.assertEqual(self.events(),[(UID,"REQUESTED"),(0,"CONSUMED_NOOP")])

    def test_reject_arbitrary_inputs(self):
        for payload in (None, [], {}, {"op":"execute","id":RID}, {"op":"request","id":RID,"action":"ens33"},
                        {"op":"request","id":"../x","action":"WAN_PRIMARY"},
                        {"op":"request","id":RID,"action":"WAN_PRIMARY","uid":0},
                        {"op":"request","id":RID,"action":"WAN_PRIMARY","command":"ip link"}):
            self.assertFalse(self.store.dispatch(UID,payload)["ok"])
        self.assertEqual(self.events(),[])

    def test_capacity(self):
        with patch.object(store_mod,"CAPACITY",1):
            self.assertTrue(self.request()["ok"])
            self.assertEqual(self.request(rid="b"*32)["reason"],"CAPACITY")
            self.assertTrue(self.request()["ok"])

    def test_storage_permissions(self):
        self.store.path.chmod(0o644)
        with self.assertRaises(ValueError):
            self.request()
        self.store.path.chmod(0o600)
        self.path.chmod(0o755)
        try:
            with self.assertRaises(ValueError):
                self.reopen()
        finally:
            self.path.chmod(0o700)

    def test_foreign_database(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp)/"rfcs-noop.sqlite3"
            with closing(sqlite3.connect(p)) as db:
                db.execute("CREATE TABLE foreign_data(x)")
            p.chmod(0o600)
            with self.assertRaises(ValueError):
                store_mod.Store(Path(temp),UID,boot_id="boot-a")

    def test_peer_credentials(self):
        a,b = socket.socketpair()
        with a,b:
            self.assertEqual(transport.peer_uid(a), os.geteuid())
            self.assertEqual(transport.peer_uid(b), os.geteuid())

    def test_unix_frame(self):
        a,b = socket.socketpair()
        # Configuramos el UID de la prueba, sin falsificar el UID del kernel.
        with tempfile.TemporaryDirectory() as temp:
            store = store_mod.Store(Path(temp), os.geteuid() or UID, boot_id="boot-a")
            with a,b:
                a.sendall(b'{"op":"get","id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}\n')
                transport.serve_one(b,store)
                self.assertEqual(json.loads(a.recv(4096))["reason"],"NOT_FOUND")

    def test_duplicate_json_frame(self):
        a,b = socket.socketpair()
        with tempfile.TemporaryDirectory() as temp:
            store = store_mod.Store(Path(temp), os.geteuid() or UID, boot_id="boot-a")
            with a,b:
                a.sendall(b'{"op":"get","op":"approve_noop","id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"}\n')
                transport.serve_one(b,store)
                self.assertEqual(json.loads(a.recv(4096))["reason"],"INVALID_OR_UNAVAILABLE")

    def test_catalog_change(self):
        d = self.request()["request"]["digest"]
        original = store_mod.preview
        def changed(payload):
            result = original(payload)
            result["selection"]["resource"] = "different resource"
            return result
        with patch.object(store_mod, "preview", side_effect=changed):
            self.assertEqual(self.approve(d)["reason"], "CATALOG_CHANGED")
        self.assertTrue(self.approve(d)["ok"])
