"""Frontera ASGI de renombrado: únicamente identidades sintéticas y activación explícita."""
from pathlib import Path
import unittest

from fastapi.testclient import TestClient
import test_s08_identity_http as http_fixture
import test_s08_identity_sessions as fixture
from netlab360_accounts_candidate import identity_archive as archive, identity_idle as idle
from netlab360_accounts_candidate import identity_names as names, identity_http as http
from netlab360_accounts_candidate import identity_sessions as sessions

ROOT=Path(__file__).resolve().parents[1]
PREFIX=http_fixture.PREFIX
ORIGIN=http_fixture.ORIGIN


class NameHttpTests(unittest.TestCase):
    """Mantenemos una base temporal y reloj controlado; no usamos servicios ni cuentas reales."""
    P,Q,M=fixture.SessionProfileTests.P,fixture.SessionProfileTests.Q,fixture.SessionProfileTests.M
    setUp=fixture.SessionProfileTests.setUp
    ordinary=fixture.SessionProfileTests.ordinary
    fresh=fixture.SessionProfileTests.fresh
    rows=fixture.SessionProfileTests.rows
    post=http_fixture.IdentityHttpTests.post
    login=http_fixture.IdentityHttpTests.login

    def open_client(self, *, enabled=False, v7=True):
        """Migrar únicamente el fixture y crear un ASGI sin acceso operacional."""
        archive.migrate_v5(self.directory)
        idle.migrate_v6(self.directory)
        if v7:
            names.migrate_v7(self.directory,self.key)
        self.client=TestClient(http.create_identity_app(self.directory,self.key,rename_enabled=enabled),base_url=ORIGIN)
        self.addCleanup(self.client.close)

    def status(self):
        return self.client.get(PREFIX+'/username-change')

    def change(self, grant, new, *, code=None, password=None, csrf=None):
        return self.post('/username-change',{'new_username':new,'password':password or self.P,'code':code},csrf=grant['csrf_token'] if csrf is None else csrf)

    def test_default_gate_is_closed(self):
        """La migración v7 por sí sola no habilita una modificación HTTP."""
        self.open_client()
        grant=self.login(self.M,code=self.fresh())
        self.assertEqual(self.status().json(),{'available':False})
        self.assertEqual(self.change(grant,'new-master',code=self.fresh()).status_code,403)
        self.assertEqual(self.rows('SELECT username FROM users'),[(self.M,)])

    def test_v6_remains_closed_even_if_enabled(self):
        self.open_client(enabled=True,v7=False)
        grant=self.login(self.M,code=self.fresh())
        self.assertEqual(self.status().json(),{'available':False})
        self.assertEqual(self.change(grant,'new-master',code=self.fresh()).status_code,403)

    def test_missing_origin_csrf_and_target(self):
        """Denegamos clientes no autenticados, origen/CSRF erróneos y una cuenta objetivo adicional."""
        self.ordinary()
        self.open_client(enabled=True)
        self.assertEqual(self.status().status_code,401)
        grant=self.login('test-view')
        data={'new_username':'new-view','password':self.P,'code':None}
        self.assertEqual(self.client.post(PREFIX+'/username-change',json=data).status_code,403)
        self.assertEqual(self.change(grant,'new-view',csrf='bad').status_code,403)
        self.assertEqual(self.post('/username-change',{**data,'target':self.M},csrf=grant['csrf_token']).status_code,400)
        self.assertEqual(self.rows('SELECT count(*) FROM users'),[(2,)])

    def test_restricted_session_denied(self):
        self.ordinary(force=True)
        self.open_client(enabled=True)
        grant=self.login('test-view')
        self.assertEqual(grant['scope'],'PASSWORD_CHANGE_REQUIRED')
        self.assertEqual(self.status().status_code,403)
        self.assertEqual(self.change(grant,'new-view').status_code,403)

    def test_master_rename_revokes_cookie_and_requires_mfa(self):
        """Conservamos el rol MASTER y exigimos una sesión nueva con TOTP fresco."""
        self.open_client(enabled=True)
        grant=self.login(self.M,code=self.fresh())
        old=self.client.cookies.get(http.COOKIE)
        self.assertEqual(self.status().json(),{'available':True})
        response=self.change(grant,'new-master',code=self.fresh())
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json(),{'changed':True,'reauthentication_required':True})
        self.assertIsNone(sessions.resume(self.directory,old))
        self.assertEqual(self.client.get(PREFIX+'/me').status_code,401)
        self.assertEqual(self.post('/login',{'username':self.M,'password':self.P,'code':self.fresh()}).status_code,401)
        self.assertEqual(self.post('/login',{'username':'new-master','password':self.P}).status_code,401)
        new=self.login('new-master',code=self.fresh())
        self.assertEqual((new['role'],new['scope']),('MASTER','FULL'))
        events=self.client.get(PREFIX+'/audit').json()
        # Comprobamos la atribución persistente sin revelar datos del fixture en la salida.
        self.assertTrue(any(item['event']=='ACCOUNT_USERNAME_CHANGED' and item['actor']==self.M and item['target']=='new-master' for item in events))

    def test_ordinary_rename_and_collision(self):
        self.ordinary()
        self.open_client(enabled=True)
        grant=self.login('test-view')
        self.assertEqual(self.change(grant,self.M).status_code,403)
        self.assertEqual(self.change(grant,'new-view').status_code,200)
        new=self.login('new-view')
        self.assertEqual(new['role'],'VIEWER')
        self.assertEqual(self.client.get(PREFIX+'/profile').json()['username'],'new-view')

    def test_wrong_password_or_factor_no_mutation(self):
        self.open_client(enabled=True)
        grant=self.login(self.M,code=self.fresh())
        self.assertEqual(self.change(grant,'new-master',code=self.fresh(),password='synthetic wrong password only').status_code,403)
        self.assertEqual(self.change(grant,'new-master',code='invalid').status_code,403)
        self.assertEqual(self.rows('SELECT username FROM users'),[(self.M,)])
        self.assertEqual(self.client.get(PREFIX+'/me').status_code,200)

    def test_ui_is_hidden_until_authorized_and_separate(self):
        """El formulario separado no incorpora roles ni un objetivo delegable."""
        html=(ROOT/'servicios/consola-s08/ui/identity-access.html').read_text()
        js=(ROOT/'servicios/consola-s08/ui/static/identity-access.js').read_text()
        self.assertIn('id="username-change-controls" hidden',html)
        block=html.split('id="username-change-form"',1)[1].split('</form>',1)[0]
        self.assertNotIn('name="role"',block)
        self.assertNotIn('name="target"',block)
        self.assertIn('name="new_username"',block)
        self.assertIn('request("/username-change")',js)
        self.assertIn('owner===session&&owner.scope==="FULL"',js)
        self.assertIn('result.reauthentication_required!==true',js)
