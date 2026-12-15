"""Pruebas de HTTP y sesión con transporte de propuesta inerte e inyectado."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import test_s08_ui as ui

@unittest.skipUnless(ui.AVAILABLE and os.geteuid()!=0,'API S08 con dependencias y sin root')
class SupervisedHttpTests(unittest.TestCase):
    # Creamos bases temporales y un transporte inerte; no se ejecuta ningún cambio de red.
    def setUp(self):
        ui.UIHttpTests.setUp(self)
        from fastapi.testclient import TestClient
        from netlab360_s08_ui.main import create_app
        from netlab360_s08_ui.rfc_supervised_store import SupervisedStore
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.store=SupervisedStore(Path(self.tmp.name),997)
        self.client2=TestClient(create_app(self.directory,rfc_transport=lambda p:self.store.dispatch(997,p)),base_url='http://127.0.0.1:9140');self.addCleanup(self.client2.close)
        self.rid='1'*32
    # Emitimos sesiones sintéticas con el origen y CSRF exigidos por el contrato.
    def login(self,name='operator',role='OPERATOR'):
        ui.security.create_user(self.directory,name,'synthetic test phrase only',role)
        issued=ui.sessions.issue(self.directory,name)
        self.client2.cookies.set('netlab360_session',issued['token'])
        return {'Origin':'http://127.0.0.1:9140','X-CSRF-Token':issued['csrf_token']}
    def submit(self,headers,**fields):
        data=dict(id=self.rid,action='WAN_PRIMARY');data.update(fields)
        return self.client2.post('/api/v1/rfcs/requests',headers=headers,json=data)
    # Rechazos de acceso anónimo y escrituras de un perfil de lectura.
    def test_anonymous(self):
        self.assertEqual(self.client2.get('/api/v1/rfcs/requests').status_code,401)
        self.assertEqual(self.submit({}).status_code,401)
    def test_viewer(self):
        h=self.login('viewer','VIEWER');self.assertEqual(self.client2.get('/api/v1/rfcs/catalog').status_code,200);self.assertEqual(self.submit(h).status_code,403)
    # La repetición del identificador conserva el digest; cancelar no consume autoridad de red.
    def test_operator_idempotent_cancel(self):
        h=self.login();a=self.submit(h);self.assertEqual(a.status_code,202);b=self.submit(h);self.assertEqual(b.status_code,202);self.assertEqual(a.json()['request']['digest'],b.json()['request']['digest']);self.assertFalse(a.json()['network_mutations_authorized']);self.assertNotIn('session',a.json()['request']);self.assertEqual(self.client2.get('/api/v1/rfcs/requests').json()['requests'][0]['id'],self.rid)
        c=self.client2.post('/api/v1/rfcs/requests/'+self.rid+'/cancel',headers=h,json={});self.assertEqual(c.status_code,200);self.assertEqual(c.json()['request']['state'],'CANCELLED')
    # Una segunda sesión no puede leer solicitudes ajenas.
    def test_cross_session_denied(self):
        h=self.login();self.assertEqual(self.submit(h).status_code,202);self.login('second');self.assertEqual(self.client2.get('/api/v1/rfcs/requests/'+self.rid).status_code,404);self.assertEqual(self.client2.get('/api/v1/rfcs/requests').json()['requests'],[])
    # Los controles HTTP preceden a la persistencia; se rechazan parámetros libres.
    def test_bad_csrf_and_origin(self):
        h=self.login();self.assertEqual(self.submit({}).status_code,403);self.assertEqual(self.submit(dict(h,Origin='http://example.invalid')).status_code,403)
    def test_arbitrary(self):
        h=self.login();self.assertEqual(self.submit(h,action='ens33').status_code,400);self.assertEqual(self.submit(h,command='ip link').status_code,400);self.assertEqual(self.submit(h,id='invalid').status_code,400)
    # Ninguna ruta web permite aprobar o ejecutar intervenciones administrativas.
    def test_expanded_catalog_and_inert_request(self):
        h=self.login(); result=self.client2.get('/api/v1/rfcs/catalog')
        self.assertEqual(result.status_code,200)
        data=result.json();self.assertEqual(len(data['scenarios']),42)
        self.assertEqual(set(data['resilience']['scenarios']),{r['action'] for r in data['scenarios']})
        self.assertFalse(data['network_mutations_authorized'])
        preview=self.client2.post('/api/v1/rfcs/preview',headers=h,json={'action':'MULTISITE_ISOLATE'})
        self.assertEqual(preview.status_code,200);self.assertFalse(preview.json()['approval_granted'])
        request=self.submit(h,action='MULTISITE_ISOLATE')
        self.assertEqual(request.status_code,202);self.assertEqual(request.json()['request']['state'],'PENDING')
        self.assertFalse(request.json()['execution_enabled']);self.assertFalse(request.json()['network_mutations_authorized'])
        self.assertEqual(self.client2.post('/api/v1/rfcs/requests/'+self.rid+'/execute',headers=h,json={}).status_code,404)

    def test_expanded_viewer_cannot_request(self):
        h=self.login('viewer','VIEWER');result=self.client2.get('/api/v1/rfcs/catalog')
        self.assertEqual(result.status_code,200);self.assertEqual(len(result.json()['scenarios']),42)
        self.assertEqual(self.submit(h,action='SITE_ISOLATE_S2').status_code,403)

    def test_no_web_authority(self):
        h=self.login()
        for path in ('/api/v1/rfcs/approve','/api/v1/rfcs/execute','/api/v1/rfcs/requests/'+self.rid+'/execute'):
            self.assertEqual(self.client2.post(path,headers=h,json={}).status_code,404)
        self.assertEqual(self.client2.get('/rfcs').status_code,200)
        self.assertEqual(self.client2.get('/ui/static/rfcs.js').status_code,200)
