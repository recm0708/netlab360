"""Probamos la política de contraseñas y el alta delegada en bases sintéticas."""
import unittest
import os
import string
import test_s08_identity_accounts as fixture

accounts = fixture.accounts
passwords = accounts.passwords
mfa = fixture.mfa


class PasswordPolicyTests(unittest.TestCase):
    """Verificamos límites sin derivaciones ni almacenamiento real."""
    def test_generation(self):
        values = [passwords.generate() for _ in range(32)]
        self.assertEqual(len(set(values)), 32)
        for value in values:
            self.assertEqual(len(value), 24)
            self.assertTrue(all(any(c in group for c in value) for group in passwords.GROUPS))

    def test_bounds_and_phrase(self):
        self.assertTrue(passwords.meets_policy('example-user', 'frase larga con espacios y ñ'))
        self.assertFalse(passwords.meets_policy('example-user', 'corta'))
        self.assertFalse(passwords.meets_policy('long-example-user', 'LONG-EXAMPLE-USER'))
        for value in ('', '   ', 'abc\nxyz', 'x'*129, '😀'*65):
            with self.assertRaises(ValueError):
                passwords.validate_input(value)


@unittest.skipIf(os.geteuid() == 0, 'La persistencia exige usuario no root')
class ProvisionTests(unittest.TestCase):
    """Reutilizamos el montaje del MASTER confirmado, sin heredar sus casos de prueba."""
    P, Q, M = fixture.AccountTests.P, fixture.AccountTests.Q, fixture.AccountTests.M
    setUp = fixture.AccountTests.setUp
    rows = fixture.AccountTests.rows
    fresh = fixture.AccountTests.fresh
    admin_call = fixture.AccountTests.admin_call
    enroll = fixture.AccountTests.enroll
    create = fixture.AccountTests.create

    def provision(self, user, role, **kwargs):
        """Enviar un factor fresco para cada intento del administrador."""
        return accounts.provision_account(self.directory,self.M,self.P,self.fresh(),self.key,user,role,**kwargs)

    def test_manual_permanent(self):
        result = self.provision('test-view','VIEWER',mode='manual',initial_password=self.P)
        self.assertFalse(result.must_change)
        self.assertIsNone(result.generated_password)
        self.assertEqual(self.rows('SELECT count(*) FROM identity_password_changes'),[(0,)])

    def test_manual_exception_and_change(self):
        result = self.provision('test-view','VIEWER',mode='manual',initial_password='abc')
        self.assertTrue(result.must_change)
        self.assertEqual(self.rows('SELECT count(*) FROM identity_password_changes'),[(1,)])
        with self.assertRaises(ValueError):
            accounts.change_password(self.directory,'test-view','abc',None,self.key,'def')
        self.assertTrue(accounts.change_password(self.directory,'test-view','abc',None,self.key,self.Q))
        self.assertEqual(self.rows('SELECT count(*) FROM identity_password_changes'),[(0,)])

    def test_random_one_time_result(self):
        result = self.provision('test-view','VIEWER',mode='random')
        self.assertTrue(result.must_change)
        self.assertEqual(len(result.generated_password),24)
        self.assertNotIn(result.generated_password,repr(result))
        self.assertNotIn(result.generated_password,str(self.rows('SELECT details_json FROM audit_events')))
        self.assertTrue(accounts.change_password(self.directory,'test-view',result.generated_password,None,self.key,self.Q))

    def test_privileged_manual_and_mfa(self):
        with self.assertRaises(ValueError):
            self.provision('test-admin','ADMIN',mode='manual',initial_password='abc')
        result = self.provision('test-admin','ADMIN',mode='manual',initial_password=self.P)
        self.assertFalse(result.must_change)
        self.assertEqual(self.rows("SELECT enabled FROM users WHERE username='test-admin'"),[(0,)])
        self.assertEqual(self.rows('SELECT count(*) FROM identity_admin_enrollment'),[(1,)])

    def test_delegation_and_mode(self):
        self.create('test-view','VIEWER')
        self.assertIsNone(accounts.provision_account(self.directory,'test-view',self.P,None,self.key,'other-view','VIEWER',mode='random'))
        with self.assertRaises(ValueError):
            self.provision('other-view','VIEWER',mode='random',initial_password=self.P)
        self.assertEqual(self.rows('SELECT count(*) FROM users'),[(2,)])

    def test_temporary_role_promotion_denied(self):
        self.create('test-view','VIEWER')
        self.enroll('test-view')
        self.assertFalse(self.admin_call(accounts.assign_role,'test-view','ADMIN'))

    def test_manual_force_change_and_audit(self):
        result = self.provision('test-view','VIEWER',mode='manual',initial_password=self.P,force_change=True)
        self.assertTrue(result.must_change)
        self.assertIsNone(result.generated_password)
        self.assertNotIn(self.P,str(self.rows('SELECT details_json FROM audit_events')))

    def test_admin_delegated_exception(self):
        self.provision('test-admin','ADMIN',mode='manual',initial_password=self.P)
        seed = self.enroll('test-admin')
        result = accounts.provision_account(self.directory,'test-admin',self.P,self.fresh(seed),self.key,'test-view','VIEWER',mode='manual',initial_password='abc')
        self.assertTrue(result.must_change)
        self.assertIsNone(accounts.provision_account(self.directory,'test-admin',self.P,self.fresh(seed),self.key,'other-admin','ADMIN',mode='random'))
