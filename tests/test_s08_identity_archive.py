"""Validamos la migración y retiro únicamente en bases temporales sintéticas."""
from contextlib import closing
import os
import sqlite3
import unittest

import test_s08_identity_accounts as fixture
from netlab360_accounts_candidate import identity_archive as archive, identity_accounts as accounts, storage


# Contrastamos la migración al esquema de archivado, la conservación de trazabilidad y la revocación de autenticación mediante cuentas sintéticas.
@unittest.skipIf(os.geteuid() == 0, 'La persistencia exige usuario no root')
class ArchiveTests(unittest.TestCase):
    P, Q, M = fixture.AccountTests.P, fixture.AccountTests.Q, fixture.AccountTests.M
    setUp = fixture.AccountTests.setUp
    rows = fixture.AccountTests.rows
    fresh = fixture.AccountTests.fresh
    admin_call = fixture.AccountTests.admin_call
    create = fixture.AccountTests.create
    enroll = fixture.AccountTests.enroll
    session = fixture.AccountTests.session

    def test_migration_preserves_accounts_and_is_idempotent(self):
        self.create('test-view', 'VIEWER')
        counts = self.rows('SELECT count(*) FROM users')
        self.assertEqual(archive.migrate_v5(self.directory), {'schema_version': 5, 'archived': 0})
        self.assertEqual(archive.migrate_v5(self.directory), {'schema_version': 5, 'archived': 0})
        self.assertEqual(self.rows('SELECT count(*) FROM users'), counts)
        self.assertEqual(self.rows("SELECT count(*) FROM audit_events WHERE event_type='STORAGE_MIGRATED'"), [(4,)])

    # Comprobamos que archivar una cuenta preserve su historia y retire sus datos activos de autenticación sin eliminar los registros asociados.
    def test_archive_preserves_history_and_revokes_authentication(self):
        self.create('test-view', 'VIEWER')
        self.enroll('test-view')
        self.session('test-view')
        before = self.rows("SELECT password_digest FROM users WHERE username='test-view'")
        with closing(storage._connect(self.path, readonly=False)) as db:
            db.execute("UPDATE profiles SET display_name='Synthetic',email='synthetic@example.invalid' WHERE username='test-view'")
            db.execute("INSERT INTO jobs VALUES ('test-job','test.ping.short','test-view','2026-01-01','SUCCEEDED',NULL,NULL)")
        archive.migrate_v5(self.directory)
        self.assertTrue(self.admin_call(archive.archive_account, 'test-view'))
        self.assertEqual(self.rows("SELECT enabled FROM users WHERE username='test-view'"), [(0,)])
        self.assertNotEqual(self.rows("SELECT password_digest FROM users WHERE username='test-view'"), before)
        self.assertEqual(self.rows("SELECT role,actor FROM identity_archive WHERE username='test-view'"), [('VIEWER',self.M)])
        self.assertEqual(self.rows("SELECT display_name,email FROM profiles WHERE username='test-view'"), [('', '')])
        self.assertEqual(self.rows("SELECT count(*) FROM jobs WHERE actor_id='test-view'"), [(1,)])
        self.assertEqual(self.rows("SELECT count(*) FROM audit_events WHERE event_type='ACCOUNT_ARCHIVED'"), [(1,)])
        for table in ('sessions','identity_mfa','identity_recovery','identity_password_changes'):
            self.assertEqual(self.rows(f"SELECT count(*) FROM {table} WHERE username='test-view'"), [(0,)])
        self.assertFalse(self.admin_call(archive.archive_account, 'test-view'))
        with closing(storage._connect(self.path, readonly=False)) as db:
            for sql in (
                "UPDATE users SET enabled=1 WHERE username='test-view'",
                "DELETE FROM users WHERE username='test-view'",
                "UPDATE identity_roles SET application_role='OPERATOR' WHERE username='test-view'",
                "DELETE FROM identity_archive WHERE username='test-view'",
                "INSERT INTO identity_password_changes VALUES ('test-view')",
            ):
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(sql)
            archive.validate(db)

    def test_v5_sessions_jobs_and_custody(self):
        from netlab360_accounts_candidate import identity_sessions as sessions, identity_custody as custody, identity_storage as persistence, jobs
        self.create('test-op','OPERATOR')
        # La cuenta se creó con cambio obligatorio; lo completamos antes de autenticarnos.
        self.assertTrue(accounts.change_password(self.directory,'test-op',self.P,None,self.key,self.Q))
        archive.migrate_v5(self.directory)
        self.assertEqual(persistence.inspect(self.directory)['schema_version'],5)
        grant = sessions.login(self.directory,'test-op',self.Q,None,self.key)
        self.assertEqual(grant['scope'],'FULL')
        with jobs.transaction(self.directory) as db:
            self.assertEqual(jobs.operator(db,'test-op',auth=(grant['token'],grant['csrf_token']),write=True),'OPERATOR')
        backup = self.directory.parent / 'backup-v5'
        self.assertEqual(custody.snapshot(self.directory,backup,self.key)['schema_version'],5)
        self.assertTrue(self.admin_call(archive.archive_account,'test-op'))
        self.assertIsNone(sessions.resume(self.directory,grant['token']))
        self.assertIsNone(sessions.login(self.directory,'test-op',self.Q,None,self.key))

    def test_reject_self_bad_credentials_and_active_work(self):
        self.create('test-view', 'VIEWER')
        with closing(storage._connect(self.path, readonly=False)) as db:
            db.execute("INSERT INTO jobs VALUES ('test-job','test.ping.short','test-view','2026-01-01','RUNNING',NULL,NULL)")
        archive.migrate_v5(self.directory)
        self.assertFalse(archive.archive_account(self.directory,self.M,'incorrect',self.fresh(),self.key,'test-view'))
        self.assertFalse(self.admin_call(archive.archive_account, self.M))
        self.assertFalse(self.admin_call(archive.archive_account, 'test-view'))
        self.assertEqual(self.rows('SELECT count(*) FROM identity_archive'), [(0,)])
        self.assertEqual(self.rows("SELECT enabled FROM users WHERE username='test-view'"), [(1,)])
