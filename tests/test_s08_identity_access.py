"""Validamos autorización granular en lectores HTTP, sin acceder a infraestructura activa."""
import unittest
from unittest.mock import patch
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
import test_s08_identity_http as fixture
from netlab360_accounts_candidate import identity_access as access, identity_http as http
from netlab360_accounts_candidate import identity_sessions as sessions
from netlab360_accounts_candidate import source_http, topology_http, alerts_http, rca_http, aiops_http, rag_http

ORIGIN = fixture.ORIGIN


class OperationalAccessTests(unittest.TestCase):
    """Reutilizamos identidades sintéticas y registramos únicamente los lectores seleccionados."""
    P, Q, M = fixture.IdentityHttpTests.P, fixture.IdentityHttpTests.Q, fixture.IdentityHttpTests.M
    rows = fixture.IdentityHttpTests.rows
    fresh = fixture.IdentityHttpTests.fresh
    ordinary = fixture.IdentityHttpTests.ordinary
    admin_call = fixture.IdentityHttpTests.admin_call
    create = fixture.IdentityHttpTests.create

    # Registramos los consumidores operacionales sobre la aplicación aislada
    # de identidad para contrastar sus permisos efectivos.
    def setUp(self):
        fixture.IdentityHttpTests.setUp(self)
        app = self.client.app
        app.state.identity_v4_enabled = True
        source_http.register_sources(app, self.directory)
        topology_http.register_topology(app, self.directory)
        alerts_http.register_alerts(app, self.directory)
        rca_http.register_rca(app, self.directory)
        aiops_http.register_aiops(app, self.directory)
        rag_http.register_rag(app, self.directory)

        # Este endpoint de prueba permite observar permisos sin invocar un lector de red.
        @app.get('/test/permission/{permission}')
        def permission(request: Request, permission: str):
            return access.authorize(request, self.directory, permission)

    def set_grant(self, grant):
        """Entregar el token solo al cliente ASGI; no incluirlo en mensajes de prueba."""
        self.client.cookies.clear()
        self.client.cookies.set(http.COOKIE, grant['token'])

    def ordinary_grant(self, role='VIEWER', force=False):
        grant = self.ordinary(role=role, force=force)
        self.set_grant(grant)
        return grant

    def test_anonymous_and_legacy_cookie(self):
        for path in ('/api/v1/topology','/api/v1/sources','/api/v1/rca','/api/v1/aiops','/api/v1/alerts'):
            self.assertEqual(self.client.get(path).status_code,401)
        grant = self.ordinary_grant()
        self.client.cookies.clear()
        self.client.cookies.set(access.COOKIE,grant['token'])
        self.assertEqual(self.client.get('/api/v1/topology').status_code,401)

    def test_viewer_and_topology(self):
        self.ordinary_grant()
        with patch.object(topology_http.topology_reader,'collect',return_value={'synthetic':True}) as reader:
            self.assertEqual(self.client.get('/api/v1/topology').json(),{'synthetic':True})
            reader.assert_called_once()
        for path in ('/api/v1/rca','/api/v1/aiops','/api/v1/alerts/notifications/validation'):
            self.assertEqual(self.client.get(path).status_code,403)

    def test_temporary_session_denied(self):
        self.ordinary_grant(force=True)
        with patch.object(topology_http.topology_reader,'collect') as reader:
            self.assertEqual(self.client.get('/api/v1/topology').status_code,403)
            reader.assert_not_called()
        self.assertEqual(self.client.get('/api/v1/identity/me').status_code,200)

    def test_master_effective_role(self):
        grant=sessions.login(self.directory,self.M,self.P,self.fresh(),self.key)
        self.set_grant(grant)
        for perm in ('network:read','rca:read','probes:execute','rfcs:create'):
            result=self.client.get('/test/permission/'+perm)
            self.assertEqual(result.status_code,200)
            self.assertEqual(result.json()['role'],'MASTER')
            self.assertFalse(result.json()['network_mutations_authorized'])
            self.assertNotIn('csrf_token',result.json())
        self.assertEqual(self.client.get('/test/permission/root:execute').status_code,403)

    def test_support_audit_scope(self):
        self.ordinary_grant('SUPPORT')
        for perm in ('network:read','rca:read','probes:limited'):
            self.assertEqual(self.client.get('/test/permission/'+perm).status_code,200)
        for perm in ('probes:execute','rfcs:create','accounts:create'):
            self.assertEqual(self.client.get('/test/permission/'+perm).status_code,403)

    def test_rag_origin_and_csrf(self):
        grant=self.ordinary_grant()
        path='/api/v1/rag/last'
        self.assertEqual(self.client.post(path).status_code,403)
        self.assertEqual(self.client.post(path,headers={'Origin':ORIGIN,'X-CSRF-Token':'bad'}).status_code,403)
        result=self.client.post(path,headers={'Origin':ORIGIN,'X-CSRF-Token':grant['csrf_token']})
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json(),{'exchange':None,'history':[]})

    def test_revoke_during_acquisition(self):
        grant=self.ordinary_grant()
        def revoke():
            self.assertTrue(sessions.logout(self.directory,grant['token'],grant['csrf_token']))
            return {'synthetic':True}
        with patch.object(topology_http.topology_reader,'collect',side_effect=revoke):
            result=self.client.get('/api/v1/topology')
        self.assertIn(result.status_code,(401,403))
        self.assertNotIn('synthetic',result.text)

    def test_legacy_mode_not_projected(self):
        # Simulamos el contrato de v3 para comprobar que no se mezcla con la cookie v4.
        self.client.app.state.identity_v4_enabled=False
        self.client.cookies.set(access.COOKIE,'legacy-token')
        with patch.object(access.sessions,'resolve',return_value={'username':'legacy','role':'VIEWER','network_mutations_authorized':False}) as resolve:
            result=self.client.get('/test/permission/network:read')
            self.assertEqual(result.json()['role'],'VIEWER')
            resolve.assert_called_once_with(self.directory,'legacy-token')
