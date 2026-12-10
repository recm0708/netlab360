"""Comprobamos el bootstrap y MFA sobre bases temporales, sin identidades reales."""
from contextlib import closing
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

PACKAGE = Path(__file__).resolve().parents[1] / 'servicios/consola-s08/api'
spec = importlib.util.spec_from_file_location('netlab360_identity_mfa_candidate', PACKAGE / '__init__.py', submodule_search_locations=[str(PACKAGE)])
assert spec is not None and spec.loader is not None
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
from netlab360_identity_mfa_candidate import identity_mfa as mfa, identity_storage as migration, identity_totp as totp, storage


@unittest.skipIf(os.geteuid() == 0, 'La persistencia exige usuario no root')
class MfaTests(unittest.TestCase):
    """Usamos scrypt real y una clave aleatoria efímera; nunca imprimimos secretos."""
    PASSWORD = 'synthetic password only'
    USER = 'test-master'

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

    def rows(self, sql):
        """Consultar exclusivamente datos sintéticos para verificar invariantes."""
        with closing(storage._connect(self.path, readonly=True)) as db:
            return db.execute(sql).fetchall()

    def bootstrap(self):
        return mfa.bootstrap_master(self.directory, self.USER, self.PASSWORD, self.key)

    def confirm(self, seed):
        return mfa.confirm_master(self.directory, self.USER, self.PASSWORD, totp.code_for(seed, 100), self.key)

    def test_cipher_binding_and_tamper(self):
        seed = totp.new_seed()
        ciphertext = mfa.seal(self.key, self.USER, seed)
        self.assertEqual(mfa.unseal(self.key, self.USER, ciphertext), seed)
        self.assertNotEqual(mfa.seal(self.key, self.USER, seed), ciphertext)
        for user, key, payload in [('other-user', self.key, ciphertext), (self.USER, os.urandom(32), ciphertext), (self.USER, self.key, ciphertext[:-1]+bytes([ciphertext[-1]^1]))]:
            with self.assertRaises(ValueError):
                mfa.unseal(key, user, payload)

    def test_bootstrap_disabled_and_no_duplicate(self):
        seed = self.bootstrap()
        self.assertEqual(self.rows('SELECT enabled FROM users'), [(0,)])
        self.assertNotIn(seed, self.path.read_bytes())
        with self.assertRaisesRegex(ValueError, 'MASTER_ALREADY_EXISTS'):
            mfa.bootstrap_master(self.directory, 'other-master', self.PASSWORD, self.key)
        self.assertFalse(mfa.verify_factor(self.directory, self.USER, self.PASSWORD, totp.code_for(seed, 100), self.key))

    def test_confirm_and_replay(self):
        seed = self.bootstrap()
        codes = self.confirm(seed)
        self.assertEqual(len(set(codes)), 10)
        self.assertEqual(self.rows('SELECT enabled FROM users'), [(1,)])
        self.assertIsNone(self.confirm(seed))
        self.assertFalse(mfa.verify_factor(self.directory, self.USER, self.PASSWORD, totp.code_for(seed, 100), self.key))
        self.clock.return_value = 3030
        self.assertTrue(mfa.verify_factor(self.directory, self.USER, self.PASSWORD, totp.code_for(seed, 101), self.key))
        self.assertFalse(mfa.verify_factor(self.directory, self.USER, self.PASSWORD, totp.code_for(seed, 101), self.key))

    def test_recovery_once_and_wrong_password(self):
        codes = self.confirm(self.bootstrap())
        self.assertFalse(mfa.verify_factor(self.directory, self.USER, 'wrong', codes[0], self.key, recovery=True))
        self.assertTrue(mfa.verify_factor(self.directory, self.USER, self.PASSWORD, codes[0], self.key, recovery=True))
        self.assertFalse(mfa.verify_factor(self.directory, self.USER, self.PASSWORD, codes[0], self.key, recovery=True))
        self.assertEqual(self.rows('SELECT count(*) FROM identity_recovery'), [(9,)])
        self.assertNotIn(codes[1].encode(), self.path.read_bytes())
        self.assertNotIn(codes[0], str(self.rows('SELECT details_json FROM audit_events')))

    def test_persistent_attempt_limit(self):
        seed = self.bootstrap()
        for _ in range(mfa.MAX_ATTEMPTS):
            self.assertIsNone(mfa.confirm_master(self.directory, self.USER, 'wrong', '000000', self.key))
        self.assertIsNone(self.confirm(seed))
        self.assertEqual(self.rows('SELECT attempts FROM identity_attempts'), [(5,)])
        self.clock.return_value = 3300
        self.assertIsNotNone(mfa.confirm_master(self.directory, self.USER, self.PASSWORD, totp.code_for(seed, 110), self.key))

    def test_expired_enrollment(self):
        seed = self.bootstrap()
        self.clock.return_value = 3600
        self.assertIsNone(mfa.confirm_master(self.directory, self.USER, self.PASSWORD, totp.code_for(seed, 120), self.key))
        self.assertEqual(self.rows('SELECT enabled FROM users'), [(0,)])

    def test_rollback_refuses_mfa(self):
        self.bootstrap()
        with self.assertRaisesRegex(ValueError, 'IDENTITY_ROLLBACK_REQUIRES_RESTORE'):
            migration.rollback_v4(self.directory)

    def test_audit_and_session_revocation(self):
        seed = self.bootstrap()
        with closing(storage._connect(self.path, readonly=False)) as db:
            db.execute('INSERT INTO sessions VALUES (?,?,?,?,?)', (b'x'*32, self.USER, b'y'*32, 1, 2))
        self.confirm(seed)
        self.assertEqual(self.rows('SELECT count(*) FROM sessions'), [(0,)])
        audit = str(self.rows('SELECT details_json FROM audit_events'))
        self.assertNotIn(self.PASSWORD, audit)
        self.assertIn(self.USER, audit)


if __name__ == '__main__':
    unittest.main()
