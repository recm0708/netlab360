"""Validamos renovación sin pérdida del factor anterior y proyección privada de auditoría."""
import base64
import unittest
from urllib.parse import parse_qs, urlsplit

import test_s08_identity_sessions as fixture
from netlab360_accounts_candidate import identity_rotation as rotation, identity_audit as audit
from netlab360_accounts_candidate import identity_mfa as mfa, identity_totp as totp, identity_sessions as sessions, identity_profiles as profiles


class RotationTests(unittest.TestCase):
    """Reutilizamos la preparación sintética sin heredar pruebas ya aceptadas."""
    P, Q, M = fixture.SessionProfileTests.P, fixture.SessionProfileTests.Q, fixture.SessionProfileTests.M
    setUp = fixture.SessionProfileTests.setUp
    rows = fixture.SessionProfileTests.rows
    fresh = fixture.SessionProfileTests.fresh
    login_master = fixture.SessionProfileTests.login_master
    ordinary = fixture.SessionProfileTests.ordinary

    def begin(self, grant):
        """Preparar renovación maestra con reautenticación y extraer semilla solo en el fixture."""
        pending = rotation.start(self.directory, grant['token'], grant['csrf_token'], self.P, self.fresh(), self.key)
        self.assertIsNotNone(pending)
        data = parse_qs(urlsplit(pending.uri).query)
        return pending, base64.b32decode(data['secret'][0])

    def test_uri_and_redaction(self):
        grant = self.login_master()
        pending, seed = self.begin(grant)
        parsed = urlsplit(pending.uri)
        fields = parse_qs(parsed.query)
        self.assertEqual((parsed.scheme, parsed.netloc, parsed.path), ('otpauth','totp','/NETLAB360:test-master'))
        self.assertEqual((fields['digits'],fields['period'],fields['issuer']), (['6'],['30'],['NETLAB360']))
        self.assertEqual(len(seed), 20)
        self.assertNotIn(fields['secret'][0], repr(pending))

    def test_rotation_atomic(self):
        grant = self.login_master()
        before = self.rows('SELECT encrypted_seed FROM identity_mfa')
        old_codes = self.rows('SELECT digest FROM identity_recovery')
        pending, seed = self.begin(grant)
        self.assertEqual(self.rows('SELECT encrypted_seed FROM identity_mfa'), before)
        self.assertIsNone(rotation.confirm(self.directory,grant['token'],grant['csrf_token'],'wrong',self.fresh(seed),self.key))
        self.assertEqual(self.rows('SELECT encrypted_seed FROM identity_mfa'),before)
        codes = rotation.confirm(self.directory,grant['token'],grant['csrf_token'],self.P,self.fresh(seed),self.key)
        self.assertEqual(len(codes),10)
        self.assertNotEqual(self.rows('SELECT digest FROM identity_recovery'),old_codes)
        self.assertIsNone(sessions.resume(self.directory,grant['token']))
        self.assertIsNone(sessions.login(self.directory,self.M,self.P,self.fresh(),self.key))
        self.assertIsNotNone(sessions.login(self.directory,self.M,self.P,self.fresh(seed),self.key))

    def test_cancel_and_repeated_start(self):
        grant = self.login_master()
        first, seed = self.begin(grant)
        second, seed2 = self.begin(grant)
        self.assertNotEqual(seed,seed2)
        self.assertTrue(rotation.cancel(self.directory,grant['token'],grant['csrf_token']))
        self.assertIsNone(rotation.confirm(self.directory,grant['token'],grant['csrf_token'],self.P,self.fresh(seed2),self.key))
        self.assertIsNotNone(sessions.login(self.directory,self.M,self.P,self.fresh(),self.key))

    def test_logout_discards_pending(self):
        grant = self.login_master()
        self.begin(grant)
        self.assertTrue(sessions.logout(self.directory,grant['token'],grant['csrf_token']))
        self.assertEqual(self.rows('SELECT count(*) FROM identity_mfa_rotation'),[(0,)])

    def test_csrf_and_temporary(self):
        grant = self.login_master()
        self.assertIsNone(rotation.start(self.directory,grant['token'],'bad',self.P,self.fresh(),self.key))
        user = self.ordinary(force=True)
        self.assertIsNone(rotation.start(self.directory,user['token'],user['csrf_token'],self.P,None,self.key))

    def test_optional_enrollment(self):
        grant = self.ordinary()
        pending = rotation.start(self.directory,grant['token'],grant['csrf_token'],self.P,None,self.key)
        self.assertIsNotNone(pending)
        seed = base64.b32decode(parse_qs(urlsplit(pending.uri).query)['secret'][0])
        self.assertEqual(len(rotation.confirm(self.directory,grant['token'],grant['csrf_token'],self.P,self.fresh(seed),self.key)),10)
        self.assertIsNone(sessions.login(self.directory,'test-view',self.P,None,self.key))
        self.assertIsNotNone(sessions.login(self.directory,'test-view',self.P,self.fresh(seed),self.key))

    def test_audit_scope_and_redaction(self):
        grant = self.ordinary()
        master = self.login_master()
        self.assertIsNone(audit.read(self.directory,grant['token'],global_view=True))
        own = audit.read(self.directory,grant['token'])
        self.assertTrue(own)
        self.assertTrue(all('test-view' in (r['actor'],r['target']) for r in own))
        all_rows = audit.read(self.directory,master['token'],global_view=True)
        self.assertTrue(any(r['target']=='test-view' for r in all_rows))
        self.assertTrue(all(set(r)=={'id','event','observed_at_utc','actor','target'} for r in all_rows))
        self.assertEqual(len(audit.read(self.directory,master['token'],global_view=True,limit=1)),1)
        with self.assertRaises(ValueError):
            audit.read(self.directory,master['token'],limit=101)

    def test_profile_field_events(self):
        grant = self.ordinary()
        profiles.update_self(self.directory,grant['token'],grant['csrf_token'],display_name='Nombre sintetico',email='test@example.invalid',theme='dark')
        records = audit.read(self.directory,grant['token'])
        kinds = {r['event'] for r in records}
        self.assertTrue({'PROFILE_NAME_UPDATED','PROFILE_EMAIL_UPDATED','PROFILE_THEME_UPDATED'} <= kinds)
        self.assertNotIn('test@example.invalid',str(records))
        self.assertNotIn('Nombre sintetico',str(records))
