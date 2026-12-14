"""Validamos las RFC candidatas y el ensamblador ASGI sin ejecutar intervenciones."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import test_s08_identity_http as fixture
from fastapi.testclient import TestClient
from netlab360_accounts_candidate import identity_http as http, identity_sessions as sessions
from netlab360_accounts_candidate import identity_mfa as mfa, identity_access as access
from netlab360_accounts_candidate import main, rfc_supervised_admin as protected
from netlab360_accounts_candidate.rfc_supervised_store import SupervisedStore

ORIGIN = fixture.ORIGIN
PREFIX = '/api/v1/rfcs'


class RfcIdentityTests(unittest.TestCase):
    """Cada prueba utiliza SQLite sintético y un transporte de solicitudes inerte."""
    P, Q, M = fixture.IdentityHttpTests.P, fixture.IdentityHttpTests.Q, fixture.IdentityHttpTests.M
    rows = fixture.IdentityHttpTests.rows
    fresh = fixture.IdentityHttpTests.fresh
    ordinary = fixture.IdentityHttpTests.ordinary
    admin_call = fixture.IdentityHttpTests.admin_call
    create = fixture.IdentityHttpTests.create

    def setUp(self):
        fixture.IdentityHttpTests.setUp(self)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = SupervisedStore(Path(temp.name),997)
        self.calls = []
        def transport(payload):
            # El broker sintético solo persiste propuestas; no llama a ningún controlador root.
            self.calls.append(payload.copy())
            return self.store.dispatch(997,payload)
        self.client = TestClient(main.create_app(self.directory,identity_key=self.key,rfc_transport=transport),base_url=ORIGIN)
        self.addCleanup(self.client.close)

    def grant(self, role='VIEWER', force=False, name='test-view'):
        """Autenticar una identidad sintética sin imprimir tokens ni credenciales."""
        result = (sessions.login(self.directory,self.M,self.P,self.fresh(),self.key)
                  if role=='MASTER' else self.ordinary(name=name,role=role,force=force))
        self.assertIsNotNone(result)
        self.client.cookies.clear()
        self.client.cookies.set(http.COOKIE,result['token'])
        return result

    def headers(self, grant):
        return {'Origin':ORIGIN,'X-CSRF-Token':grant['csrf_token']}

    def submit(self, grant):
        return self.client.post(PREFIX+'/requests',headers=self.headers(grant),json={'id':'1'*32,'action':'WAN_PRIMARY'})

    def check(self, grant, actor=None):
        """Ejecutar solo el verificador leído del módulo, con ruta y reloj sintéticos."""
        code=protected.CHECK.replace("Path('/var/lib/netlab360-s08-console/estado/consola.sqlite3')",'Path('+repr(str(self.path))+')').replace('now=int(time.time())','now='+str(self.clock.return_value))
        result=subprocess.run([sys.executable,'-I','-B','-c',code],input=json.dumps([actor or grant['username'],hashlib.sha256(grant['token'].encode('ascii')).hexdigest()]),text=True,capture_output=True,timeout=10)
        return result.returncode==0 and result.stdout.strip()=='VALID'

    def test_protected_v5_preserves_permission_and_revocation(self):
        from netlab360_accounts_candidate import identity_archive as archive
        archive.migrate_v5(self.directory)
        grant = self.grant('OPERATOR',name='test-op')
        self.assertTrue(self.check(grant))
        self.assertEqual(self.submit(grant).status_code,202)
        self.assertTrue(self.admin_call(archive.archive_account,'test-op'))
        self.assertFalse(self.check(grant))
        self.assertEqual(self.submit(grant).status_code,401)

    def test_protected_v6_preserves_scope_expiry_and_revocation(self):
        """El comprobador aislado admite v6 sin aceptar roles, sesiones o plazos inválidos."""
        from netlab360_accounts_candidate import identity_archive as archive, identity_idle as idle
        archive.migrate_v5(self.directory)
        idle.migrate_v6(self.directory)
        grant = self.grant('OPERATOR',name='v6-op')
        self.assertTrue(self.check(grant))
        self.assertFalse(self.check(grant,actor='wrong-op'))
        self.clock.return_value = grant['expires_at']
        self.assertFalse(self.check(grant))
        self.clock.return_value = grant['server_now']
        self.assertTrue(sessions.logout(self.directory,grant['token'],grant['csrf_token']))
        self.assertFalse(self.check(grant))
        support = self.grant('SUPPORT',name='v6-support')
        self.assertFalse(self.check(support))
        self.assertEqual(self.calls,[])

    def test_assembled_v4_no_legacy_auth_or_ui(self):
        self.assertEqual(self.client.get('/healthz').status_code,200)
        self.assertEqual(self.client.post('/api/v1/auth/login',json={}).status_code,404)
        # La navegación integrada redirige el acceso anónimo, sin registrar el login legado.
        self.assertEqual(self.client.get('/home',follow_redirects=False).headers['location'],'/login')
        grant=self.grant('MASTER')
        self.assertEqual(self.client.get('/api/v1/identity/me').json()['role'],'MASTER')
        self.assertEqual(self.client.get(PREFIX+'/catalog').status_code,200)
        schema=self.client.get('/openapi.json').json()['paths']
        self.assertEqual(schema['/api/v1/identity/accounts/{target}/archive']['post']['summary'],'Archivar cuenta')
        self.grant('OPERATOR',name='docs-op')
        schema=self.client.get('/openapi.json').json()['paths']
        self.assertFalse(any(p.startswith('/api/v1/identity/accounts') for p in schema))
        self.assertNotIn('/api/v1/rfcs/audit',schema)
        self.assertEqual(schema['/api/v1/identity/login/verify']['post']['summary'],'Verificar segundo factor')
        self.grant('SUPPORT',name='docs-support')
        schema=self.client.get('/openapi.json').json()['paths']
        self.assertFalse(any(p.startswith('/api/v1/rfcs/requests') for p in schema))
        self.assertFalse(any(p.startswith('/api/v1/identity/accounts') for p in schema))
        self.client.cookies.clear()
        self.client.cookies.set(access.COOKIE,grant['token'])
        self.assertEqual(self.client.get(PREFIX+'/catalog').status_code,401)

    def test_master_request_no_authority(self):
        grant=self.grant('MASTER')
        result=self.submit(grant)
        self.assertEqual(result.status_code,202)
        self.assertFalse(result.json()['network_mutations_authorized'])
        self.assertFalse(result.json()['approval_granted'])
        self.assertFalse(result.json()['execution_enabled'])
        self.assertEqual(self.calls[0]['actor'],self.M)
        self.assertEqual(self.calls[0]['session'],hashlib.sha256(grant['token'].encode('ascii')).hexdigest())
        self.assertNotIn('session',result.json()['request'])
        self.assertEqual(self.client.post(PREFIX+'/execute',headers=self.headers(grant),json={}).status_code,404)
        self.assertTrue(self.check(grant))

    def test_operator_owner_and_cross_session(self):
        first=self.grant('OPERATOR',name='first-op')
        self.assertEqual(self.submit(first).status_code,202)
        second=self.grant('OPERATOR',name='second-op')
        self.assertEqual(self.client.get(PREFIX+'/requests/'+'1'*32).status_code,404)
        self.assertTrue(self.check(second))
        self.assertFalse(self.check(second,actor='first-op'))

    def test_support_auditor_viewer_catalog_only(self):
        for role in ('SUPPORT','AUDITOR','VIEWER'):
            grant=self.grant(role,name='test-'+role.lower())
            response=self.client.get(PREFIX+'/catalog')
            self.assertEqual(response.status_code,200)
            self.assertFalse(response.json()['supervised_requests_enabled'])
            self.assertEqual(self.submit(grant).status_code,403)
            self.assertFalse(self.check(grant))
        self.assertEqual(self.calls,[])

    def test_temporary_and_csrf_denied(self):
        grant=self.grant('OPERATOR',force=True)
        self.assertEqual(self.submit(grant).status_code,403)
        self.assertFalse(self.check(grant))
        grant=self.grant('OPERATOR',name='other-op')
        self.assertEqual(self.client.post(PREFIX+'/requests',json={'id':'1'*32,'action':'WAN_PRIMARY'}).status_code,403)
        self.assertEqual(self.calls,[])

    def test_protected_requires_context_and_mfa(self):
        grant=self.grant('MASTER')
        self.assertTrue(self.check(grant))
        with mfa.transaction(self.directory) as db:
            db.execute("UPDATE identity_session_context SET factor='recovery'")
        self.assertFalse(self.check(grant))
        with mfa.transaction(self.directory) as db:
            db.execute("UPDATE identity_session_context SET factor='password'")
        self.assertFalse(self.check(grant))
        with mfa.transaction(self.directory) as db:
            db.execute('DELETE FROM identity_session_context')
        self.assertFalse(self.check(grant))

    def test_protected_revocation_and_expiry(self):
        grant=self.grant('OPERATOR')
        self.assertTrue(self.check(grant))
        self.clock.return_value=grant['expires_at']
        self.assertFalse(self.check(grant))
        self.clock.return_value=grant['server_now']
        self.assertTrue(sessions.logout(self.directory,grant['token'],grant['csrf_token']))
        self.assertFalse(self.check(grant))
