"""Contrastamos fuentes adicionales, separación de alcance y marcas de seguridad."""
from datetime import datetime, timezone, timedelta
import importlib.util
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
PACKAGE=ROOT/'servicios/consola-s08/api'
spec=importlib.util.spec_from_file_location('netlab_context_test',PACKAGE/'__init__.py',submodule_search_locations=[str(PACKAGE)])
module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
from netlab_context_test import notification_context as X, notification_preferences as P, health_summary as H
from netlab_context_test import identity_policy as policy

NOW=datetime(2026,12,13,18,0,tzinfo=timezone.utc)


def event(eid=1,kind='LOGIN_FAILED',when=NOW):
    return {'id':eid,'event':kind,'observed_at_utc':when.isoformat(),'actor':'tester','target':'tester'}


# Contrastamos catálogos, vigencia y permisos de seguridad, servicios, AIOps y RFC sin consultar proveedores reales.
class ContextTests(unittest.TestCase):
    def test_security_catalog(self):
        rows=[event(3),event(2,'LOGIN_ACCEPTED'),event(1,when=NOW-timedelta(days=91))]
        section=X.security_projection(rows,NOW)
        self.assertEqual(section['transport'],'OK');self.assertEqual(len(section['records']),1)
        record=section['records'][0];self.assertEqual(record['route'],'/administration')
        self.assertNotIn('actor',record);self.assertEqual(record['event'],'security')
        self.assertNotEqual(P.event_key('security',record),P.event_key('security',dict(record,id=4)))

    def test_security_invalid_or_partial(self):
        self.assertEqual(X.security_projection(None,NOW)['transport'],'UNAVAILABLE')
        for rows in ([event(),event()],[event(when=NOW+timedelta(seconds=1))],[dict(event(),target='bad\n')]):
            self.assertEqual(X.security_projection(rows,NOW)['transport'],'INVALID')
        self.assertTrue(X.security_projection([event(i) for i in range(1,101)],NOW)['truncated'])

    # Contrastamos la paginación completa de auditoría, sus límites y el
    # rechazo de páginas repetidas.
    def test_security_pagination_complete_and_bounded(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        now=datetime.now(timezone.utc)
        pages=[[event(i,when=now) for i in range(150,50,-1)],
               [event(i,when=now) for i in range(50,0,-1)]]
        # Aislamos el proveedor de auditoría en el paquete de prueba: la paginación no necesita MFA ni criptografía.
        # Las pruebas HTTP e identidad independientes conservan el proveedor real y sus controles de autorización.
        identity_audit=SimpleNamespace(read=Mock())
        with patch.object(module,'identity_audit',identity_audit,create=True):
            with patch.object(identity_audit,'read',side_effect=pages) as read:
                result=X.collect_security(None,'synthetic')
                self.assertEqual(len(result['records']),150);self.assertFalse(result['truncated'])
                self.assertEqual(read.call_args.kwargs['before'],51)
            with patch.object(identity_audit,'read',return_value=pages[0]),patch.object(X,'SECURITY_MAX_PAGES',1):
                result=X.collect_security(None,'synthetic')
                self.assertTrue(result['truncated']);self.assertEqual(len(result['records']),100)
            with patch.object(identity_audit,'read',side_effect=[pages[0],pages[0]]):
                self.assertEqual(X.collect_security(None,'synthetic')['transport'],'INVALID')

    def test_services_waiting_not_failure(self):
        status={'observed_at_utc':NOW.isoformat(),'valid_for_ms':1500}
        snapshot={'services':{u:'WAITING' for u in H.UNITS}}
        self.assertEqual(X.service_projection(status,snapshot)['records'],[])
        snapshot['services']['docker.service']='FAILED'
        section=X.service_projection(status,snapshot)
        self.assertEqual(section['records'],[{'title':'docker.service','detail':'FAILED'}])
        self.assertEqual(X.service_projection(dict(status,valid_for_ms=0),snapshot)['transport'],'UNAVAILABLE')
        snapshot['services']['arbitrary.service']='FAILED'
        self.assertEqual(X.service_projection(status,snapshot)['transport'],'INVALID')

    def test_advisory_abstains(self):
        data={'network_mutations_authorized':False,'confirmed_incidents':0,'status':'ABSTAIN_WINDOW',
              'intent_status':'NO_RCA','checked_at_utc':NOW.isoformat(),'valid_for_ms':0,'intent_valid_for_ms':0}
        self.assertEqual(X.advisory_projection(data)['records'][0]['detail'],'ABSTAIN_WINDOW')
        self.assertEqual(X.advisory_projection(dict(data,confirmed_incidents=1))['transport'],'INVALID')

    def test_rfc_scope(self):
        row={'action':'WAN_PRIMARY','state':'PENDING','count':2}
        reply={'schema':'NETLAB360_S08_RFC_SUPERVISED_V1','ok':True,'scope':'summary','offset':0,'next_offset':None,
               'records':[row],'approval_granted':False,'execution_enabled':False,'network_mutations_authorized':False}
        self.assertEqual(X.rfc_projection(reply,'summary')['records'],[{'title':'WAN_PRIMARY','detail':'PENDING · 2'}])
        self.assertEqual(X.rfc_projection(reply,'full')['transport'],'INVALID')
        self.assertEqual(X.rfc_projection(dict(reply,execution_enabled=True),'summary')['transport'],'INVALID')
        with patch('netlab_context_test.notification_context.rfc_projection',return_value={'transport':'OK'}) as project:
            from unittest.mock import Mock
            call=Mock(return_value=reply);X.collect_rfc(call,'tester','a'*64,'summary')
            call.assert_called_once_with({'op':'supervised_audit','actor':'tester','session':'a'*64,'scope':'summary','offset':0})
            project.assert_called_once()

    def test_permissions(self):
        for role in policy.ROLES:
            self.assertEqual(policy.allows(role,'security:audit',mfa_verified=True),role in X.SECURITY_ROLES)
            rfc=X.rfc_permission(role)
            if rfc:self.assertTrue(policy.allows(role,rfc[0],mfa_verified=True))
        self.assertFalse(policy.allows('ADMIN','alerts:read',mfa_verified=True))


AVAILABLE=all(importlib.util.find_spec(n) is not None for n in ('fastapi','httpx','pydantic','uvicorn','PIL','cryptography'))


@unittest.skipUnless(AVAILABLE and os.geteuid()!=0,'API con dependencias y usuario no root')
class SixRoleTests(unittest.TestCase):
    """Empleamos cuentas v4 sintéticas con MFA, no credenciales de la VM."""
    def setUp(self):
        import test_s08_identity_http as fixture
        self.fixture=fixture.IdentityHttpTests
        for attr in ('P','Q','M'):
            setattr(self,attr,getattr(self.fixture,attr))
        for attr in ('rows','fresh','ordinary','create','admin_call'):
            setattr(self,attr,getattr(self.fixture,attr).__get__(self,type(self)))
        self.fixture.setUp(self)

    def test_six_roles_and_marks(self):
        """Contrastamos lectura individual y masiva por los seis roles, con sesiones sintéticas y catálogo acotado."""
        from fastapi.testclient import TestClient
        from netlab360_accounts_candidate import main, identity_sessions as sessions, identity_accounts as accounts
        from netlab360_accounts_candidate import identity_http as http, notification_context as ctx, notification_center as center
        # La adquisición se sustituye por fuentes delimitadas; las sesiones y permisos son reales en SQLite sintético.
        def alerts():
            return {'schema':center.SCHEMA,'current':{'transport':'OK','records':[],'firing_count':0},
                    'history':{'transport':'OK','records':[]},'network_mutations_authorized':False}
        def sec(*args):
            return ctx.security_projection([event()],NOW)
        grants={}
        for role in ('VIEWER','OPERATOR','SUPPORT','AUDITOR'):
            grants[role]=self.ordinary(name='test-'+role.lower(),role=role)
        result=accounts.provision_account(self.directory,self.M,self.P,self.fresh(),self.key,
                                          'test-admin','ADMIN',mode='manual',initial_password=self.P)
        self.assertIsNotNone(result)
        seed=accounts.start_enrollment(self.directory,'test-admin',self.P,self.key)
        self.assertIsNotNone(accounts.confirm_enrollment(self.directory,'test-admin',self.P,self.fresh(seed),self.key))
        grants['ADMIN']=sessions.login(self.directory,'test-admin',self.P,self.fresh(seed),self.key)
        grants['MASTER']=sessions.login(self.directory,self.M,self.P,self.fresh(),self.key)
        read_shared=False
        # Sustituimos las fuentes operacionales y de seguridad para comprobar
        # los alcances sin adquirir registros privados.
        with patch.object(center,'collect',side_effect=alerts) as operational, patch.object(ctx,'collect_security',side_effect=sec) as security:
            # Contrastamos individualmente las sesiones y los permisos
            # esperados de cada perfil.
            for role,grant in grants.items():
                self.assertIsNotNone(grant,role)
                self.assertEqual(grant['scope'],'FULL',role)
                # Verificamos el alcance del registro de lecturas, su
                # paginación y la separación entre consultas propias y
                # globales.
                with TestClient(main.create_app(self.directory,identity_key=self.key),base_url='http://127.0.0.1:9140') as client:
                    client.cookies.set(http.COOKIE,grant['token'])
                    expected=role in ctx.SECURITY_ROLES
                    log=client.get('/api/v1/notification-read-log')
                    self.assertEqual(log.status_code,200,role)
                    self.assertEqual(log.json()['scope'],'global' if role in ('ADMIN','MASTER') else 'own')
                    self.assertEqual(client.get('/api/v1/notification-read-log?before=-1').status_code,400)
                    if role not in ('MASTER','ADMIN'):self.assertEqual(log.json()['records'],[])
                    first=client.get('/api/v1/notification-security')
                    self.assertEqual(first.status_code,200 if expected else 403,role)
                    if expected:
                        self.assertNotIn('current',first.json());self.assertFalse(first.json()['acknowledgement_available'])
                        self.assertEqual(first.json()['unread_count'],0 if read_shared else 1)
                        key=first.json()['security']['records'][0]['key']
                        self.assertEqual(client.post('/api/v1/notification-security/'+key+'/read').status_code,403)
                # Una instancia nueva conserva la marca pero elimina la guarda temporal de consultas del test.
                with TestClient(main.create_app(self.directory,identity_key=self.key),base_url='http://127.0.0.1:9140') as client:
                    client.cookies.set(http.COOKIE,grant['token'])
                    before=operational.call_count
                    response=client.get('/api/v1/notification-center')
                    self.assertEqual(response.status_code,403 if role=='ADMIN' else 200,role)
                    if role=='ADMIN':self.assertEqual(operational.call_count,before)
                    else:self.assertEqual('security' in response.json(),expected)
                if expected:
                    with TestClient(main.create_app(self.directory,identity_key=self.key),base_url='http://127.0.0.1:9140') as client:
                        client.cookies.set(http.COOKIE,grant['token'])
                        headers={'Origin':'http://127.0.0.1:9140','X-CSRF-Token':grant['csrf_token']}
                        response=client.post('/api/v1/notification-security/'+key+'/read',headers=headers)
                        self.assertEqual(response.status_code,200,role);self.assertEqual(response.json()['unread_count'],0)
                        self.assertTrue(response.json()['security']['records'][0]['read'])
                        read_shared=True
                        log=client.get('/api/v1/notification-read-log')
                        self.assertEqual(log.status_code,200,role)
                        self.assertEqual(len(log.json()['records']),1)
                        self.assertEqual(log.json()['records'][0]['actor'],'test-auditor')
            self.assertGreater(security.call_count,0)
            # Una nueva fuente con 150 avisos prueba que el servidor no confunde la presentación de cien con el catálogo completo.
            def many_security(*args):
                """Proyectamos un catálogo sintético que supera el máximo visible."""
                return {'transport':'OK','records':[ctx.security_projection([event(i)],NOW)['records'][0] for i in range(10,160)],'truncated':False}
            # Simulamos una fuente de seguridad extensa para comprobar la
            # lectura masiva autorizada y sus límites por perfil.
            with patch.object(ctx,'collect_security',side_effect=many_security):
                for role in ('VIEWER','OPERATOR','SUPPORT','AUDITOR','ADMIN','MASTER'):
                    grant=grants[role]
                    with TestClient(main.create_app(self.directory,identity_key=self.key),base_url='http://127.0.0.1:9140') as client:
                        client.cookies.set(http.COOKIE,grant['token'])
                        headers={'Origin':'http://127.0.0.1:9140','X-CSRF-Token':grant['csrf_token'],'X-Netlab360-Read-All':'confirmed'}
                        url='/api/v1/notification-security/read-all'
                        response=client.post(url,headers=headers)
                        self.assertEqual(response.status_code,200 if role in ctx.SECURITY_ROLES else 403,role)
                        if role in ctx.SECURITY_ROLES:
                            result=response.json();self.assertEqual(result['bulk_read']['marked_count'],150 if role=='AUDITOR' else 0)
                            self.assertTrue(result['bulk_read']['coverage_complete']);self.assertEqual(result['unread_count'],0)
                            self.assertLessEqual(len(result['security']['records']),100)
                        operational_response=client.post('/api/v1/notification-center/read-all',headers=headers)
                        self.assertEqual(operational_response.status_code,403 if role=='ADMIN' else 200,role)


class VisualTests(unittest.TestCase):
    def test_both_headers(self):
        ui=ROOT/'servicios/consola-s08/ui'
        self.assertIn('id="notification-security-option"',(ui/'index.html').read_text())
        self.assertIn('id="security-notification-menu" class="header-popover" hidden',(ui/'identity-access.html').read_text())
        js=(ui/'static/identity-access.js').read_text()
        self.assertIn('clearSecurityNotifications();',js);self.assertIn('session?.scope==="FULL"',js)
        self.assertNotIn('localStorage.',js)
