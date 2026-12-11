"""Validamos sesiones y perfiles con cuentas sintéticas y reloj controlado."""
from contextlib import closing
from io import BytesIO
import os
import unittest

from PIL import Image, PngImagePlugin
import test_s08_identity_accounts as fixture
from netlab360_accounts_candidate import identity_accounts as accounts, identity_mfa as mfa
from netlab360_accounts_candidate import identity_sessions as sessions, identity_profiles as profiles, storage


@unittest.skipIf(os.geteuid() == 0, 'La persistencia exige usuario no root')
class SessionProfileTests(unittest.TestCase):
    """Reutilizamos la base temporal de cuentas sin incorporar sus tests por herencia."""
    P, Q, M = fixture.AccountTests.P, fixture.AccountTests.Q, fixture.AccountTests.M
    setUp = fixture.AccountTests.setUp
    rows = fixture.AccountTests.rows
    fresh = fixture.AccountTests.fresh
    admin_call = fixture.AccountTests.admin_call
    create = fixture.AccountTests.create
    enroll = fixture.AccountTests.enroll

    def login_master(self):
        """Consumir un contador nuevo para emitir una sesión maestra completa."""
        return sessions.login(self.directory,self.M,self.P,self.fresh(),self.key)

    def ordinary(self, name='test-view', role='VIEWER', force=False):
        """Provisionar una cuenta de prueba y autenticarla sin MFA opcional."""
        result = accounts.provision_account(self.directory,self.M,self.P,self.fresh(),self.key,name,role,
                                            mode='manual',initial_password=self.P,force_change=force)
        self.assertIsNotNone(result)
        return sessions.login(self.directory,name,self.P,None,self.key)

    def test_mfa_and_replay(self):
        self.assertIsNone(sessions.login(self.directory,self.M,self.P,None,self.key))
        code = self.fresh()
        grant = sessions.login(self.directory,self.M,self.P,code,self.key)
        self.assertTrue(grant['mfa_verified'])
        self.assertEqual(grant['scope'],'FULL')
        self.assertIsNone(sessions.login(self.directory,self.M,self.P,code,self.key))
        self.assertIsNotNone(sessions.resolve(self.directory,grant['token'],'accounts:create'))

    def test_temporary_scope_and_password_revocation(self):
        grant = self.ordinary(force=True)
        self.assertEqual(grant['scope'],'PASSWORD_CHANGE_REQUIRED')
        for permission in ('home:read','network:read','profile:write:self','rag:query'):
            self.assertIsNone(sessions.resolve(self.directory,grant['token'],permission))
        self.assertIsNotNone(sessions.resolve(self.directory,grant['token'],'password:change:self',csrf=grant['csrf_token'],require_csrf=True))
        self.assertTrue(accounts.change_password(self.directory,'test-view',self.P,None,self.key,self.Q))
        self.assertIsNone(sessions.resume(self.directory,grant['token']))
        self.assertEqual(sessions.login(self.directory,'test-view',self.Q,None,self.key)['scope'],'FULL')

    def test_legacy_without_context_denied(self):
        grant = self.ordinary()
        with mfa.transaction(self.directory) as db:
            db.execute('DELETE FROM identity_session_context')
        self.assertIsNone(sessions.resume(self.directory,grant['token']))
        self.assertEqual(self.rows('SELECT count(*) FROM sessions'),[(1,)])

    def test_permissions_by_role(self):
        grant = self.ordinary(role='SUPPORT')
        self.assertIsNotNone(sessions.resolve(self.directory,grant['token'],'probes:limited'))
        for permission in ('probes:execute','rfcs:create','accounts:create','network:mutate','root:execute'):
            self.assertIsNone(sessions.resolve(self.directory,grant['token'],permission))

    def test_csrf_and_single_session(self):
        grant = self.ordinary()
        self.assertFalse(sessions.logout(self.directory,grant['token'],'invalid'))
        another = sessions.login(self.directory,'test-view',self.P,None,self.key)
        self.assertIsNone(sessions.resume(self.directory,grant['token']))
        self.assertTrue(sessions.logout(self.directory,another['token'],another['csrf_token']))
        self.assertEqual(self.rows('SELECT count(*) FROM identity_session_context'),[(0,)])

    def test_timeout_and_touch(self):
        grant = self.ordinary()
        self.assertEqual(grant["warning_at"] - grant["server_now"], 240)
        self.assertEqual(grant["expires_at"] - grant["server_now"], 300)
        self.clock.return_value += 241
        unchanged = sessions.touch(self.directory,grant['token'],grant['csrf_token'])
        self.assertEqual(unchanged['expires_at'],grant['expires_at'])
        changed = sessions.touch(self.directory,grant['token'],grant['csrf_token'],confirmed=True)
        self.assertGreater(changed['expires_at'],grant['expires_at'])
        self.clock.return_value = changed['expires_at']
        self.assertIsNone(sessions.resume(self.directory,grant['token']))

    def test_restricted_recovery_once(self):
        # El fixture confirma MASTER y conserva solo verificadores; creamos un código sintético controlado.
        code = 'ab'*16
        with mfa.transaction(self.directory) as db:
            db.execute('INSERT INTO identity_recovery VALUES (?,?)',(self.M,mfa._recovery_digest(code)))
        grant = sessions.login(self.directory,self.M,self.P,code,self.key,recovery=True)
        self.assertEqual(grant['scope'],'RECOVERY_REQUIRED')
        self.assertFalse(grant['mfa_verified'])
        self.assertIsNone(sessions.resolve(self.directory,grant['token'],'accounts:create'))
        self.assertIsNone(sessions.login(self.directory,self.M,self.P,code,self.key,recovery=True))
        self.assertTrue(sessions.logout(self.directory,grant['token'],grant['csrf_token']))

    def test_disable_revokes_context(self):
        grant = self.ordinary()
        self.assertTrue(self.admin_call(accounts.set_account_enabled,'test-view',False))
        self.assertIsNone(sessions.resume(self.directory,grant['token']))
        self.assertEqual(self.rows('SELECT count(*) FROM identity_session_context'),[(0,)])

    def test_own_profile_and_theme(self):
        first = self.ordinary()
        second = self.ordinary('other-view')
        self.assertIsNone(profiles.update_self(self.directory,first['token'],'bad',display_name='Name',email='',theme='dark'))
        result = profiles.update_self(self.directory,first['token'],first['csrf_token'],display_name=' Persona ',email='example@example.invalid',theme='dark')
        self.assertEqual((result['display_name'],result['theme']),('Persona','dark'))
        self.assertEqual(profiles.read_self(self.directory,second['token'])['display_name'],'')
        self.assertNotIn('example@example.invalid',str(self.rows('SELECT details_json FROM audit_events')))

    def test_profile_invalid_and_restricted(self):
        grant = self.ordinary(force=True)
        self.assertIsNone(profiles.read_self(self.directory,grant['token']))
        with self.assertRaises(ValueError):
            profiles.update_self(self.directory,grant['token'],grant['csrf_token'],display_name='x\n',email='',theme='dark')
        with self.assertRaises(ValueError):
            profiles.update_self(self.directory,grant['token'],grant['csrf_token'],display_name='x',email='',theme='other')

    def test_photo_normalization_and_isolation(self):
        first = self.ordinary()
        second = self.ordinary('other-view')
        image = BytesIO(); info = PngImagePlugin.PngInfo(); info.add_text('private','synthetic metadata')
        Image.new('RGB',(400,300),'red').save(image,format='PNG',pnginfo=info)
        self.assertTrue(profiles.set_photo(self.directory,first['token'],first['csrf_token'],image.getvalue()))
        result = profiles.read_photo(self.directory,first['token'])
        with Image.open(BytesIO(result)) as clean:
            self.assertEqual(clean.size,(256,192)); self.assertNotIn('private',clean.info)
        self.assertIsNone(profiles.read_photo(self.directory,second['token']))
        self.assertTrue(profiles.set_photo(self.directory,first['token'],first['csrf_token'],None))
        self.assertIsNone(profiles.read_photo(self.directory,first['token']))

    def test_photo_invalid_and_session_listing(self):
        grant = self.ordinary()
        for bad in (b'<svg/>',b'x'*(profiles.MAX_UPLOAD+1)):
            with self.assertRaises(ValueError):
                profiles.set_photo(self.directory,grant['token'],grant['csrf_token'],bad)
        rows = sessions.list_self(self.directory,grant['token'])
        self.assertEqual(len(rows),1)
        self.assertNotIn(grant['token'],str(rows))
        self.assertNotIn(grant['csrf_token'],str(rows))
