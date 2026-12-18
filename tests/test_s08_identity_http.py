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

    def test_account_transition_revokes_previous_session(self):
        # Reutilizamos el contrato de cierre y el acceso en dos pasos.
        self.ordinary()
        old = self.login(self.M, code=self.fresh())
        old_cookie = self.client.cookies.get(http.COOKIE)
        closed = self.post('/logout', csrf=old['csrf_token'])
        self.assertEqual(closed.status_code, 200)
        self.assertTrue(closed.json()['logged_out'])
        self.assertEqual(self.client.get(PREFIX+'/me').status_code, 401)
        self.assertIsNone(sessions.resume(self.directory, old_cookie))
        new = self.post('/login/start', {'username':'test-view','password':self.P})
        self.assertEqual(new.status_code, 200)
        self.assertFalse(new.json()['mfa_required'])
        self.assertEqual(new.json()['username'], 'test-view')
        self.assertEqual(self.client.get(PREFIX+'/me').json()['username'], 'test-view')
        self.assertIsNone(sessions.resume(self.directory, old_cookie))
        self.assertNotEqual(self.client.cookies.get(http.COOKIE), old_cookie)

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

    # Verificamos que VIEWER solo modifica su perfil y foto, rechaza cambiar el usuario objetivo y puede retirar la imagen propia.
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

    def test_two_step_requires_factor_before_session(self):
        """La cookie preliminar no autoriza API ni consume el TOTP hasta verificar."""
        start = self.post('/login/start', {'username':self.M,'password':self.P})
        self.assertEqual(start.status_code,200)
        self.assertTrue(start.json()['mfa_required'])
        self.assertNotIn('token',start.json())
        self.assertNotIn('challenge_token',start.json())
        self.assertIn(http.CHALLENGE_COOKIE,start.cookies)
        self.assertNotIn(http.COOKIE,start.cookies)
        self.assertIn('HttpOnly',start.headers['set-cookie'])
        self.assertIn('SameSite=strict',start.headers['set-cookie'])
        self.assertEqual(self.rows('SELECT count(*) FROM sessions'),[(0,)])
        self.assertEqual(self.client.get(PREFIX+'/me').status_code,401)
        code = self.fresh()
        finish = self.post('/login/verify', {'code':code})
        self.assertEqual(finish.status_code,200)
        self.assertTrue(finish.json()['mfa_verified'])
        self.assertEqual(finish.json()['scope'],'FULL')
        self.assertIn(http.COOKIE,finish.cookies)
        self.assertEqual(self.post('/login/verify',{'code':code}).status_code,401)
        self.assertEqual(self.client.get(PREFIX+'/me').status_code,200)

    def test_two_step_ordinary_and_temporary_scope(self):
        """La ausencia de MFA permitido conserva el cambio de contraseña obligatorio."""
        self.ordinary(force=True)
        start = self.post('/login/start', {'username':'test-view','password':self.P})
        self.assertEqual(start.status_code,200)
        self.assertFalse(start.json()['mfa_required'])
        self.assertEqual(start.json()['scope'],'PASSWORD_CHANGE_REQUIRED')
        self.assertNotIn(http.CHALLENGE_COOKIE,start.cookies)
        self.assertEqual(self.client.get(PREFIX+'/profile').status_code,403)

    def test_two_step_wrong_credentials_and_wrong_code(self):
        """No revelamos factor a quien no acreditó la contraseña; el fallo consume desafío."""
        self.assertEqual(self.post('/login/start',{'username':self.M,'password':'incorrect'}).status_code,401)
        start = self.post('/login/start',{'username':self.M,'password':self.P})
        self.assertEqual(start.status_code,200)
        self.assertEqual(self.post('/login/verify',{'code':'invalid'}).status_code,401)
        self.assertEqual(self.post('/login/verify',{'code':self.fresh()}).status_code,401)
        self.assertEqual(self.rows('SELECT count(*) FROM sessions'),[(0,)])

    def test_two_step_expiry(self):
        """La caducidad es del servidor, no del contador de pantalla."""
        self.assertEqual(self.post('/login/start',{'username':self.M,'password':self.P}).status_code,200)
        self.clock.return_value += sessions.LoginChallenges.TTL
        self.assertEqual(self.post('/login/verify',{'code':self.fresh()}).status_code,401)
        self.assertEqual(self.rows('SELECT count(*) FROM sessions'),[(0,)])

    def test_two_step_cancel_and_origin(self):
        """La cancelación exige origen; una copia del comprobante cancelado tampoco sirve."""
        start = self.post('/login/start',{'username':self.M,'password':self.P})
        token = start.cookies[http.CHALLENGE_COOKIE]
        self.assertEqual(self.client.post(PREFIX+'/login/cancel').status_code,403)
        self.assertEqual(self.post('/login/cancel').status_code,200)
        self.client.cookies.set(http.CHALLENGE_COOKIE,token,path=http.CHALLENGE_PATH)
        self.assertEqual(self.post('/login/verify',{'code':self.fresh()}).status_code,401)
        self.assertEqual(self.rows('SELECT count(*) FROM sessions'),[(0,)])

    def test_two_step_replacement(self):
        """Un desafío nuevo sustituye al anterior incluso en otro contexto de navegador."""
        first = self.post('/login/start',{'username':self.M,'password':self.P})
        old = first.cookies[http.CHALLENGE_COOKIE]
        self.client.cookies.clear()
        second = self.post('/login/start',{'username':self.M,'password':self.P})
        new = second.cookies[http.CHALLENGE_COOKIE]
        self.assertNotEqual(old,new)
        self.client.cookies.clear()
        self.client.cookies.set(http.CHALLENGE_COOKIE,old,path=http.CHALLENGE_PATH)
        self.assertEqual(self.post('/login/verify',{'code':self.fresh()}).status_code,401)
        self.assertEqual(self.rows('SELECT count(*) FROM sessions'),[(0,)])

    def test_two_step_recovery_restricted(self):
        """La recuperación consume el código y nunca concede administración completa."""
        code = 'ab'*16
        with mfa.transaction(self.directory) as db:
            db.execute('INSERT INTO identity_recovery VALUES (?,?)',(self.M,mfa._recovery_digest(code)))
        self.assertEqual(self.post('/login/start',{'username':self.M,'password':self.P}).status_code,200)
        result = self.post('/login/verify',{'code':code,'recovery':True})
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json()['scope'],'RECOVERY_REQUIRED')
        self.assertFalse(result.json()['mfa_verified'])
        self.assertEqual(self.client.get(PREFIX+'/profile').status_code,403)
        self.assertEqual(self.rows('SELECT count(*) FROM identity_recovery WHERE digest IS NULL'),[(0,)])
        with mfa.transaction(self.directory) as db:
            self.assertIsNone(db.execute('SELECT 1 FROM identity_recovery WHERE username=? AND digest=?',(self.M,mfa._recovery_digest(code))).fetchone())

    def test_two_step_changed_credentials(self):
        """Un cambio de contraseña entre etapas invalida el primer factor anterior."""
        self.assertEqual(self.post('/login/start',{'username':self.M,'password':self.P}).status_code,200)
        self.assertTrue(accounts.change_password(self.directory,self.M,self.P,self.fresh(),self.key,self.Q))
        self.assertEqual(self.post('/login/verify',{'code':self.fresh()}).status_code,401)
        self.assertEqual(self.rows('SELECT count(*) FROM sessions'),[(0,)])


    def test_two_step_concurrent_consumption(self):
        """Dos verificaciones simultáneas del mismo desafío emiten como máximo una sesión."""
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        challenge = sessions.LoginChallenges()
        grant = challenge.begin(self.directory,self.M,self.P)
        token = grant['challenge_token']
        code = self.fresh()
        barrier = Barrier(2)
        def verify():
            # Sincronizamos el inicio de los dos consumidores sin modificar el reloj.
            barrier.wait(timeout=10)
            return challenge.finish(self.directory,token,code,self.key)
        with ThreadPoolExecutor(max_workers=2) as pool:
            tasks = [pool.submit(verify) for _ in range(2)]
            results = [task.result(timeout=30) for task in tasks]
        self.assertEqual(sum(result is not None for result in results),1)
        self.assertEqual(self.rows('SELECT count(*) FROM sessions'),[(1,)])
        self.assertIsNone(challenge.finish(self.directory,token,code,self.key))

    def test_two_step_attempt_budget(self):
        """Ambas etapas consumen el presupuesto persistente; no lo reinicia otro desafío."""
        challenge = sessions.LoginChallenges()
        for _ in range(2):
            token = challenge.begin(self.directory,self.M,self.P)['challenge_token']
            self.assertIsNone(challenge.finish(self.directory,token,'invalid',self.key))
        token = challenge.begin(self.directory,self.M,self.P)['challenge_token']
        self.assertIsNone(challenge.finish(self.directory,token,self.fresh(),self.key))
        self.assertIsNone(challenge.begin(self.directory,self.M,self.P))
        self.assertEqual(self.rows('SELECT attempts FROM identity_attempts'),[(mfa.MAX_ATTEMPTS,)])
        self.assertEqual(self.rows('SELECT count(*) FROM sessions'),[(0,)])
        self.clock.return_value += mfa.WINDOW
        token = challenge.begin(self.directory,self.M,self.P)['challenge_token']
        self.assertIsNotNone(challenge.finish(self.directory,token,self.fresh(),self.key))

    def _two_step_admin_fixture(self):
        """Preparamos un ADMIN confirmado con contraseña definitiva, solo en el fixture."""
        self.create('test-admin','ADMIN')
        seed = fixture.SessionProfileTests.enroll(self,'test-admin')
        self.assertTrue(accounts.change_password(self.directory,'test-admin',self.P,self.fresh(seed),self.key,self.Q))
        return seed

    def test_two_step_disabled_then_enabled(self):
        """Deshabilitar y rehabilitar no revive un primer factor emitido anteriormente."""
        seed = self._two_step_admin_fixture()
        challenge = sessions.LoginChallenges()
        token = challenge.begin(self.directory,'test-admin',self.Q)['challenge_token']
        self.assertTrue(self.admin_call(accounts.set_account_enabled,'test-admin',False))
        self.assertTrue(self.admin_call(accounts.set_account_enabled,'test-admin',True))
        self.assertIsNone(challenge.finish(self.directory,token,self.fresh(seed),self.key))
        self.assertEqual(self.rows('SELECT count(*) FROM sessions'),[(0,)])

    def test_two_step_role_restored(self):
        """La auditoría invalida el desafío incluso cuando se restaura el rol inicial."""
        seed = self._two_step_admin_fixture()
        challenge = sessions.LoginChallenges()
        token = challenge.begin(self.directory,'test-admin',self.Q)['challenge_token']
        self.assertTrue(self.admin_call(accounts.assign_role,'test-admin','VIEWER'))
        self.assertTrue(self.admin_call(accounts.assign_role,'test-admin','ADMIN'))
        self.assertIsNone(challenge.finish(self.directory,token,self.fresh(seed),self.key))
        self.assertEqual(self.rows('SELECT count(*) FROM sessions'),[(0,)])

    def test_two_step_factor_replaced(self):
        """Simulamos el estado confirmado de una sustitución del factor en SQLite temporal."""
        challenge = sessions.LoginChallenges()
        token = challenge.begin(self.directory,self.M,self.P)['challenge_token']
        seed = mfa.identity_totp.new_seed()
        with mfa.transaction(self.directory) as db:
            db.execute('UPDATE identity_mfa SET encrypted_seed=? WHERE username=?',
                       (mfa.seal(self.key,self.M,seed),self.M))
            mfa.event(db,'MFA_VERIFIED',self.M)
        self.assertIsNone(challenge.finish(self.directory,token,self.fresh(seed),self.key))
        self.assertEqual(self.rows('SELECT count(*) FROM sessions'),[(0,)])

    def test_two_step_expiry_during_transaction(self):
        """El desafío vence también cuando la adquisición de la escritura cruza el plazo."""
        from contextlib import contextmanager
        from unittest.mock import patch
        challenge = sessions.LoginChallenges()
        token = challenge.begin(self.directory,self.M,self.P)['challenge_token']
        code = self.fresh()
        original = mfa.transaction
        @contextmanager
        def delayed(directory):
            # Avanzamos el reloj tras adquirir la transacción, sin esperas reales.
            with original(directory) as db:
                self.clock.return_value += challenge.TTL
                yield db
        with patch.object(mfa,'transaction',delayed):
            self.assertIsNone(challenge.finish(self.directory,token,code,self.key))
        self.assertEqual(self.rows('SELECT count(*) FROM sessions'),[(0,)])

    def test_two_step_combined_login_invalidates(self):
        """La autenticación compatible con ambos factores invalida otro desafío anterior."""
        challenge = sessions.LoginChallenges()
        token = challenge.begin(self.directory,self.M,self.P)['challenge_token']
        self.assertIsNotNone(sessions.login(self.directory,self.M,self.P,self.fresh(),self.key))
        self.assertIsNone(challenge.finish(self.directory,token,self.fresh(),self.key))
        self.assertEqual(self.rows('SELECT count(*) FROM sessions'),[(1,)])
