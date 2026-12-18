"""Verificamos la sección administrativa candidata y sus fronteras HTTP sin navegador real."""
import re
import unittest

import test_s08_identity_ui as fixture
from netlab360_accounts_candidate import identity_http as http, identity_sessions as sessions


class AdminUiTests(unittest.TestCase):
    """Reutilizamos una base migrada temporal y credenciales sintéticas."""
    P,Q,M=fixture.IdentityUiTests.P,fixture.IdentityUiTests.Q,fixture.IdentityUiTests.M
    rows=fixture.IdentityUiTests.rows
    fresh=fixture.IdentityUiTests.fresh
    ordinary=fixture.IdentityUiTests.ordinary
    admin_call=fixture.IdentityUiTests.admin_call
    create=fixture.IdentityUiTests.create
    setUp=fixture.IdentityUiTests.setUp
    grant=fixture.IdentityUiTests.grant
    headers=fixture.IdentityUiTests.headers

    def master(self):
        grant=sessions.login(self.directory,self.M,self.P,self.fresh(),self.key)
        self.client.cookies.set(http.COOKIE,grant['token'])
        return grant

    def test_administration_route(self):
        self.assertEqual(self.client.get('/administration',follow_redirects=False).headers['location'],'/login')
        self.grant(force=True)
        self.assertEqual(self.client.get('/administration',follow_redirects=False).headers['location'],'/identity-access')

    def test_viewer_denied_administration_data(self):
        self.grant()
        self.assertEqual(self.client.get('/administration').status_code,200)
        self.assertEqual(self.client.get(fixture.API+'/accounts').status_code,403)
        self.assertEqual(self.client.get(fixture.API+'/audit?global_view=true').status_code,403)

    def test_master_inventory_and_audit(self):
        self.master()
        page=self.client.get('/administration')
        self.assertEqual(page.status_code,200)
        self.assertIn('accounts-panel',page.text)
        self.assertEqual(self.client.get(fixture.API+'/accounts?limit=25&after=').status_code,200)
        self.assertEqual(self.client.get(fixture.API+'/audit?global_view=true&limit=50').status_code,200)

    def test_auditor_only_general_audit(self):
        self.grant(role='AUDITOR')
        self.assertEqual(self.client.get(fixture.API+'/audit?global_view=true').status_code,200)
        self.assertEqual(self.client.get(fixture.API+'/accounts').status_code,403)

    def test_markup_and_secret_lifecycle(self):
        # Comprobamos el contrato estático sin declarar aprobadas las interacciones del navegador.
        html=(fixture.UI/'identity-access.html').read_text()
        js=(fixture.UI/'static/identity-access.js').read_text()
        ids=re.findall(r'\bid="([^"\n]+)"',html)
        self.assertEqual(len(ids),len(set(ids)))
        for name in ('accounts-panel','global-audit-panel','account-secret','account-form'):
            self.assertRegex(html,rf'id="{name}"[^>]*\bhidden\b')
        for name in ('clearAccountSecret','accountResult','loadGlobalAudit','loadAccounts','acknowledge_exception','confirm_operation'):
            self.assertIn(name,js)
        for value in ('localStorage','sessionStorage','document.cookie','innerHTML'):
            self.assertNotIn(value,js)
        # Las credenciales del actor solo aparecen en el segundo formulario.
        editor=html.split('id="account-form"',1)[1].split('</form>',1)[0]
        confirm=html.split('id="account-confirm-form"',1)[1].split('</form>',1)[0]
        self.assertNotIn('name="password"',editor)
        self.assertNotIn('name="code"',editor)
        self.assertIn('name="password"',confirm)
        self.assertIn('name="code"',confirm)
        self.assertIn('id="account-confirm-dialog"',html)
        self.assertIn('id="account-state-filter"',html)
        self.assertIn('accountDialog.showModal()',js)
        self.assertIn('clearAccountConfirmation()',js)
        self.assertIn('submit("account-confirm-form"',js)
        self.assertIn('accountIconButton("trash"',js)
        self.assertIn('accountIconButton("gear"',js)
        self.assertIn('id="account-editor-dialog"',html)
        # La política usa un diálogo propio, sin transformar el permiso de gestionar cuentas.
        self.assertIn('id="idle-policy-dialog"',html)
        self.assertIn('name="minutes" type="number" min="2" max="30" step="1"',html)
        self.assertIn('item.idle_manageable===true',js)
        self.assertIn('submit("idle-policy-form"',js)
        self.assertIn('syncIdentityDeadline()',js)
        self.assertIn('accountEditor.showModal()',js)
        self.assertIn('accountEditor.close();\n  showAccountConfirmation(summary, disabling);',js)
        self.assertNotIn('value="retire"',editor)
        self.assertIn('()=>openAccountRetirement(item)',js)
        direct=js.split('function openAccountRetirement(item)',1)[1].split('function showAccountConfirmation',1)[0]
        self.assertNotIn('editAccount(',direct)
        self.assertIn('accountRetiring = true',direct)
        self.assertIn('showAccountConfirmation(',direct)
        self.assertIn('accountRetiring ? confirmation',js)
        self.assertIn('accountRetiring = false',js)
        self.assertIn('op==="retire"?"archive":op',js)
        self.assertIn('value="archived"',html)
        self.assertIn('id="account-disable-warning"',html)
        self.assertIn('archiveSupported && !item.archived',js)
        self.assertIn('item.archived ? "Solo historial"',js)
        self.assertIn('accountSymbol("shield")',js)
        self.assertNotIn('retire.textContent = "Retirar"',js)
        css=(fixture.UI/'static/identity-access.css').read_text()
        self.assertIn('color:var(--ok)',css)
        self.assertIn('button.identity-account-trash',css)
        self.assertIn('display:grid; gap:.45rem; font-size:.9rem',css)
        self.assertIn('item.enabled && item.mfa_confirmed ? "Activado" : "Deshabilitado"',js)
        self.assertIn('espere un código nuevo antes de reintentar',js)
        self.assertIn('setInterval(()=>void refreshSecurityAudit(),5000)',js)
        self.assertIn('globalBefore===null',js)
        shared=(fixture.UI/'static/ui-polish.js').read_text()
        self.assertIn('America/Panama',shared)
        self.assertIn('hourCycle: "h12"',shared)
        self.assertIn('p.day + "/" + p.month + "/" + p.year',shared)
        self.assertIn('p.second + " " + p.dayPeriod',shared)
        self.assertIn('globalThis.NetlabTime.format(value)',js)
        self.assertIn('id="global-live-state"',html)
        # Contrastamos el refinamiento #303 sin atribuir aceptación visual a comprobaciones estáticas.
        self.assertIn('id="idle-policy-dialog" class="nl-logout-dialog identity-account-confirm"',html)
        self.assertIn('id="idle-policy-close"',html)
        self.assertIn('byId("idle-policy-close").addEventListener',js)
        self.assertIn('button.disabled = typeof handler !== "function"',js)
        self.assertIn('protectedOwnAccount(item)',js)
        self.assertIn('accountIconButton("gear","Gestionar: cuenta propia protegida",null)',js)
        self.assertIn('accountIconButton("trash","Archivar: cuenta propia protegida",null)',js)
        self.assertIn('byId("appearance-menu").after(switchUser,logout)',js)
        self.assertIn('logout.classList.toggle("header-icon",headerLogout)',js)
        self.assertIn('button.identity-account-icon:disabled',css)
        # Compartimos el constructor, la geometría y el foco de las acciones de cuenta.
        self.assertIn('data-symbol="clock"',html)
        self.assertRegex(js, r'if\(item\.idle_manageable===true\)\{\s*const button=accountIconButton\("clock","Configurar inactividad: "\+item\.username,\(\)=>openIdlePolicy\(item\)\);')
        self.assertIn('button.classList.add("identity-idle-action");',js)
        self.assertIn('button.className = "identity-account-icon identity-account-" + name;',js)
        self.assertIn('button.title = label; button.setAttribute("aria-label", label);',js)
        self.assertIn('(cell.querySelector(".identity-account-actions")||cell).append(button);',js)
        common = re.search(r'#accounts-panel button\.identity-account-icon\s*\{([^}]+)\}',css)
        self.assertIsNotNone(common)
        properties = dict((k.strip(),v.strip()) for k,v in (item.split(':',1) for item in common.group(1).split(';') if ':' in item))
        self.assertEqual(properties.get('width'),'34px')
        self.assertEqual(properties.get('height'),'34px')
        self.assertEqual(properties.get('display'),'inline-grid')
        self.assertEqual(properties.get('place-items'),'center')
        self.assertIn('#accounts-panel button.identity-account-icon:focus-visible',css)
