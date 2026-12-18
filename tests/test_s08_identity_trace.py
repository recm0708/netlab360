"""Trazabilidad RFC con transportes inertes y arranque v4 de ensayo."""
import hashlib
import json
import subprocess
import sys
import unittest
from unittest.mock import patch

import test_s08_identity_rfc as fixture
from netlab360_accounts_candidate import rfc_supervised_admin as protected, rfc_trace, service_runtime
from netlab360_accounts_candidate import identity_custody as custody, identity_sessions as sessions


class TraceTests(unittest.TestCase):
    """Reutilizamos la preparación de SQLite y no abrimos sockets de servicio."""
    P,Q,M=fixture.RfcIdentityTests.P,fixture.RfcIdentityTests.Q,fixture.RfcIdentityTests.M
    rows=fixture.RfcIdentityTests.rows
    fresh=fixture.RfcIdentityTests.fresh
    ordinary=fixture.RfcIdentityTests.ordinary
    admin_call=fixture.RfcIdentityTests.admin_call
    create=fixture.RfcIdentityTests.create
    grant=fixture.RfcIdentityTests.grant
    headers=fixture.RfcIdentityTests.headers
    submit=fixture.RfcIdentityTests.submit

    def setUp(self):
        fixture.RfcIdentityTests.setUp(self)
        self.store.audit_verify=self.verify

    def verify(self, actor, digest, scope):
        """Ejecutamos el mismo verificador aislado con ruta y reloj de ensayo."""
        code=protected.CHECK_TRACE.replace("Path('/var/lib/netlab360-s08-console/estado/consola.sqlite3')",'Path('+repr(str(self.path))+')').replace('now=int(time.time())','now='+str(self.clock.return_value))
        result=subprocess.run([sys.executable,'-I','-B','-c',code],input=json.dumps([actor,digest,scope]),text=True,capture_output=True,timeout=10)
        return result.returncode==0 and result.stdout.strip()=='VALID'

    def seed_requests(self):
        grant=self.grant('OPERATOR',name='trace-op')
        self.assertEqual(self.submit(grant).status_code,202)
        return grant

    def test_auditor_and_master(self):
        """Verificamos el alcance completo y la medición sin atribuir duración a solicitudes pendientes."""
        self.seed_requests()
        for role in ('AUDITOR','MASTER'):
            self.grant(role,name='trace-auditor')
            response=self.client.get('/api/v1/rfcs/audit')
            self.assertEqual(response.status_code,200,response.text)
            body=response.json()
            self.assertEqual(body['scope'],'full')
            self.assertEqual(body['records'][0]['actor'],'trace-op')
            record = body['records'][0]
            self.assertEqual(set(record), {
                'id', 'actor', 'action', 'state',
                'admin_id', 'reason', 'execution_ms',
                'execution_live', 'display_seq', 'finished_utc',
            })
            self.assertEqual(record['state'], 'PENDING')
            self.assertIsNone(record['execution_ms'])
            self.assertIs(record['execution_live'], False)
            self.assertEqual(record['display_seq'], 1)
            self.assertIsNone(record['finished_utc'])
            self.assertNotIn('admin_digest', record)
            self.assertNotIn('digest', record)
            self.assertFalse(body['execution_enabled'])

    def test_support_summary(self):
        self.seed_requests();self.grant('SUPPORT',name='trace-support')
        body=self.client.get('/api/v1/rfcs/audit').json()
        self.assertEqual(body['scope'],'summary')
        self.assertEqual(body['records'],[{'action':'WAN_PRIMARY','state':'PENDING','count':1}])
        self.assertEqual(self.client.get('/api/v1/rfcs/audit?offset=1').status_code,400)
        self.assertEqual(self.client.get('/api/v1/rfcs/audit?scope=full').status_code,400)

    def test_denied_roles_and_restricted(self):
        self.assertEqual(self.client.get('/api/v1/rfcs/audit').status_code,401)
        for role in ('VIEWER','OPERATOR'):
            self.grant(role,name='trace-'+role.lower())
            self.assertEqual(self.client.get('/api/v1/rfcs/audit').status_code,403)
        self.grant('AUDITOR',name='trace-temp',force=True)
        self.assertEqual(self.client.get('/api/v1/rfcs/audit').status_code,403)
        self.assertFalse(self.calls)

    def test_broker_independent_scope(self):
        grant=self.grant('SUPPORT',name='trace-support')
        msg={'op':'supervised_audit','actor':grant['username'],'session':hashlib.sha256(grant['token'].encode()).hexdigest(),'scope':'full','offset':0}
        self.assertFalse(self.store.dispatch(997,msg)['ok'])
        msg['scope']='summary'
        self.assertFalse(self.store.dispatch(998,msg)['ok'])
        self.assertTrue(self.store.dispatch(997,msg)['ok'])
        self.assertTrue(sessions.logout(self.directory,grant['token'],grant['csrf_token']))
        self.assertFalse(self.store.dispatch(997,msg)['ok'])

    def test_v6_trace_scope_and_revocation(self):
        """El verificador de trazabilidad conserva la separación entre resumen y alcance completo."""
        from netlab360_accounts_candidate import identity_archive as archive, identity_idle as idle
        archive.migrate_v5(self.directory)
        idle.migrate_v6(self.directory)
        self.test_broker_independent_scope()
        auditor = self.grant('AUDITOR',name='v6-auditor')
        digest = hashlib.sha256(auditor['token'].encode()).hexdigest()
        self.assertTrue(self.verify(auditor['username'],digest,'full'))
        self.assertFalse(self.verify(auditor['username'],digest,'summary'))

    def test_approval_scope_only_master_and_explicit_activation(self):
        """Un auditor no recibe el digest de aprobación; MASTER requiere activación expresa."""
        from fastapi.testclient import TestClient
        from netlab360_accounts_candidate import main, identity_http as http
        self.seed_requests()
        for role in ('AUDITOR', 'SUPPORT', 'OPERATOR'):
            grant = self.grant(role, name='queue-'+role.lower())
            digest = hashlib.sha256(grant['token'].encode()).hexdigest()
            self.assertFalse(self.verify(grant['username'], digest, 'approval'))
        grant = self.grant('MASTER')
        self.assertEqual(self.client.get('/api/v1/rfcs/audit?scope=approval').status_code, 403)
        with TestClient(main.create_app(
            self.directory, identity_key=self.key,
            rfc_transport=lambda p: self.store.dispatch(997, p),
            rfc_approval_transport=lambda p: 'DENIED',
        ), base_url=fixture.ORIGIN) as client:
            client.cookies.set(http.COOKIE, grant['token'])
            response = client.get('/api/v1/rfcs/audit?scope=approval')
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['records'][0]['actor'], 'trace-op')
            self.assertRegex(response.json()['records'][0]['digest'], '^[a-f0-9]{64}$')
            auditor = self.grant('AUDITOR', name='queue-audit2')
            client.cookies.set(http.COOKIE, auditor['token'])
            self.assertEqual(client.get('/api/v1/rfcs/audit?scope=approval').status_code, 403)

    def test_projection_and_readonly(self):
        self.seed_requests()
        # Consultar no expira ni modifica registros, incluso cuando el TTL haya pasado.
        before=self.store.local_list()
        result=rfc_trace.read(self.store,'full',0)
        self.assertEqual(result['records'][0]['state'],before[0]['state'])
        result['records'][0]['session']='synthetic-secret'
        with self.assertRaises(ValueError):rfc_trace.projection(result,'full',0)

    def test_runtime_explicit_and_key_required(self):
        with patch.object(service_runtime.broker_client,'check_identity'), patch.object(service_runtime.jobs,'recover_interrupted') as recover:
            with self.assertRaises(FileNotFoundError):
                with service_runtime.dedicated_app(self.directory,identity_v4=True):pass
            recover.assert_not_called()
            # La clave de ensayo se escribe una sola vez, sin registrar su contenido.
            path=self.directory/custody.KEY_NAME
            with path.open('xb') as stream:stream.write(self.key)
            path.chmod(0o600)
            with service_runtime.dedicated_app(self.directory,identity_v4=True) as app:
                self.assertTrue(app.state.identity_v4_enabled)
            recover.assert_called_once_with(self.directory)

