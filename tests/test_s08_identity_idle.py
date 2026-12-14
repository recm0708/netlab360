"""Política v6: migración, vigencia, reautenticación y denegaciones sobre cuentas sintéticas."""
from contextlib import closing
import os
import unittest

import test_s08_identity_sessions as fixture
from netlab360_accounts_candidate import identity_accounts as accounts, identity_archive as archive
from netlab360_accounts_candidate import identity_idle as idle, identity_sessions as sessions, identity_storage as persistence, storage


@unittest.skipIf(os.geteuid()==0,'La persistencia exige usuario no root')
class IdleTests(unittest.TestCase):
    """Reutilizar el reloj controlado y las identidades sintéticas sin heredar otras pruebas."""
    P,Q,M = fixture.SessionProfileTests.P,fixture.SessionProfileTests.Q,fixture.SessionProfileTests.M
    setUp = fixture.SessionProfileTests.setUp
    ordinary = fixture.SessionProfileTests.ordinary
    fresh = fixture.SessionProfileTests.fresh
    rows = fixture.SessionProfileTests.rows

    def migrate(self):
        archive.migrate_v5(self.directory)
        self.assertEqual(idle.migrate_v6(self.directory)['schema_version'],6)
        self.assertEqual(idle.migrate_v6(self.directory)['schema_version'],6)

    def master(self):
        return sessions.login(self.directory,self.M,self.P,self.fresh(),self.key)

    def update(self, grant, target, seconds, password=None, code=None):
        return idle.set_policy(self.directory,grant['username'],password or self.P,code or self.fresh(),self.key,target,seconds,_binding=(grant['token'],grant['csrf_token']))

    def test_migration_preserves_session(self):
        viewer=self.ordinary()
        archive.migrate_v5(self.directory)
        self.assertEqual(idle.migrate_v6(self.directory)['schema_version'],6)
        current=sessions.resume(self.directory,viewer['token'])
        self.assertEqual(current['expires_at'],viewer['expires_at'])
        self.assertEqual(self.rows('SELECT count(*) FROM identity_last_activity'),[(1,)])

    def test_master_policy_and_active_deadline(self):
        self.migrate()
        viewer=self.ordinary()
        master=self.master()
        self.assertTrue(self.update(master,'test-view',600))
        active=sessions.resume(self.directory,viewer['token'])
        self.assertEqual(active['expires_at']-viewer['expires_at'],360)
        self.assertEqual(active['absolute_expires_at'],viewer['absolute_expires_at'])
        self.assertTrue(self.update(master,self.M,480))
        self.assertEqual(self.rows("SELECT count(*) FROM audit_events WHERE event_type='SESSION_IDLE_POLICY_CHANGED'"),[(2,)])
        self.assertTrue(self.update(master,'test-view',120))
        self.assertEqual(sessions.resume(self.directory,viewer['token'])['expires_at'],viewer['expires_at']-120)

    # Comprobamos que ampliar la política no revive sesiones expiradas y que consultar el plazo no renueva actividad, a diferencia de touch.
    def test_expired_not_reactivated_and_polling_readonly(self):
        self.migrate()
        viewer=self.ordinary()
        master=self.master()
        self.assertTrue(self.update(master,self.M,1800))
        self.clock.return_value=viewer['expires_at']
        self.assertIsNone(sessions.resume(self.directory,viewer['token']))
        self.assertTrue(self.update(master,'test-view',600))
        self.assertIsNone(sessions.resume(self.directory,viewer['token']))
        current=sessions.login(self.directory,'test-view',self.P,None,self.key)
        self.assertEqual(current['warning_at']-current['server_now'],600)
        self.clock.return_value+=60
        self.assertEqual(sessions.resume(self.directory,current['token'])['expires_at'],current['expires_at'])
        renewed=sessions.touch(self.directory,current['token'],current['csrf_token'])
        self.assertEqual(renewed['expires_at'],current['expires_at']+60)

    def test_denials_and_bounds(self):
        self.migrate()
        viewer=self.ordinary()
        master=self.master()
        for value in (True,0,121,1801,'600'):
            self.assertFalse(self.update(master,'test-view',value))
        self.assertFalse(self.update(viewer,'test-view',600))
        self.assertFalse(self.update(master,'test-view',600,password='wrong'))
        self.assertEqual(self.rows('SELECT count(*) FROM identity_idle_policy'),[(0,)])

    # Ejercitamos alcance de ADMIN y reautenticación TOTP de un solo uso antes de modificar políticas propias o delegadas.
    def test_admin_scope_and_reauthentication(self):
        self.migrate()
        self.ordinary()
        master=self.master()
        result=accounts.provision_account(self.directory,self.M,self.P,self.fresh(),self.key,
                                          'test-admin','ADMIN',mode='manual',initial_password=self.P)
        self.assertIsNotNone(result)
        seed=accounts.start_enrollment(self.directory,'test-admin',self.P,self.key)
        self.assertIsNotNone(accounts.confirm_enrollment(self.directory,'test-admin',self.P,self.fresh(seed),self.key))
        admin=sessions.login(self.directory,'test-admin',self.P,self.fresh(seed),self.key)
        self.assertIsNotNone(admin)
        self.assertFalse(idle.set_policy(self.directory,'test-admin',self.P,self.fresh(seed),self.key,self.M,600,_binding=(admin['token'],admin['csrf_token'])))
        self.assertFalse(idle.set_policy(self.directory,'test-admin',self.P,None,self.key,'test-view',600,_binding=(admin['token'],admin['csrf_token'])))
        code=self.fresh(seed)
        self.assertTrue(idle.set_policy(self.directory,'test-admin',self.P,code,self.key,'test-admin',600,_binding=(admin['token'],admin['csrf_token'])))
        self.assertFalse(idle.set_policy(self.directory,'test-admin',self.P,code,self.key,'test-view',600,_binding=(admin['token'],admin['csrf_token'])))
        self.assertTrue(idle.set_policy(self.directory,'test-admin',self.P,self.fresh(seed),self.key,'test-view',600,_binding=(admin['token'],admin['csrf_token'])))

    def test_archive_removes_policy_and_clock(self):
        self.migrate()
        self.ordinary()
        master=self.master()
        self.assertTrue(self.update(master,'test-view',600))
        self.assertTrue(archive.archive_account(self.directory,self.M,self.P,self.fresh(),self.key,'test-view',_binding=(master['token'],master['csrf_token'])))
        self.assertEqual(self.rows('SELECT count(*) FROM identity_idle_policy'),[(0,)])
        self.assertEqual(persistence.inspect(self.directory)['schema_version'],6)
