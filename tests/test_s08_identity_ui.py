"""Verificamos las rutas de acceso v4 con fixtures ASGI y sin abrir sockets."""
from pathlib import Path
import re
import subprocess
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
        for path in ('styles.css', 'identity-access.css', 'identity-access.js', 'ui-polish.js'):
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

    def test_presentation_navigation_and_restricted_scope(self):
        """Comprobar la proyección autorizada sin convertir el menú en autorización."""
        self.assertIn('data-allowed-pages=""',self.client.get('/login').text)
        grant=self.grant(force=True)
        self.assertIn('data-allowed-pages=""',self.client.get('/identity-access').text)
        response=self.client.post(API+'/password',headers=self.headers(grant),json={'password':self.P,'new_password':self.Q})
        self.assertEqual(response.status_code,200)
        complete=sessions.login(self.directory,grant['username'],self.Q,None,self.key)
        self.assertIsNotNone(complete)
        self.client.cookies.set(http.COOKIE,complete['token'])
        page=self.client.get('/identity-access').text
        paths=re.search(r'data-allowed-pages="([^"]*)"',page)[1].split()
        self.assertIn('/home',paths)
        self.assertIn('/topology',paths)
        self.assertNotIn('/debug',paths)
        self.assertNotIn('/diagnostics',paths)
        self.assertIn('id="identity-nav"',page)

    def test_password_presentation_and_resources(self):
        """Mantener la limpieza de contraseñas y el recurso local sin ampliar CSP."""
        js=(UI/'static/ui-polish.js').read_text()
        identity=(UI/'static/identity-access.js').read_text()
        for marker in ('field.required','field.labels','aria-pressed','concealPasswords'):
            self.assertIn(marker,js)
        for forbidden in ('localStorage','sessionStorage','document.cookie','innerHTML','fetch('):
            self.assertNotIn(forbidden,js)
        self.assertIn('window.NETLAB360Forms.concealPasswords();',identity)
        self.assertGreaterEqual(identity.count('window.NETLAB360Forms.concealPasswords();'),3)
        html=self.client.get('/login').text
        self.assertLess(html.index('/ui/static/ui-polish.js'),html.index('/ui/static/identity-access.js'))
        self.assertIn('© 2026 Ruben Enrique Cañizares Miranda · NETLAB360',html)
        self.assertNotIn('Licencia MIT',html)
        self.assertIn('prefers-reduced-motion:reduce',(UI/'static/identity-access.css').read_text())

    def test_split_layout_and_logout_confirmation(self):
        """Verificar recursos y confirmación voluntaria sin acreditar aún un navegador real."""
        html=self.client.get('/login').text
        self.assertIn('id="logout-confirm-dialog"',html)
        self.assertIn('id="identity-idle-dialog"',html)
        self.assertIn('id="identity-idle-countdown"',html)
        self.assertIn('id="logout-confirm-cancel"',html)
        self.assertIn('id="logout-confirm-accept"',html)
        self.assertNotIn('class="brand-mark"',html)
        css=(UI/'static/identity-access.css').read_text()
        self.assertIn('grid-template-columns:minmax(0,1.04fr) minmax(0,1fr)',css)
        self.assertIn('repeating-linear-gradient',css)
        js=(UI/'static/identity-access.js').read_text()
        self.assertIn('NETLAB360Forms.confirmLogout',js)
        # Verificamos el traslado de los controles sin duplicarlos y el cierre confirmado.
        self.assertIn('byId("appearance-menu").after(switchUser,logout)',js)
        self.assertIn('switchUser.hidden=!canSwitchAccount()',js)
        self.assertIn('session.role !== "ADMIN"',js)
        self.assertIn('id="switch-credentials-dialog"',html)
        self.assertIn('id="switch-verify-dialog"',html)
        flow=js.split('action("switch-user", async () => {',1)[1].split('});',1)[0]
        self.assertLess(flow.index('request("/logout", "POST")'),flow.index('location.replace("/login?switch=1")'))
        self.assertIn('result.logged_out !== true',flow)
        self.assertIn('summary.append(logout)',js)
        self.assertIn('session-expiry").hidden = full',js)
        self.assertIn('dialog.showModal()',js)
        self.assertIn('NETLAB360Forms.cancelLogout',js)
        shared=(UI/'static/ui-polish.js').read_text()
        self.assertIn('pendingLogout = null',shared)
        self.assertIn('if (callback) callback()',shared)
        self.assertNotIn('fetch(',shared)

    def test_full_width_and_press_to_reveal_contract(self):
        """Verificamos el contrato estático; el navegador acreditará la interacción real."""
        html=self.client.get('/login').text
        self.assertIn('id="identity-menu-toggle"',html)
        self.assertNotIn('id="identity-console-template"',html)
        self.assertNotIn('<button id="return-console"',html)
        self.assertNotIn('id="identity-console-links"',html)
        self.assertIn('id="identity-sections-template"',html)
        css=(UI/'static/identity-access.css').read_text()
        self.assertIn('max-width:none; padding:0',css)
        self.assertIn('identity-menu-collapsed',css)
        js=(UI/'static/ui-polish.js').read_text()
        for event in ('pointerdown','pointerup','pointercancel','lostpointercapture','pointermove','keydown','keyup','blur','visibilitychange'):
            self.assertIn('"'+event+'"',js)
        self.assertIn('createElementNS',js)
        self.assertNotIn('button.textContent = "Ver"',js)
        nav=(UI/'static/identity-access.js').read_text()
        self.assertIn('allowed.has("/home")',nav)
        self.assertIn('session.role !== "ADMIN"',nav)
        self.assertIn('id="return-console-header" type="button" class="header-icon"',html)
        self.assertRegex(html, r'<button id="return-console-header"[^>]+ hidden>')
        self.assertLess(html.index('id="return-console-header"'), html.index('id="appearance-menu"'))
        self.assertIn('const canReturn = full && allowedConsoleReturn();',nav)
        for name in ("return-console-header",):
            self.assertIn(f'byId("{name}").hidden = !canReturn;',nav)
            self.assertIn(f'byId("{name}").addEventListener("click", returnToConsole);',nav)
        self.assertIn('#return-console-header { width:36px; height:36px;',css)
        # Ejecutamos la guarda del único acceso sobre estados sintéticos, sin abrir una sesión real.
        guard = nav[nav.index("function allowedConsoleReturn()"):nav.index("// Conservamos el estado visual")]
        program = r"""
const assert = require("node:assert/strict");
let session = null;
const document = {documentElement: {dataset: {allowedPages: ""}}};
const handlers = {}, destinations = [];
const location = {assign: path => destinations.push(path)};
const byId = id => ({addEventListener: (event, cb) => {assert.equal(event, "click"); handlers[id] = cb;}});
""" + guard + r"""
for (const [grant, allowed, expected] of [
  [null, "", false],
  [{scope:"FULL",role:"ADMIN"}, "/home", false],
  [{scope:"RECOVERY_REQUIRED",role:"MASTER"}, "/home", false],
  [{scope:"FULL",role:"VIEWER"}, "", false],
  ...["MASTER","OPERATOR","SUPPORT","AUDITOR","VIEWER"].map(role => [{scope:"FULL",role}, "/home", true])
]) {
  session = grant; document.documentElement.dataset.allowedPages = allowed;
  destinations.length = 0;
  handlers["return-console-header"]();
  assert.deepEqual(destinations, expected ? ["/home"] : []);
}
"""
        subprocess.run(["node","-e",program],check=True)
        self.assertIn('location.assign("/home")',nav)
        self.assertIn('grid-template-columns:repeat(auto-fit,minmax(min(100%,16rem),1fr))',css)
        self.assertIn('Deberá iniciar sesión nuevamente para acceder a NETLAB360.',html)
        self.assertIn('names.includes(item.dataset.panel)',nav)
        self.assertNotIn('sessionStorage',nav)

    def test_two_step_markup(self):
        """El login inicial no contiene el código; la segunda vista está oculta por defecto."""
        html=(UI/'identity-access.html').read_text()
        first=html.split('id="signin"',1)[1].split('</form>',1)[0]
        self.assertNotIn('name="code"',first)
        self.assertNotIn('name="recovery"',first)
        self.assertIn('id="verify-panel" class="panel" hidden',html)
        self.assertIn('id="verify-login"',html)
        js=(UI/'static/identity-access.js').read_text()
        for path in ('/login/start','/login/verify','/login/cancel'):
            self.assertIn('"'+path+'"',js)
        self.assertIn('grant.mfa_required === false',js)
        self.assertNotIn('localStorage',js)
        # Las cuatro tablas conservan sus filas y ofrecen desplazamiento por teclado.
        for label in ('Historial personal de seguridad', 'Inventario de cuentas', 'Auditoría general de seguridad', 'Registro de lecturas de notificaciones'):
            self.assertIn('class="identity-table identity-table-scroll" role="region" aria-label="'+label+'" tabindex="0"',html)
        self.assertEqual(html.count('class="identity-table identity-table-scroll"'),4)
        css=(UI/'static/identity-access.css').read_text()
        self.assertIn('max-height:clamp(12rem,40vh,22rem); overflow:auto',css)
        self.assertIn('.identity-table-scroll thead th',css)
        self.assertIn('position:sticky; top:0',css)
        self.assertIn('id="verify-code-caption"',html)
        self.assertIn('byId("verify-code-caption").textContent',js)
        self.assertNotIn('label.firstChild.nodeValue',js)
        # El escudo es decorativo, local y precede la instrucción del autenticador.
        second=html.split('id="verify-panel"',1)[1].split('</section>',1)[0]
        self.assertEqual(second.count('class="identity-verify-symbol"'),1)
        self.assertIn('class="identity-verify-symbol" aria-hidden="true"',second)
        self.assertLess(second.index('class="identity-verify-symbol"'),second.index('Abra su aplicación autenticadora'))
        self.assertIn('.identity-verify-info .identity-verify-symbol',css)
