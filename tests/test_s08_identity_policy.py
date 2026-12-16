"""Comprobamos roles, migración candidata y TOTP con identidades exclusivamente sintéticas."""
from contextlib import closing
import importlib.util
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "servicios/consola-s08/api"
spec = importlib.util.spec_from_file_location("netlab360_identity_candidate", PACKAGE / "__init__.py",
                                              submodule_search_locations=[str(PACKAGE)])
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
from netlab360_identity_candidate import identity_policy as policy, identity_storage as candidate
from netlab360_identity_candidate import identity_totp as totp, storage


class PolicyTests(unittest.TestCase):
    """Exigimos separación de funciones, denegación por defecto y MFA privilegiado."""
    def test_role_catalog(self):
        self.assertEqual(set(policy.PERMISSIONS), {"MASTER", "ADMIN", "OPERATOR", "SUPPORT", "AUDITOR", "VIEWER"})
        for role in policy.ROLES:
            self.assertTrue(policy.allows(role, "profile:write:self", mfa_verified=True))
            for forbidden in ("network:mutate", "root:execute", "rfcs:execute", "audit:delete", "mfa:seeds:read"):
                self.assertFalse(policy.allows(role, forbidden, mfa_verified=True))

    def test_no_implicit_permissions(self):
        self.assertFalse(policy.allows("ADMIN", "probes:execute", mfa_verified=True))
        self.assertFalse(policy.allows("SUPPORT", "probes:execute"))
        self.assertTrue(policy.allows("SUPPORT", "probes:limited"))
        self.assertTrue(policy.allows("OPERATOR", "rfcs:create"))
        self.assertFalse(policy.allows("AUDITOR", "accounts:assign"))
        self.assertFalse(policy.allows("VIEWER", "debug:read"))
        self.assertFalse(policy.allows("ROOT", "home:read", mfa_verified=True))
        self.assertFalse(policy.allows([], "home:read"))

    def test_mfa(self):
        for role in policy.PRIVILEGED:
            for permission in policy.PERMISSIONS[role]:
                self.assertFalse(policy.allows(role, permission))
                self.assertFalse(policy.allows(role, permission, mfa_verified=1))
                self.assertTrue(policy.allows(role, permission, mfa_verified=True))

    def test_delegation(self):
        auth = {"mfa_verified": True, "reauthenticated": True}
        for role in policy.ORDINARY:
            self.assertTrue(policy.may_manage("ADMIN", role, **auth))
            self.assertFalse(policy.may_manage(role, "VIEWER", **auth))
        self.assertFalse(policy.may_manage("ADMIN", "ADMIN", **auth))
        self.assertTrue(policy.may_manage("MASTER", "ADMIN", **auth))
        self.assertFalse(policy.may_manage("MASTER", "MASTER", **auth))
        self.assertFalse(policy.may_transition("ADMIN", "ADMIN", "VIEWER", **auth))
        self.assertFalse(policy.may_transition("ADMIN", "VIEWER", "ADMIN", **auth))
        self.assertFalse(policy.may_transition("MASTER", "MASTER", "VIEWER", **auth))
        self.assertTrue(policy.may_transition("MASTER", "VIEWER", "ADMIN", **auth))
        self.assertFalse(policy.may_manage("ADMIN", "VIEWER", mfa_verified=True))


class TotpTests(unittest.TestCase):
    """Verificamos vectores públicos RFC y rechazo de códigos caducados o repetidos."""
    SEED = b"12345678901234567890"  # Vector público RFC 6238; no es una semilla de usuario.

    def test_public_vectors(self):
        for timestamp, expected in [(59, "287082"), (1111111109, "081804"),
                                    (1111111111, "050471"), (1234567890, "005924"),
                                    (2000000000, "279037"), (20000000000, "353130")]:
            self.assertEqual(totp.code_for(self.SEED, timestamp // 30), expected)

    def test_window_and_replay(self):
        code = totp.code_for(self.SEED, 100)
        self.assertEqual(totp.matching_counter(self.SEED, code, now=3000), 100)
        self.assertEqual(totp.matching_counter(self.SEED, code, now=3030), 100)
        self.assertIsNone(totp.matching_counter(self.SEED, code, now=3060))
        self.assertIsNone(totp.matching_counter(self.SEED, code, now=3000, last_counter=100))
        self.assertIsNone(totp.matching_counter(self.SEED, "１２３４５６", now=3000))

    def test_seed_and_bounds(self):
        self.assertEqual(len(totp.new_seed()), 20)
        self.assertNotEqual(totp.new_seed(), totp.new_seed())
        for counter in (-1, 2**64, True):
            with self.assertRaises(ValueError):
                totp.code_for(self.SEED, counter)
        with self.assertRaises(ValueError):
            totp.code_for(b"short", 0)
        with self.assertRaises(ValueError):
            totp.matching_counter(self.SEED, "123456", now=-1)


@unittest.skipIf(os.geteuid() == 0, "La persistencia oficial exige usuario sin root")
class MigrationTests(unittest.TestCase):
    """Utilizamos el almacenamiento v3 real del repositorio, en un directorio temporal."""
    # Construimos una base sintética migrada para comprobar conservación de
    # identidades, sesiones y trabajos sin utilizar cuentas reales.
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name) / "estado"
        storage.initialize(self.directory)
        storage.migrate(self.directory)
        storage.migrate_v3(self.directory)
        self.path = self.directory / storage.DB_NAME
        # Introducimos filas sintéticas no autenticables; no repetimos las pruebas scrypt aceptadas.
        with closing(storage._connect(self.path, readonly=False)) as db:
            for username, role, enabled in (("demo-one", "VIEWER", 1), ("demo-two", "OPERATOR", 0)):
                db.execute("INSERT INTO users VALUES (?,?,?,?,?,?)",
                           (username, role, b"s"*16, b"d"*32, enabled, "2026-01-01T00:00:00Z"))
            db.execute("INSERT INTO sessions VALUES (?,?,?,?,?)", (b"t"*32, "demo-one", b"c"*32, 1, 2))
            db.execute("INSERT INTO jobs(job_id,action_id,actor_id,created_at_utc,status) VALUES (?,?,?,?,?)",
                       ("synthetic", "read", "demo-two", "2026-01-01T00:00:00Z", "SUCCEEDED"))

    def rows(self, table):
        """Capturar filas completas solo de la base sintética para verificar conservación."""
        assert table in {"users", "profiles", "sessions", "jobs", "audit_events", "schema_migrations"}
        with closing(storage._connect(self.path, readonly=True)) as db:
            return db.execute("SELECT * FROM " + table + " ORDER BY 1").fetchall()

    def test_preservation_and_idempotence(self):
        tables = ("users", "profiles", "sessions", "jobs", "audit_events", "schema_migrations")
        before = {table: self.rows(table) for table in tables}
        result = candidate.migrate_v4(self.directory)
        self.assertEqual(result["roles"], {"VIEWER": 1, "OPERATOR": 1})
        for table in tables:
            self.assertEqual(self.rows(table)[:len(before[table])], before[table])
        data = self.path.read_bytes()
        self.assertEqual(candidate.migrate_v4(self.directory), result)
        self.assertEqual(self.path.read_bytes(), data)
        # La implementación anterior no puede autenticar una base candidata v4 por accidente.
        with self.assertRaises(ValueError):
            storage.inspect(self.directory)

    def test_transaction_failure(self):
        before = self.path.read_bytes()
        with patch.object(candidate, "DDL", (candidate.DDL[0], "INVALID SQL")):
            with self.assertRaises(sqlite3.OperationalError):
                candidate.migrate_v4(self.directory)
        self.assertEqual(storage.inspect(self.directory)["schema_version"], 3)
        self.assertEqual(self.path.read_bytes(), before)

    def test_rollback_keeps_history(self):
        before = {table: self.rows(table) for table in ("users", "profiles", "sessions", "jobs")}
        candidate.migrate_v4(self.directory)
        self.assertEqual(candidate.rollback_v4(self.directory)["schema_version"], 3)
        for table, expected in before.items():
            self.assertEqual(self.rows(table), expected)
        self.assertEqual(self.rows("audit_events")[-1][1], "STORAGE_ROLLED_BACK")

    def test_rollback_refuses_role_changes(self):
        candidate.migrate_v4(self.directory)
        with closing(storage._connect(self.path, readonly=False)) as db:
            db.execute("UPDATE identity_roles SET application_role='ADMIN' WHERE username='demo-one'")
        with self.assertRaisesRegex(ValueError, "IDENTITY_ROLLBACK_REQUIRES_RESTORE"):
            candidate.rollback_v4(self.directory)
        self.assertEqual(candidate.inspect(self.directory)["roles"]["ADMIN"], 1)

    def test_assignment_missing(self):
        candidate.migrate_v4(self.directory)
        with closing(storage._connect(self.path, readonly=False)) as db:
            db.execute("DELETE FROM identity_roles WHERE username='demo-one'")
        with self.assertRaisesRegex(ValueError, "IDENTITY_ASSIGNMENT_MISSING"):
            candidate.inspect(self.directory)


if __name__ == "__main__":
    unittest.main()
