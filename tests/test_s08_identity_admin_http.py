"""Probamos administración HTTP y QR local con identidades sintéticas, sin listeners."""
import base64
from io import BytesIO
import unittest
from urllib.parse import parse_qs, urlsplit

from PIL import Image
import test_s08_identity_http as fixture
from netlab360_accounts_candidate import identity_accounts as accounts, identity_qr as qr
from netlab360_accounts_candidate import identity_sessions as sessions


class AdminHttpTests(unittest.TestCase):
    """Reutilizamos la preparación aislada sin heredar pruebas de otra clase."""
    P, Q, M = fixture.IdentityHttpTests.P, fixture.IdentityHttpTests.Q, fixture.IdentityHttpTests.M
    rows = fixture.IdentityHttpTests.rows
    fresh = fixture.IdentityHttpTests.fresh
    ordinary = fixture.IdentityHttpTests.ordinary
    create = fixture.IdentityHttpTests.create
    admin_call = fixture.IdentityHttpTests.admin_call
    setUp = fixture.IdentityHttpTests.setUp
    post = fixture.IdentityHttpTests.post
    login = fixture.IdentityHttpTests.login

    def master(self):
        return self.login(self.M, code=self.fresh())

    def action(self, grant, path, **fields):
        return self.post('/accounts'+path, {'password': self.P, 'code': self.fresh(), **fields}, csrf=grant['csrf_token'])

    def test_list_and_denial(self):
        self.ordinary()
        self.login('test-view')
        self.assertEqual(self.client.get(fixture.PREFIX+'/accounts').status_code,403)
        grant = self.master()
        result = self.client.get(fixture.PREFIX+'/accounts?limit=1').json()
        self.assertEqual(len(result['accounts']),1)
        self.assertIsNotNone(result['next_after'])
        self.assertNotIn('password_digest',str(result))
        self.assertNotIn('encrypted_seed',str(result))

    def test_random_create_and_restricted(self):
        grant = self.master()
        result = self.action(grant,'',username='new-view',role='VIEWER',mode='random')
        self.assertEqual(result.status_code,201)
        data = result.json()
        self.assertTrue(data['must_change'])
        self.assertEqual(len(data['generated_password']),24)
        self.assertEqual(result.headers['cache-control'],'no-store')
        self.assertEqual(self.login('new-view',password=data['generated_password'])['scope'],'PASSWORD_CHANGE_REQUIRED')
        self.assertEqual(self.client.get(fixture.PREFIX+'/accounts').status_code,403)

    def test_manual_warning_and_csrf(self):
        grant = self.master()
        fields = {'username':'new-view','role':'VIEWER','mode':'manual','initial_password':'short'}
        self.assertEqual(self.action(grant,'',**fields).status_code,400)
        self.assertEqual(self.post('/accounts',{'password':self.P,'code':self.fresh(),**fields,'acknowledge_exception':True},csrf='bad').status_code,403)
        response = self.action(grant,'',**fields,acknowledge_exception=True)
        self.assertEqual(response.status_code,201)
        self.assertTrue(response.json()['must_change'])
        self.assertIsNone(response.json()['generated_password'])

    def test_role_enable_and_revoke(self):
        self.ordinary()
        grant = self.master()
        self.assertEqual(self.action(grant,'/test-view/role',role='SUPPORT').status_code,200)
        self.assertEqual(self.action(grant,'/test-view/sessions/revoke').status_code,200)
        self.assertEqual(self.action(grant,'/test-view/enabled',enabled=False).status_code,200)
        # El retiro no borra la identidad y el filtro se aplica antes de paginar.
        active=self.client.get(fixture.PREFIX+'/accounts?state=active').json()['accounts']
        disabled=self.client.get(fixture.PREFIX+'/accounts?state=disabled').json()['accounts']
        self.assertNotIn('test-view',{x['username'] for x in active})
        self.assertIn('test-view',{x['username'] for x in disabled})
        self.assertTrue(all(not x['enabled'] and not x['enrollment_pending'] for x in disabled))
        self.assertEqual(self.post('/login',{'username':'test-view','password':self.P}).status_code,401)
        self.assertEqual(self.action(grant,'/'+self.M+'/enabled',enabled=False).status_code,403)

    def test_archive_http_filters_and_no_reactivation(self):
        from netlab360_accounts_candidate import identity_archive as archive, identity_http as http
        from fastapi.testclient import TestClient
        self.ordinary()
        archive.migrate_v5(self.directory)
        # Arrancamos sobre v5, no solo sobre una aplicación creada antes de migrar.
        self.client = TestClient(http.create_identity_app(self.directory, self.key), base_url=fixture.ORIGIN)
        self.addCleanup(self.client.close)
        grant = self.master()
        path = '/test-view/archive'
        self.assertEqual(self.post('/accounts'+path, {'password':self.P,'code':self.fresh()},csrf='bad').status_code,403)
        self.assertEqual(self.action(grant,path).status_code,200)
        data = self.client.get(fixture.PREFIX+'/accounts?state=archived').json()
        self.assertTrue(data['archive_supported'])
        self.assertEqual(len(data['accounts']),1)
        row = data['accounts'][0]
        self.assertEqual(row['username'],'test-view')
        self.assertTrue(row['archived'])
        self.assertFalse(row['manageable'])
        self.assertFalse(row['enabled'])
        self.assertTrue(row['archived_at_utc'])
        for state in ('active','disabled'):
            self.assertNotIn('test-view',{r['username'] for r in self.client.get(fixture.PREFIX+'/accounts?state='+state).json()['accounts']})
        self.assertEqual(self.action(grant,'/test-view/enabled',enabled=True).status_code,403)
        self.assertEqual(self.action(grant,'/test-view/role',role='SUPPORT').status_code,403)
        self.assertEqual(self.action(grant,'/test-view/password',mode='random').status_code,403)
        self.assertEqual(self.action(grant,'',username='test-view',role='VIEWER',mode='random').status_code,403)
        audit = self.client.get(fixture.PREFIX+'/audit?global_view=true').json()
        self.assertIn('ACCOUNT_ARCHIVED',str(audit))
        self.assertEqual(self.post('/login',{'username':'test-view','password':self.P}).status_code,401)

    def test_reset_and_session_binding(self):
        self.ordinary()
        grant = self.master()
        token = self.client.cookies.get('netlab360_identity')
        self.assertIsNone(accounts.reset_with_mode(self.directory,self.M,self.P,self.fresh(),self.key,'test-view',mode='random',_binding=(token,'bad')))
        response = self.action(grant,'/test-view/password',mode='random')
        self.assertEqual(response.status_code,200)
        self.assertTrue(response.json()['must_change'])
        self.assertEqual(self.login('test-view',password=response.json()['generated_password'])['scope'],'PASSWORD_CHANGE_REQUIRED')

    def test_admin_scope(self):
        # Creamos ADMIN con contraseña conforme permanente y MFA confirmado.
        result = accounts.provision_account(self.directory,self.M,self.P,self.fresh(),self.key,
                                            'test-admin','ADMIN',mode='manual',initial_password=self.P)
        self.assertIsNotNone(result)
        seed = accounts.start_enrollment(self.directory,'test-admin',self.P,self.key)
        self.assertIsNotNone(accounts.confirm_enrollment(self.directory,'test-admin',self.P,self.fresh(seed),self.key))
        self.ordinary()
        grant = self.login('test-admin',code=self.fresh(seed))
        listing = self.client.get(fixture.PREFIX+'/accounts').json()['accounts']
        self.assertEqual({x['username'] for x in listing},{'test-admin','test-view'})
        result = self.post('/accounts',{'username':'another-admin','role':'ADMIN','mode':'random',
                           'password':self.P,'code':self.fresh(seed)},csrf=grant['csrf_token'])
        self.assertEqual(result.status_code,403)
        result = self.post('/accounts/'+self.M+'/password',{'mode':'random','password':self.P,
                           'code':self.fresh(seed)},csrf=grant['csrf_token'])
        self.assertEqual(result.status_code,403)

    def test_qr_enrollment(self):
        self.create('test-admin','ADMIN')
        response = self.post('/mfa/enrollment/start',{'username':'test-admin','password':self.P})
        self.assertEqual(response.status_code,200)
        data = response.json()
        image = Image.open(BytesIO(base64.b64decode(data['qr_png_base64'],validate=True)))
        self.assertEqual(image.format,'PNG')
        self.assertEqual(image.width,image.height)
        self.assertEqual(data['qr_png_base64'],qr.png_base64(data['uri']))
        self.assertEqual(parse_qs(urlsplit(data['uri']).query)['digits'],['6'])
        self.assertEqual(response.headers['cache-control'],'no-store')

    def test_qr_rotation(self):
        grant = self.master()
        response = self.post('/mfa/rotation/start',{'password':self.P,'code':self.fresh()},csrf=grant['csrf_token'])
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['qr_png_base64'],qr.png_base64(response.json()['uri']))
        self.assertEqual(response.headers['cache-control'],'no-store')
