"""Ejercitamos las fronteras HTTP de identidad en ASGI, sin sockets ni datos operacionales."""
import base64
from io import BytesIO
import unittest
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
from PIL import Image
import test_s08_identity_sessions as fixture
from netlab360_accounts_candidate import identity_accounts as accounts, identity_http as http
from netlab360_accounts_candidate import identity_mfa as mfa, identity_sessions as sessions

ORIGIN = 'http://127.0.0.1:9140'
PREFIX = '/api/v1/identity'


class IdentityHttpTests(unittest.TestCase):
    """Conservamos la preparación sintética y ejercitamos las rutas con un cliente ASGI."""
    P, Q, M = fixture.SessionProfileTests.P, fixture.SessionProfileTests.Q, fixture.SessionProfileTests.M
    rows = fixture.SessionProfileTests.rows
    fresh = fixture.SessionProfileTests.fresh
    ordinary = fixture.SessionProfileTests.ordinary
    create = fixture.SessionProfileTests.create
    admin_call = fixture.SessionProfileTests.admin_call

    def setUp(self):
        fixture.SessionProfileTests.setUp(self)
        self.client = TestClient(http.create_identity_app(self.directory, self.key), base_url=ORIGIN)
        self.addCleanup(self.client.close)

    def post(self, suffix, data=None, csrf=None, **kwargs):
        """Usar origen explícito y no imprimir las respuestas que contienen secretos."""
        headers = {'Origin': ORIGIN}
        if csrf is not None:
            headers['X-CSRF-Token'] = csrf
        headers.update(kwargs.pop('headers', {}))
        return self.client.post(PREFIX+suffix, json=data, headers=headers, **kwargs)

    def login(self, username, password=None, code=None, recovery=False):
        response = self.post('/login', {'username': username, 'password': password or self.P,
                                       'code': code, 'recovery': recovery})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn('token', response.json())
        self.assertIn('HttpOnly', response.headers['set-cookie'])
        self.assertIn('SameSite=strict', response.headers['set-cookie'])
        self.assertEqual(response.headers['cache-control'], 'no-store')
        return response.json()

    def test_unauthenticated_and_host(self):
        for route in ('/me','/profile','/audit','/sessions','/photo'):
            self.assertEqual(self.client.get(PREFIX+route).status_code,401)
        self.assertEqual(self.client.get(PREFIX+'/me',headers={'Host':'external.invalid'}).status_code,400)
        self.assertEqual(self.client.get('/api/v1/rfcs/catalog').status_code,404)

    def test_login_mfa_and_replay(self):
        self.assertEqual(self.post('/login',{'username':self.M,'password':self.P}).status_code,401)
        code = self.fresh()
        grant = self.login(self.M,code=code)
        self.assertEqual((grant['role'],grant['scope']),('MASTER','FULL'))
        self.assertEqual(self.post('/login',{'username':self.M,'password':self.P,'code':code}).status_code,401)

    def test_bad_origin_and_malformed_payload(self):
        creds = {'username':self.M,'password':self.P,'unexpected':True}
        self.assertEqual(self.client.post(PREFIX+'/login',json=creds).status_code,403)
        response = self.post('/login',creds)
        self.assertEqual(response.status_code,400)
        self.assertNotIn(self.P,response.text)
        headers = {'Origin':ORIGIN,'Content-Type':'application/json'}
        self.assertEqual(self.client.post(PREFIX+'/login',content=b'{"username":"abc","username":"def"}',headers=headers).status_code,400)
        self.assertEqual(self.client.post(PREFIX+'/login',content=b'x'*4097,headers=headers).status_code,413)
        self.assertEqual(self.client.post(PREFIX+'/login',content=b'abc',headers={'Origin':ORIGIN}).status_code,415)

    def test_resume_logout_and_csrf(self):
        self.ordinary()
        grant = self.login('test-view')
        self.assertEqual(self.post('/resume').status_code,403)
        resumed = self.post('/resume',headers={'X-Netlab360-Resume':'1'})
        self.assertEqual(resumed.json()['csrf_token'],grant['csrf_token'])
        self.assertEqual(self.post('/logout',csrf='bad').status_code,403)
        self.assertEqual(self.post('/logout',csrf=grant['csrf_token']).status_code,200)
        self.assertEqual(self.client.get(PREFIX+'/me').status_code,401)

    def test_temporary_scope_and_change(self):
        self.ordinary(force=True)
        grant = self.login('test-view')
        self.assertEqual(grant['scope'],'PASSWORD_CHANGE_REQUIRED')
        for route in ('/profile','/audit','/sessions'):
            self.assertEqual(self.client.get(PREFIX+route).status_code,403)
        data = {'password':self.P,'new_password':self.Q}
        self.assertEqual(self.post('/password',data,csrf='bad').status_code,403)
        self.assertEqual(self.post('/password',data,csrf=grant['csrf_token']).status_code,200)
        self.assertEqual(self.client.get(PREFIX+'/me').status_code,401)
        self.assertEqual(self.login('test-view',password=self.Q)['scope'],'FULL')

    def test_password_policy_and_reauth(self):
        self.ordinary()
        grant = self.login('test-view')
        self.assertEqual(self.post('/password',{'password':self.P,'new_password':'short'},csrf=grant['csrf_token']).status_code,400)
        self.assertEqual(self.post('/password',{'password':'incorrect','new_password':self.Q},csrf=grant['csrf_token']).status_code,403)
        self.assertEqual(self.client.get(PREFIX+'/me').status_code,200)

    def test_profile_isolation_and_photo(self):
        self.ordinary()
        grant = self.login('test-view')
        headers = {'Origin':ORIGIN,'X-CSRF-Token':grant['csrf_token']}
        data = {'display_name':'Nombre de prueba','email':'test@example.invalid','theme':'dark'}
        self.assertEqual(self.client.put(PREFIX+'/profile',json={**data,'username':self.M},headers=headers).status_code,400)
        response = self.client.put(PREFIX+'/profile',json=data,headers=headers)
        self.assertEqual(response.json()['username'],'test-view')
        image = BytesIO()
        Image.new('RGB',(40,40)).save(image,format='PNG')
        response = self.client.put(PREFIX+'/photo',content=image.getvalue(),headers={**headers,'Content-Type':'image/png'})
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.client.get(PREFIX+'/photo').headers['content-type'],'image/png')
        self.assertEqual(self.client.delete(PREFIX+'/photo',headers=headers).status_code,200)
        self.assertEqual(self.client.get(PREFIX+'/photo').status_code,404)

    def test_audit_permissions_and_redaction(self):
        self.ordinary()
        self.login('test-view')
        self.assertEqual(self.client.get(PREFIX+'/audit?global_view=true').status_code,403)
        response = self.client.get(PREFIX+'/audit')
        self.assertEqual(response.status_code,200)
        self.assertNotIn(self.P,response.text)
        self.assertEqual(self.client.get(PREFIX+'/audit?limit=101').status_code,400)
        self.login(self.M,code=self.fresh())
        self.assertEqual(self.client.get(PREFIX+'/audit?global_view=true').status_code,200)

    def test_rotation_and_recovery_delivery(self):
        grant = self.login(self.M,code=self.fresh())
        pending = self.post('/mfa/rotation/start',{'password':self.P,'code':self.fresh()},csrf=grant['csrf_token'])
        self.assertEqual(pending.status_code,200)
        self.assertEqual(pending.headers['cache-control'],'no-store')
        seed = base64.b32decode(parse_qs(urlsplit(pending.json()['uri']).query)['secret'][0])
        response = self.post('/mfa/rotation/confirm',{'password':self.P,'new_code':self.fresh(seed)},csrf=grant['csrf_token'])
        self.assertEqual(response.status_code,200)
        self.assertEqual(len(response.json()['recovery_codes']),10)
        self.assertEqual(self.client.get(PREFIX+'/me').status_code,401)
        self.login(self.M,code=self.fresh(seed))

    def test_pending_admin_enrollment(self):
        self.create('test-admin','ADMIN')
        pending = self.post('/mfa/enrollment/start',{'username':'test-admin','password':self.P})
        self.assertEqual(pending.status_code,200)
        seed = base64.b32decode(parse_qs(urlsplit(pending.json()['uri']).query)['secret'][0])
        result = self.post('/mfa/enrollment/confirm',{'username':'test-admin','password':self.P,'code':self.fresh(seed)})
        self.assertEqual(result.status_code,200)
        self.assertEqual(len(result.json()['recovery_codes']),10)
        grant = self.login('test-admin',code=self.fresh(seed))
        self.assertEqual(grant['scope'],'PASSWORD_CHANGE_REQUIRED')
        self.assertEqual(self.client.get(PREFIX+'/profile').status_code,403)
