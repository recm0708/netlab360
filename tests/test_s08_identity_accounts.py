"""Validamos delegación, recuperación y revocación en SQLite temporal sin cuentas reales."""
from contextlib import closing
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

PACKAGE = Path(__file__).resolve().parents[1] / 'servicios/consola-s08/api'
spec = importlib.util.spec_from_file_location('netlab360_accounts_candidate', PACKAGE / '__init__.py', submodule_search_locations=[str(PACKAGE)])
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
from netlab360_accounts_candidate import identity_accounts as accounts, identity_mfa as mfa, identity_storage as migration, identity_totp as totp, security, storage


@unittest.skipIf(os.geteuid() == 0, 'La persistencia exige usuario no root')
class AccountTests(unittest.TestCase):
    """Cada caso parte de un MASTER sintético confirmado y un reloj controlado."""
    P = 'synthetic initial password only'
    Q = 'synthetic changed password only'
    M = 'test-master'

    # Preparamos una base de identidad temporal con MASTER y MFA sintéticos, reloj controlado y limpieza automática para probar cuentas.
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name) / 'estado'
        storage.initialize(self.directory)
        storage.migrate(self.directory)
        storage.migrate_v3(self.directory)
        migration.migrate_v4(self.directory)
        self.path = self.directory / storage.DB_NAME
        self.key = os.urandom(32)
        clock = patch.object(mfa, '_now', return_value=3000)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.seed = mfa.bootstrap_master(self.directory, self.M, self.P, self.key)
        self.assertIsNotNone(mfa.confirm_master(self.directory, self.M, self.P, totp.code_for(self.seed, 100), self.key))

    def rows(self, sql):
        """Consultar invariantes en fixtures privados, sin imprimir sus valores."""
        with closing(storage._connect(self.path, readonly=True)) as db:
            return db.execute(sql).fetchall()

    def fresh(self, seed=None):
        self.clock.return_value += 30
        return totp.code_for(self.seed if seed is None else seed, self.clock.return_value//30)

    def admin_call(self, function, *args):
        return function(self.directory, self.M, self.P, self.fresh(), self.key, *args)

    def create(self, user, role):
        self.assertTrue(self.admin_call(accounts.create_account, user, role, self.P))

    def enroll(self, user):
        seed = accounts.start_enrollment(self.directory, user, self.P, self.key)
        self.assertIsNotNone(seed)
        self.assertIsNotNone(accounts.confirm_enrollment(self.directory, user, self.P, self.fresh(seed), self.key))
        return seed

    def session(self, user):
        # Insertamos una sesión sintética para comprobar revocación transaccional.
        with closing(storage._connect(self.path, readonly=False)) as db:
            db.execute('INSERT INTO sessions VALUES (?,?,?,?,?)', (os.urandom(32), user, os.urandom(32), 1, 2))

    def test_six_roles_and_pending_admin(self):
        for user, role in [('test-admin','ADMIN'),('test-op','OPERATOR'),('test-support','SUPPORT'),('test-audit','AUDITOR'),('test-view','VIEWER')]:
            self.create(user, role)
        self.assertEqual(self.rows('SELECT count(*) FROM identity_roles'), [(6,)])
        self.assertEqual(self.rows("SELECT role,enabled FROM users WHERE username='test-admin'"), [('VIEWER',0)])
        self.assertEqual(self.rows('SELECT count(*) FROM identity_password_changes'), [(5,)])

    def test_reauth_and_replay(self):
        code = self.fresh()
        self.assertFalse(accounts.create_account(self.directory,self.M,'wrong',code,self.key,'test-view','VIEWER',self.P))
        self.assertTrue(accounts.create_account(self.directory,self.M,self.P,code,self.key,'test-view','VIEWER',self.P))
        self.assertFalse(accounts.create_account(self.directory,self.M,self.P,code,self.key,'other-view','VIEWER',self.P))

    def test_admin_cannot_manage_privileged(self):
        self.create('test-admin','ADMIN')
        seed = self.enroll('test-admin')
        self.assertTrue(accounts.change_password(self.directory,'test-admin',self.P,self.fresh(seed),self.key,self.Q))
        self.assertFalse(accounts.set_account_enabled(self.directory,'test-admin',self.Q,self.fresh(seed),self.key,self.M,False))
        self.assertFalse(accounts.create_account(self.directory,'test-admin',self.Q,self.fresh(seed),self.key,'other-admin','ADMIN',self.P))
        self.assertTrue(accounts.create_account(self.directory,'test-admin',self.Q,self.fresh(seed),self.key,'test-view','VIEWER',self.P))

    def test_temporary_admin_cannot_delegate(self):
        self.create('test-admin','ADMIN')
        seed = self.enroll('test-admin')
        self.assertFalse(accounts.create_account(self.directory,'test-admin',self.P,self.fresh(seed),self.key,'test-view','VIEWER',self.P))
        self.assertEqual(self.rows('SELECT count(*) FROM users'), [(2,)])

    def test_disabled_account_cannot_change_password(self):
        self.create('test-view','VIEWER')
        self.assertTrue(self.admin_call(accounts.set_account_enabled,'test-view',False))
        self.assertFalse(accounts.change_password(self.directory,'test-view',self.P,None,self.key,self.Q))
        self.assertIsNone(accounts.start_enrollment(self.directory,'test-view',self.P,self.key))

    def test_password_change_revokes_and_clears_flag(self):
        self.create('test-view','VIEWER')
        self.session('test-view')
        self.assertTrue(accounts.change_password(self.directory,'test-view',self.P,None,self.key,self.Q))
        self.assertEqual(self.rows('SELECT count(*) FROM sessions'), [(0,)])
        self.assertEqual(self.rows('SELECT count(*) FROM identity_password_changes'), [(0,)])
        self.assertFalse(accounts.change_password(self.directory,'test-view',self.P,None,self.key,self.Q))

    def test_reset_preserves_confirmed_factor(self):
        self.create('test-view','VIEWER')
        seed = self.enroll('test-view')
        before = self.rows("SELECT encrypted_seed FROM identity_mfa WHERE username='test-view'")
        self.session('test-view')
        self.assertTrue(self.admin_call(accounts.reset_password,'test-view',self.Q))
        self.assertEqual(self.rows("SELECT encrypted_seed FROM identity_mfa WHERE username='test-view'"),before)
        self.assertFalse(accounts.change_password(self.directory,'test-view',self.Q,None,self.key,self.P))
        self.assertTrue(accounts.change_password(self.directory,'test-view',self.Q,self.fresh(seed),self.key,self.P))
        self.assertEqual(self.rows('SELECT count(*) FROM sessions'), [(0,)])

    def test_disable_pending_admin_cannot_reactivate(self):
        self.create('test-admin','ADMIN')
        seed = accounts.start_enrollment(self.directory,'test-admin',self.P,self.key)
        self.assertTrue(self.admin_call(accounts.set_account_enabled,'test-admin',False))
        self.assertIsNone(accounts.confirm_enrollment(self.directory,'test-admin',self.P,self.fresh(seed),self.key))
        self.assertIsNone(accounts.start_enrollment(self.directory,'test-admin',self.P,self.key))
        self.assertFalse(self.admin_call(accounts.set_account_enabled,'test-admin',True))

    def test_role_change_and_master_guard(self):
        self.create('test-view','VIEWER')
        self.session('test-view')
        self.assertFalse(self.admin_call(accounts.assign_role,'test-view','ADMIN'))
        self.assertTrue(self.admin_call(accounts.assign_role,'test-view','SUPPORT'))
        self.assertEqual(self.rows("SELECT role FROM users WHERE username='test-view'"), [('VIEWER',)])
        self.assertEqual(self.rows('SELECT count(*) FROM sessions'), [(0,)])
        self.assertFalse(self.admin_call(accounts.assign_role,self.M,'VIEWER'))
        self.assertFalse(self.admin_call(accounts.set_account_enabled,self.M,False))

    def test_revoke_and_audit_sanitized(self):
        self.create('test-view','VIEWER')
        self.session('test-view')
        self.assertTrue(self.admin_call(accounts.revoke_sessions,'test-view'))
        self.assertEqual(self.rows('SELECT count(*) FROM sessions'), [(0,)])
        audit = str(self.rows('SELECT details_json FROM audit_events'))
        self.assertNotIn(self.P,audit)
        self.assertNotIn(self.seed.hex(),audit)
        self.assertIn('test-view',audit)


if __name__ == '__main__':
    unittest.main()
