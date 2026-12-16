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

    # Contrastamos el archivado autorizado, la separación de filtros y la
    # imposibilidad de reactivar una identidad archivada.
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

    def test_v6_archive_http_filters(self):
        """El archivado conserva la proyección y las denegaciones después de migrar a v6."""
        from netlab360_accounts_candidate import identity_archive as archive, identity_idle as idle
        self.ordinary()
        archive.migrate_v5(self.directory)
        idle.migrate_v6(self.directory)
        grant = self.master()
        self.assertEqual(self.action(grant,'/test-view/archive').status_code,200)
        response = self.client.get(fixture.PREFIX+'/accounts?state=archived')
        self.assertEqual(response.status_code,200)
        data = response.json()
        self.assertTrue(data['archive_supported'])
        self.assertEqual([r['username'] for r in data['accounts']],['test-view'])
        self.assertTrue(data['accounts'][0]['archived'])
        self.assertFalse(data['accounts'][0]['manageable'])
        self.assertEqual(self.action(grant,'/test-view/enabled',enabled=True).status_code,403)

    def test_idle_http_master_and_audit(self):
        """Cambiar la política por HTTP, ver el plazo propio y consultar auditoría sanitizada."""
        from netlab360_accounts_candidate import identity_archive as archive, identity_idle as idle
        viewer=self.ordinary()
        archive.migrate_v5(self.directory);idle.migrate_v6(self.directory)
        grant=self.master()
        response=self.action(grant,'/test-view/idle-policy',idle_seconds=600)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json(),{'updated':True,'idle_seconds':600})
        rows=self.client.get(fixture.PREFIX+'/accounts').json()['accounts']
        user=next(row for row in rows if row['username']=='test-view')
        self.assertEqual(user['idle_seconds'],600);self.assertTrue(user['idle_manageable'])
        self.assertEqual(sessions.resume(self.directory,viewer['token'])['expires_at'],viewer['expires_at']+360)
        event=next(row for row in self.client.get(fixture.PREFIX+'/audit?global_view=true').json() if row['event']=='SESSION_IDLE_POLICY_CHANGED')
        self.assertEqual((event['previous_idle_seconds'],event['idle_seconds']),(240,600))
        self.assertEqual((event['actor'],event['target']),(self.M,'test-view'))
        self.assertEqual(self.action(grant,'/'+self.M+'/idle-policy',idle_seconds=480).status_code,200)

    def test_idle_http_bounds_and_csrf(self):
        """Rechazar coerciones, valores inválidos, CSRF incorrecto y sesiones ordinarias."""
        from netlab360_accounts_candidate import identity_archive as archive, identity_idle as idle
        self.ordinary();archive.migrate_v5(self.directory);idle.migrate_v6(self.directory)
        grant=self.master()
        for value in (True,'600',121,1860):
            self.assertEqual(self.action(grant,'/test-view/idle-policy',idle_seconds=value).status_code,400)
        self.assertEqual(self.post('/accounts/test-view/idle-policy',{'password':self.P,'code':self.fresh(),'idle_seconds':600},csrf='bad').status_code,403)
        viewer=self.login('test-view')
        self.assertEqual(self.post('/accounts/test-view/idle-policy',{'password':self.P,'code':'123456','idle_seconds':600},csrf=viewer['csrf_token']).status_code,403)
        self.assertEqual(self.rows('SELECT count(*) FROM identity_idle_policy'),[(0,)])

    def test_idle_http_admin_scope(self):
        """ADMIN conserva su ámbito delegado y puede modificar su propia política."""
        from netlab360_accounts_candidate import identity_archive as archive, identity_idle as idle
        self.ordinary();archive.migrate_v5(self.directory);idle.migrate_v6(self.directory)
        result=accounts.provision_account(self.directory,self.M,self.P,self.fresh(),self.key,'test-admin','ADMIN',mode='manual',initial_password=self.P)
        self.assertIsNotNone(result)
        other=accounts.provision_account(self.directory,self.M,self.P,self.fresh(),self.key,'other-admin','ADMIN',mode='manual',initial_password=self.P)
        self.assertIsNotNone(other)
        seed=accounts.start_enrollment(self.directory,'test-admin',self.P,self.key)
        self.assertIsNotNone(accounts.confirm_enrollment(self.directory,'test-admin',self.P,self.fresh(seed),self.key))
        grant=self.login('test-admin',code=self.fresh(seed))
        def change(target):
            return self.post('/accounts/'+target+'/idle-policy',{'password':self.P,'code':self.fresh(seed),'idle_seconds':600},csrf=grant['csrf_token'])
        self.assertEqual(change(self.M).status_code,403)
        self.assertEqual(change('other-admin').status_code,403)
        self.assertEqual(change('test-admin').status_code,200)
        self.assertEqual(change('test-view').status_code,200)
        rows=self.client.get(fixture.PREFIX+'/accounts').json()['accounts']
        self.assertEqual({row['username'] for row in rows if row['idle_manageable']},{'test-admin','test-view'})

    def test_idle_http_legacy_and_readonly_resume(self):
        """No modificar políticas en v4/v5 y no renovar la sesión mediante reanudación."""
        from netlab360_accounts_candidate import identity_archive as archive, identity_idle as idle
        self.ordinary();grant=self.master()
        self.assertEqual(self.action(grant,'/test-view/idle-policy',idle_seconds=600).status_code,403)
        archive.migrate_v5(self.directory)
        self.assertEqual(self.action(grant,'/test-view/idle-policy',idle_seconds=600).status_code,403)
        idle.migrate_v6(self.directory)
        current=self.post('/resume',headers={'X-Netlab360-Resume':'1'}).json()
        self.clock.return_value+=20
        renewed=self.post('/resume',headers={'X-Netlab360-Resume':'1'}).json()
        self.assertEqual(renewed['expires_at'],current['expires_at'])
        self.assertEqual(renewed['absolute_expires_at'],current['absolute_expires_at'])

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
