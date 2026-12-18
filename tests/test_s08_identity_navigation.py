"""Validamos la navegación de seis roles y los recursos del portal en ASGI aislado."""
import unittest
from unittest.mock import patch

import test_s08_identity_ui as fixture
from netlab360_accounts_candidate import identity_http as http, identity_sessions as sessions
from netlab360_accounts_candidate import identity_navigation as navigation


class NavigationTests(unittest.TestCase):
    """Utilizamos sesiones sintéticas y no consultamos proveedores de red."""
    P, Q, M = fixture.IdentityUiTests.P, fixture.IdentityUiTests.Q, fixture.IdentityUiTests.M
    rows = fixture.IdentityUiTests.rows
    fresh = fixture.IdentityUiTests.fresh
    ordinary = fixture.IdentityUiTests.ordinary
    admin_call = fixture.IdentityUiTests.admin_call
    create = fixture.IdentityUiTests.create
    setUp = fixture.IdentityUiTests.setUp
    grant = fixture.IdentityUiTests.grant
    headers = fixture.IdentityUiTests.headers

    def test_anonymous_and_restricted(self):
        for path in navigation.PAGE_PERMISSIONS:
            self.assertEqual(self.client.get(path, follow_redirects=False).headers['location'], '/login')
        self.grant(force=True)
        for path in navigation.PAGE_PERMISSIONS:
            self.assertEqual(self.client.get(path, follow_redirects=False).headers['location'], '/identity-access')
        self.assertEqual(self.client.get('/ui/static/plotly.js').status_code, 403)

    # Contrastamos las páginas permitidas a VIEWER y las denegaciones de diagnóstico; verificamos también que blob solo se admite donde se requieren gráficas.
    def test_viewer_operational_pages(self):
        self.grant()
        page = self.client.get('/home')
        self.assertEqual(page.status_code, 200)
        self.assertIn('data-identity-mode="v4"', page.text)
        self.assertIn('data-identity-role="VIEWER"', page.text)
        csp = page.headers['content-security-policy']
        self.assertIn('img-src data:;', csp)
        self.assertEqual(csp.count('img-src'), 1)
        self.assertIn("script-src 'self';", csp)
        self.assertIn("form-action 'none';", csp)
        plot_csp = self.client.get('/observability').headers['content-security-policy']
        self.assertIn('img-src data: blob:;', plot_csp)
        self.assertEqual(plot_csp.count('img-src'), 1)
        self.assertEqual(self.client.get('/diagnostics').status_code, 403)
        self.assertEqual(self.client.get('/debug').status_code, 403)
        self.assertEqual(self.client.get('/incidents').status_code, 403)
        self.assertEqual(self.client.get('/administration').status_code, 200)
        self.assertEqual(self.client.get('/copilot').status_code, 200)

    def test_master_and_support(self):
        self.grant(role='SUPPORT')
        for path in ('/diagnostics', '/debug', '/intelligence', '/rfcs'):
            self.assertEqual(self.client.get(path).status_code, 200)
        master = sessions.login(self.directory, self.M, self.P, self.fresh(), self.key)
        self.assertIsNotNone(master)
        self.client.cookies.set(http.COOKIE, master['token'])
        for path in navigation.PAGE_PERMISSIONS:
            self.assertEqual(self.client.get(path).status_code, 200)

    def test_policy_all_roles(self):
        # Contrastamos el catálogo con la política y las restricciones de MFA/alcance.
        for role in ('MASTER', 'ADMIN', 'OPERATOR', 'SUPPORT', 'AUDITOR', 'VIEWER'):
            grant = {'role': role, 'scope': 'FULL', 'mfa_verified': role in ('MASTER','ADMIN')}
            paths = navigation.allowed_pages(grant)
            self.assertIn('/administration', paths)
            self.assertEqual('/debug' in paths, role in ('MASTER','OPERATOR','SUPPORT'))
            self.assertEqual('/diagnostics' in paths, role in ('MASTER','OPERATOR','SUPPORT'))
            self.assertEqual('/home' in paths, role != 'ADMIN')
            self.assertEqual(navigation.allowed_pages(dict(grant, scope='RECOVERY_REQUIRED')), ())
            if role in ('ADMIN','MASTER'):
                self.assertEqual(navigation.allowed_pages(dict(grant,mfa_verified=False)), ())

    def test_admin_and_auditor_navigation(self):
        # El guard recibe una identidad ya resuelta; las pruebas de login/MFA real son independientes.
        with patch.object(navigation.sessions, 'resume', return_value={'role':'ADMIN','scope':'FULL','mfa_verified':True}):
            self.assertEqual(self.client.get('/home', follow_redirects=False).headers['location'], '/administration')
            self.assertEqual(self.client.get('/topology').status_code, 403)
        self.grant(role='AUDITOR')
        self.assertEqual(self.client.get('/incidents').status_code, 200)
        self.assertEqual(self.client.get('/diagnostics').status_code, 403)

    def test_assets_and_contract(self):
        self.grant()
        for name in navigation.ASSETS:
            result = self.client.get('/ui/static/' + name)
            self.assertEqual(result.status_code, 200)
            self.assertIn('no-store', result.headers['cache-control'])
        self.assertEqual(self.client.get('/ui/static/login.js').status_code, 404)
        appjs = (fixture.UI/'static/app.js').read_text()
        for marker in ('data-identity-mode', 'data-allowed-pages', '/api/v1/identity/resume', 'data.scope !== "FULL"'):
            self.assertIn(marker, appjs)
        self.assertEqual(self.client.post('/api/v1/auth/login', json={}).status_code, 404)
