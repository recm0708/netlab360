"""Comprobamos la autorización de trabajos y diagnóstico sin ejecutar sondas reales."""
import unittest
from unittest.mock import patch
import test_s08_identity_http as fixture
from netlab360_accounts_candidate import identity_http as http, identity_access as access
from netlab360_accounts_candidate import identity_sessions as sessions
from netlab360_accounts_candidate import jobs, jobs_http, debug_http, docs_http, source_http

ORIGIN = fixture.ORIGIN
SHORT = {'action':'test.ping.short','route':'HQ_A_S1','profile':'default'}
LONG = {'action':'test.ping.long','route':'HQ_A_S1','profile':'default'}


class OperationalJobsTests(unittest.TestCase):
    """Usamos bases sintéticas y transportes simulados; no invocamos ejecutores."""
    P, Q, M = fixture.IdentityHttpTests.P, fixture.IdentityHttpTests.Q, fixture.IdentityHttpTests.M
    rows = fixture.IdentityHttpTests.rows
    fresh = fixture.IdentityHttpTests.fresh
    ordinary = fixture.IdentityHttpTests.ordinary
    admin_call = fixture.IdentityHttpTests.admin_call
    create = fixture.IdentityHttpTests.create

    def setUp(self):
        fixture.IdentityHttpTests.setUp(self)
        app = self.client.app
        app.state.identity_v4_enabled = True
        self.transport_calls = []
        def transport(selection):
            # Una respuesta no confirmada jamás se interpreta como una prueba exitosa.
            self.transport_calls.append(selection)
            return {}
        self.transport = transport
        jobs_http.register_jobs(app,self.directory,transport)
        acquire = source_http.register_sources(app,self.directory)
        debug_http.register_debug(app,self.directory,acquire,None,None)
        docs_http.register_docs(app,self.directory)

    def grant(self, role='VIEWER', force=False):
        """Crear una identidad sintética y colocar el token exclusivamente en el cliente."""
        result = (sessions.login(self.directory,self.M,self.P,self.fresh(),self.key)
                  if role == 'MASTER' else self.ordinary(role=role,force=force))
        self.client.cookies.clear()
        self.client.cookies.set(http.COOKIE,result['token'])
        return result

    def auth(self, grant):
        return (grant['token'],grant['csrf_token'])

    def headers(self, grant):
        return {'Origin':ORIGIN,'X-CSRF-Token':grant['csrf_token']}

    def test_diagnostic_roles(self):
        self.assertEqual(self.client.get('/api/v1/debug/catalog').status_code,401)
        self.grant('VIEWER')
        self.assertEqual(self.client.get('/api/v1/debug/catalog').status_code,403)
        self.assertEqual(self.client.get('/openapi.json').status_code,403)

    def test_support_diagnostic_and_docs(self):
        self.grant('SUPPORT')
        self.assertEqual(self.client.get('/api/v1/debug/catalog').status_code,200)
        self.assertEqual(self.client.get('/openapi.json').status_code,200)
        self.assertEqual(self.client.get('/api/v1/debug/probe/unknown').status_code,404)

    def test_master_catalog(self):
        self.grant('MASTER')
        rows=self.client.get('/api/v1/jobs/catalog').json()['selections']
        self.assertIn(LONG['action'],{r['action'] for r in rows})
        self.assertTrue(all(r['execution_enabled'] for r in rows))
        self.assertEqual(self.client.get('/api/v1/debug/catalog').status_code,200)

    # Comprobamos que SUPPORT solo recibe las cuatro combinaciones autorizadas de sondas breves y HTTP; una solicitud extensa no crea trabajos ni llama al transporte.
    def test_support_catalog_and_rejection(self):
        grant=self.grant('SUPPORT')
        response=self.client.get('/api/v1/jobs/catalog')
        self.assertEqual(response.status_code,200)
        actions={r['action'] for r in response.json()['selections']}
        self.assertEqual(actions,{'test.ping.short','test.http'})
        selections=response.json()['selections']
        self.assertEqual(len(selections),4)
        self.assertEqual({(r['action'],r['route'],r['profile']) for r in selections},{
            ('test.ping.short','HQ_A_S1','default'),
            ('test.ping.short','HQ_A_S2','default'),
            ('test.ping.short','S2_A_FRONTAL_HQ','default'),
            ('test.http','S2_A_FRONTAL_HQ','default')})
        self.assertTrue(all(r['execution_enabled'] for r in selections))
        self.assertEqual(self.client.post('/api/v1/jobs',json=LONG,headers=self.headers(grant)).status_code,403)
        self.assertEqual(self.transport_calls,[])
        self.assertEqual(self.rows('SELECT COUNT(*) FROM jobs'),[(0,)])

    def test_support_submit_and_csrf(self):
        grant=self.grant('SUPPORT')
        self.assertEqual(self.client.post('/api/v1/jobs',json=SHORT).status_code,403)
        response=self.client.post('/api/v1/jobs',json=SHORT,headers=self.headers(grant))
        self.assertEqual(response.status_code,202)
        self.assertEqual(self.transport_calls,[SHORT])
        jid=response.json()['job_id']
        self.assertEqual(self.client.get('/api/v1/jobs/'+jid).status_code,200)
        self.assertEqual(self.client.get('/api/v1/jobs').status_code,200)

    def test_restricted_session_and_legacy_cookie(self):
        grant=self.grant('OPERATOR',force=True)
        self.assertEqual(self.client.get('/api/v1/jobs/catalog').status_code,403)
        self.client.cookies.clear()
        self.client.cookies.set(access.COOKIE,grant['token'])
        self.assertEqual(self.client.get('/api/v1/jobs/catalog').status_code,401)
        self.assertEqual(self.transport_calls,[])

    def test_transaction_denies_missing_and_excess_permission(self):
        grant=self.grant('SUPPORT')
        for kwargs in ({},{'auth':self.auth(grant)}):
            with self.assertRaisesRegex(ValueError,'OPERATOR_REQUIRED'):
                jobs.enqueue(self.directory,grant['username'],LONG,**kwargs)
        self.assertEqual(self.rows('SELECT COUNT(*) FROM jobs'),[(0,)])

    def test_revoked_queue_does_not_dispatch(self):
        grant=self.grant('OPERATOR')
        job=jobs.enqueue(self.directory,grant['username'],SHORT,auth=self.auth(grant))
        self.assertTrue(sessions.logout(self.directory,grant['token'],grant['csrf_token']))
        jobs_http.dispatch(self.directory,job['job_id'],self.transport,auth=self.auth(grant))
        self.assertEqual(self.transport_calls,[])
        self.assertEqual(self.rows('SELECT status FROM jobs'),[('CANCELLED',)])

    def test_v6_job_permissions_and_revoked_queue(self):
        """V6 admite trabajos autorizados y cancela reservas revocadas sin invocar el broker."""
        from netlab360_accounts_candidate import identity_archive as archive, identity_idle as idle
        archive.migrate_v5(self.directory)
        idle.migrate_v6(self.directory)
        self.test_revoked_queue_does_not_dispatch()
        self.test_master_role_not_projected_to_operator()
        self.assertEqual(self.transport_calls,[])

    def test_master_role_not_projected_to_operator(self):
        grant=self.grant('MASTER')
        job=jobs.enqueue(self.directory,grant['username'],SHORT,auth=self.auth(grant))
        self.assertEqual(job['actor_id'],self.M)
        self.assertEqual(jobs.get(self.directory,self.M,job['job_id'],auth=self.auth(grant))['actor_id'],self.M)
        self.assertEqual(jobs.request_cancel(self.directory,self.M,job['job_id'],auth=self.auth(grant))['status'],'CANCELLED')
