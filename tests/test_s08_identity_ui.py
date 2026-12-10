"""Verificamos las rutas de acceso v4 con fixtures ASGI y sin abrir sockets."""
from pathlib import Path
import re
import unittest

from fastapi.testclient import TestClient
import test_s08_identity_http as fixture
from netlab360_accounts_candidate import identity_http as http, identity_sessions as sessions
from netlab360_accounts_candidate import identity_mfa as mfa, main

ORIGIN = fixture.ORIGIN
API = '/api/v1/identity'
UI = Path(__file__).resolve().parents[1] / 'servicios/consola-s08/ui'


class IdentityUiTests(unittest.TestCase):
    """Comprobamos navegación, recursos locales y estados autenticados sin tocar la consola real."""
    P, Q, M = fixture.IdentityHttpTests.P, fixture.IdentityHttpTests.Q, fixture.IdentityHttpTests.M
    rows = fixture.IdentityHttpTests.rows
    fresh = fixture.IdentityHttpTests.fresh
    ordinary = fixture.IdentityHttpTests.ordinary
    admin_call = fixture.IdentityHttpTests.admin_call
    create = fixture.IdentityHttpTests.create

    def setUp(self):
        fixture.IdentityHttpTests.setUp(self)
        self.client = TestClient(main.create_app(self.directory, identity_key=self.key), base_url=ORIGIN)
        self.addCleanup(self.client.close)

    def grant(self, *, force=False, role='VIEWER'):
        """Utilizar solo una identidad sintética y la cookie v4 emitida por el dominio."""
        result = self.ordinary(force=force, role=role)
        self.assertIsNotNone(result)
        self.client.cookies.set(http.COOKIE, result['token'])
        return result

    def headers(self, grant):
        return {'Origin': ORIGIN, 'X-CSRF-Token': grant['csrf_token']}

    def test_anonymous_and_resources(self):
        response = self.client.get('/login')
        self.assertEqual(response.status_code, 200)
        self.assertIn("img-src 'self' data:", response.headers['content-security-policy'])
        self.assertIn("form-action 'none'", response.headers['content-security-policy'])
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertEqual(self.client.get('/identity-access', follow_redirects=False).headers['location'], '/login')
        for path in ('styles.css', 'identity-access.css', 'identity-access.js'):
            self.assertEqual(self.client.get('/ui/static/'+path).status_code, 200)
        self.assertEqual(self.client.get('/ui/static/login.js').status_code, 404)
        # La navegación v4 integrada conserva el rechazo anónimo mediante redirección.
        self.assertEqual(self.client.get('/home', follow_redirects=False).headers['location'], '/login')

    def test_full_session_and_profile(self):
        grant = self.grant()
        self.assertEqual(self.client.get('/login', follow_redirects=False).headers['location'], '/identity-access')
        self.assertEqual(self.client.get('/identity-access').status_code, 200)
        self.assertEqual(self.client.post(API+'/resume', headers={'Origin':ORIGIN,'X-Netlab360-Resume':'1'}).json()['scope'], 'FULL')
        result = self.client.put(API+'/profile', headers=self.headers(grant), json={'display_name':'Perfil sintético','email':'','theme':'light'})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()['theme'], 'light')

    def test_restricted_password_and_logout(self):
        grant = self.grant(force=True)
        self.assertEqual(self.client.get('/identity-access').status_code, 200)
        self.assertEqual(self.client.get(API+'/profile').status_code, 403)
        self.assertEqual(self.client.get(API+'/audit').status_code, 403)
        self.assertEqual(self.client.get(API+'/sessions').status_code, 403)
        response = self.client.post(API+'/password', headers=self.headers(grant), json={'password':self.P,'new_password':self.Q})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get('/identity-access', follow_redirects=False).headers['location'], '/login')

    def test_recovery_scope_never_full(self):
        # Generamos exclusivamente un verificador sintético para probar la sesión restringida.
        code = 'ab'*16
        with mfa.transaction(self.directory) as db:
            db.execute('INSERT INTO identity_recovery VALUES (?,?)', (self.M,mfa._recovery_digest(code)))
        grant = sessions.login(self.directory,self.M,self.P,code,self.key,recovery=True)
        self.assertEqual(grant['scope'],'RECOVERY_REQUIRED')
        self.client.cookies.set(http.COOKIE,grant['token'])
        self.assertEqual(self.client.get('/identity-access').status_code,200)
        self.assertEqual(self.client.get(API+'/profile').status_code,403)
        self.assertEqual(self.client.post(API+'/mfa/rotation/start',headers=self.headers(grant),json={'password':self.P}).status_code,403)
        self.assertEqual(self.client.post(API+'/logout',headers=self.headers(grant)).status_code,200)

    def test_expiry_and_legacy_cookie(self):
        grant = self.grant()
        self.clock.return_value = grant['expires_at']
        self.assertEqual(self.client.get('/identity-access', follow_redirects=False).headers['location'],'/login')
        self.clock.return_value = grant['server_now']
        self.client.cookies.clear()
        self.client.cookies.set('netlab360_session',grant['token'])
        self.assertEqual(self.client.get('/identity-access', follow_redirects=False).headers['location'],'/login')

    def test_markup_contract_and_no_storage(self):
        # Revisamos los recursos candidatos sin confundir estas verificaciones con la aceptación visual.
        html = (UI/'identity-access.html').read_text(encoding='utf-8')
        js = (UI/'static/identity-access.js').read_text(encoding='utf-8')
        ids = re.findall(r'\bid="([^"\n]+)"',html)
        self.assertEqual(len(ids),len(set(ids)))
        for name in ('login','enroll','password','recovery','profile','mfa','history','codes'):
            self.assertRegex(html,rf'id="{name}-panel"[^>]*\bhidden\b')
        for path in ('/login','/resume','/password','/profile','/photo','/audit','/sessions','/mfa/rotation/start','/mfa/rotation/confirm','/mfa/rotation/cancel','/mfa/enrollment/start','/mfa/enrollment/confirm','/logout'):
            self.assertIn('"'+path+'"',js)
        for forbidden in ('localStorage','sessionStorage','document.cookie','innerHTML','/api/v1/auth/'):
            self.assertNotIn(forbidden,js)
        self.assertIn('data:image/png;base64,',js)
        self.assertIn('X-CSRF-Token',js)
