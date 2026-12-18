"""Comprobamos restablecimiento delegado y bootstrap temporal sin cuentas reales."""
import os
import unittest
import test_s08_identity_accounts as fixture

accounts, mfa = fixture.accounts, fixture.mfa


@unittest.skipIf(os.geteuid() == 0, 'La persistencia exige usuario no root')
class ResetTests(unittest.TestCase):
    """Reutilizamos el montaje sintético sin heredar pruebas anteriores."""
    P, Q, M = fixture.AccountTests.P, fixture.AccountTests.Q, fixture.AccountTests.M
    setUp = fixture.AccountTests.setUp
    rows = fixture.AccountTests.rows
    fresh = fixture.AccountTests.fresh
    admin_call = fixture.AccountTests.admin_call
    enroll = fixture.AccountTests.enroll
    create = fixture.AccountTests.create

    def setup_admin(self):
        """Crear un ADMIN confirmado con contraseña permanente."""
        result = accounts.provision_account(self.directory,self.M,self.P,self.fresh(),self.key,
                                            'test-admin','ADMIN',mode='manual',initial_password=self.P)
        self.assertIsNotNone(result)
        return self.enroll('test-admin')

    def reset(self, target, **kw):
        """Reautenticar al MASTER con contador fresco por operación."""
        return accounts.reset_with_mode(self.directory,self.M,self.P,self.fresh(),self.key,target,**kw)

    def test_master_admin_warning_and_change(self):
        seed = self.setup_admin()
        self.assertIsNone(self.reset('test-admin',mode='manual',initial_password='abc'))
        result = self.reset('test-admin',mode='manual',initial_password='abc',acknowledge_exception=True,force_change=False)
        self.assertTrue(result.must_change)
        self.assertEqual(self.rows("SELECT confirmed FROM identity_mfa WHERE username='test-admin'"),[(1,)])
        with self.assertRaises(ValueError):
            accounts.change_password(self.directory,'test-admin','abc',self.fresh(seed),self.key,'def')
        self.assertTrue(accounts.change_password(self.directory,'test-admin','abc',self.fresh(seed),self.key,self.Q))

    def test_random_reset_forces_change(self):
        self.setup_admin()
        result = self.reset('test-admin',mode='random',force_change=False)
        self.assertTrue(result.must_change)
        self.assertEqual(len(result.generated_password),24)
        self.assertNotIn(result.generated_password,repr(result))
        self.assertNotIn(result.generated_password,str(self.rows('SELECT details_json FROM audit_events')))

    def test_master_self_policy_and_no_delegated_reset(self):
        self.assertIsNone(self.reset(self.M,mode='manual',initial_password='abc',acknowledge_exception=True))
        with self.assertRaises(ValueError):
            accounts.change_password(self.directory,self.M,self.P,self.fresh(),self.key,'abc')

    def test_manual_compliant_reset(self):
        self.create('test-view','VIEWER')
        result = self.reset('test-view',mode='manual',initial_password=self.Q,force_change=False)
        self.assertFalse(result.must_change)
        self.assertIsNone(result.generated_password)
        self.assertEqual(self.rows("SELECT count(*) FROM identity_password_changes WHERE username='test-view'"),[(0,)])

    def test_admin_cannot_reset_master(self):
        seed = self.setup_admin()
        self.assertIsNone(accounts.reset_with_mode(self.directory,'test-admin',self.P,self.fresh(seed),self.key,self.M,mode='random'))


@unittest.skipIf(os.geteuid() == 0, 'La persistencia exige usuario no root')
class BootstrapTests(unittest.TestCase):
    """Una base sintética recién migrada permite comprobar el alta inicial."""
    # Creamos una base nueva y comprobamos que el bootstrap genera una contraseña conforme, conserva MASTER deshabilitado hasta confirmar MFA y exige cambiar la contraseña.
    def test_generated_master(self):
        import tempfile
        from pathlib import Path
        from contextlib import closing
        # Preparamos un almacenamiento migrado y un factor sintético para
        # contrastar la recuperación administrativa sin usar identidades
        # reales.
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)/'estado'
            storage = accounts.persistence.storage
            storage.initialize(directory)
            storage.migrate(directory)
            storage.migrate_v3(directory)
            accounts.persistence.migrate_v4(directory)
            key = b'k'*32
            password, seed = mfa.bootstrap_generated_master(directory,'test-master',key)
            self.assertEqual(len(password),24)
            self.assertTrue(accounts.passwords.meets_policy('test-master',password))
            with closing(storage._connect(directory/storage.DB_NAME,readonly=True)) as db:
                self.assertEqual(db.execute("SELECT enabled FROM users WHERE username='test-master'").fetchone(),(0,))
                self.assertEqual(db.execute('SELECT username FROM identity_password_changes').fetchall(),[('test-master',)])
            self.assertIsNotNone(seed)
