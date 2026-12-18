"""Validamos custodia, recuperación local y restauración exclusivamente con fixtures sintéticos."""
from contextlib import closing
import os
from pathlib import Path
import tempfile
import unittest

import test_s08_identity_accounts as fixture
from netlab360_accounts_candidate import identity_custody as custody, identity_supervised as supervised
from netlab360_accounts_candidate import identity_sessions as sessions, identity_audit as audit

mfa, accounts, totp, storage = fixture.mfa, fixture.accounts, fixture.totp, fixture.storage


@unittest.skipIf(os.geteuid() == 0, 'La persistencia exige usuario no root')
class SupervisedTests(unittest.TestCase):
    """Reutilizamos el montaje candidato con reloj controlado y MASTER confirmado."""
    P, Q, M = fixture.AccountTests.P, fixture.AccountTests.Q, fixture.AccountTests.M
    setUp = fixture.AccountTests.setUp
    rows = fixture.AccountTests.rows
    fresh = fixture.AccountTests.fresh
    admin_call = fixture.AccountTests.admin_call
    create = fixture.AccountTests.create
    enroll = fixture.AccountTests.enroll

    def prepare(self):
        """Crear un candidato local sin persistir su semilla."""
        value = supervised.prepare(self.directory, self.M, self.P, self.key)
        self.assertIsNotNone(value)
        return value

    def test_confirm_replaces_factor_revokes_and_audits(self):
        """Comprobamos sustitución, revocación, no reutilización y proyección de auditoría."""
        prior = sessions.login(self.directory, self.M, self.P, self.fresh(), self.key)
        pending = self.prepare()
        old = self.rows('SELECT encrypted_seed FROM identity_mfa')
        self.assertNotIn(pending.seed.hex(), repr(pending))
        self.assertIsNotNone(sessions.resume(self.directory, prior['token']))
        codes = supervised.confirm(self.directory, pending, self.P, self.fresh(pending.seed), self.key)
        self.assertEqual(len(codes), 10)
        self.assertNotEqual(old, self.rows('SELECT encrypted_seed FROM identity_mfa'))
        self.assertIsNone(sessions.resume(self.directory, prior['token']))
        self.assertIsNone(supervised.confirm(self.directory, pending, self.P, self.fresh(pending.seed), self.key))
        fresh_session = sessions.login(self.directory, self.M, self.P, self.fresh(pending.seed), self.key)
        self.assertIsNotNone(fresh_session)
        events = audit.read(self.directory, fresh_session['token'])
        self.assertTrue(any(e['event']=='MFA_SUPERVISED_CONFIRMED' and e['target']==self.M for e in events))
        self.assertIn(('MFA_SUPERVISED_CONFIRMED',), self.rows('SELECT event_type FROM audit_events'))
        self.assertNotIn(codes[0], str(self.rows('SELECT details_json FROM audit_events')))

    def test_bad_password_and_wrong_code_preserve_factor(self):
        old = self.rows('SELECT encrypted_seed FROM identity_mfa')
        self.assertIsNone(supervised.prepare(self.directory, self.M, 'incorrect', self.key))
        pending = self.prepare()
        self.assertIsNone(supervised.confirm(self.directory, pending, self.P, 'invalid', self.key))
        self.assertEqual(old, self.rows('SELECT encrypted_seed FROM identity_mfa'))

    def test_cancel_and_expire(self):
        pending = self.prepare()
        supervised.cancel(self.directory, pending)
        self.assertIsNone(supervised.confirm(self.directory, pending, self.P, self.fresh(pending.seed), self.key))
        other = self.prepare()
        self.clock.return_value = other.expires_at
        self.assertIsNone(supervised.confirm(self.directory, other, self.P, self.fresh(other.seed), self.key))
        self.assertIsNotNone(sessions.login(self.directory, self.M, self.P, self.fresh(), self.key))

    def test_concurrent_change_denied(self):
        pending = self.prepare()
        self.assertTrue(accounts.change_password(self.directory, self.M, self.P, self.fresh(), self.key, self.Q))
        self.assertIsNone(supervised.confirm(self.directory, pending, self.Q, self.fresh(pending.seed), self.key))

    def test_disabled_not_reactivated(self):
        self.create('test-view','VIEWER')
        self.enroll('test-view')
        self.assertTrue(self.admin_call(accounts.set_account_enabled,'test-view',False))
        self.assertIsNone(supervised.prepare(self.directory, 'test-view', self.P, self.key))
        self.assertEqual(self.rows("SELECT enabled FROM users WHERE username='test-view'"), [(0,)])

    def test_snapshot_and_restore_isolated(self):
        issued = sessions.login(self.directory, self.M, self.P, self.fresh(), self.key)
        backup, restored = self.directory.parent/'backup', self.directory.parent/'restored'
        result = custody.snapshot(self.directory, backup, self.key)
        self.assertEqual(result['factors_verified'], 1)
        self.assertFalse((backup/custody.KEY_NAME).exists())
        rehearsal = custody.rehearse_restore(backup, restored, self.key)
        self.assertEqual(rehearsal['sessions_revoked'], 1)
        self.assertEqual(rehearsal['recovery_codes_invalidated'], 10)
        self.assertIsNone(sessions.resume(restored, issued['token']))
        self.assertIsNotNone(sessions.resume(self.directory, issued['token']))
        self.assertEqual(self.rows('SELECT count(*) FROM identity_recovery'), [(10,)])
        with self.assertRaises(FileExistsError):
            custody.snapshot(self.directory, backup, self.key)

    def test_wrong_key_and_no_regeneration(self):
        with self.assertRaises(ValueError):
            custody.initialize_key(self.directory)
        with self.assertRaises(ValueError):
            custody.snapshot(self.directory, self.directory.parent/'wrong-key', os.urandom(32))
        with self.assertRaises(ValueError):
            supervised.prepare(self.directory, self.M, self.P, os.urandom(32))


@unittest.skipIf(os.geteuid() == 0, 'La persistencia exige usuario no root')
class CustodyBootstrapTests(unittest.TestCase):
    """Creamos una base v4 nueva para comprobar el bootstrap y la clave sin identidades previas."""
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)/'estado'
        storage.initialize(self.directory)
        storage.migrate(self.directory)
        storage.migrate_v3(self.directory)
        fixture.migration.migrate_v4(self.directory)

    # Verificamos que la clave de custodia no se sobrescribe y que permisos abiertos o enlaces simbólicos impiden cargarla.
    def test_key_permissions_and_no_overwrite(self):
        key = custody.initialize_key(self.directory)
        self.assertEqual(len(key), 32)
        self.assertEqual(custody.load_key(self.directory), key)
        path = self.directory/custody.KEY_NAME
        with self.assertRaises(FileExistsError):
            custody.initialize_key(self.directory)
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            custody.load_key(self.directory)
        path.chmod(0o600)
        path.rename(path.with_suffix('.original'))
        path.symlink_to(path.with_suffix('.original'))
        with self.assertRaises(OSError):
            custody.load_key(self.directory)

    def test_pending_master_after_expiry(self):
        from unittest.mock import patch
        key = custody.initialize_key(self.directory)
        with patch.object(mfa, '_now', return_value=3000) as clock:
            password, _ = mfa.bootstrap_generated_master(self.directory, 'test-master', key)
            clock.return_value = 4000
            pending = supervised.prepare(self.directory, 'test-master', password, key)
            self.assertIsNotNone(pending)
            code = totp.code_for(pending.seed, 4000//30)
            self.assertEqual(len(supervised.confirm(self.directory, pending, password, code, key)), 10)
            clock.return_value += 30
            issued = sessions.login(self.directory, 'test-master', password, totp.code_for(pending.seed, clock.return_value//30), key)
            self.assertEqual(issued['scope'], 'PASSWORD_CHANGE_REQUIRED')
