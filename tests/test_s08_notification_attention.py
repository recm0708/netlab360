"""Probamos coordinación compartida sin modificar las fuentes ni conceder ejecución."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
PACKAGE=ROOT/'servicios/consola-s08/api'
spec=importlib.util.spec_from_file_location('netlab_attention_test',PACKAGE/'__init__.py',submodule_search_locations=[str(PACKAGE)])
module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
from netlab_attention_test import notification_attention as T, notification_preferences as P, notification_center as C, storage, security

A='a'*64
B='b'*64
K='c'*64


def data():
    row={'rule':'NETLAB360S08ProbeFailed','resource':'s2-hq-tcp','started_at_utc':'2026-12-13T00:00:00+00:00','state':'firing'}
    return {'schema':C.SCHEMA,'current':{'transport':'OK','records':[row],'firing_count':1},'history':{'transport':'OK','records':[]},'network_mutations_authorized':False}


# Contrastamos coordinación e idempotencia sobre SQLite temporal sin modificar el estado operacional de las alertas.
@unittest.skipIf(os.geteuid()==0,'Persistencia bajo identidad no root')
class AttentionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.directory=Path(self.tmp.name)/'estado';storage.initialize(self.directory)
        self.key=P.event_key('current',data()['current']['records'][0])

    def view(self,owner=A,role='OPERATOR'):
        d=P.personalize(self.directory,owner,role,data());return T.decorate(self.directory,owner,role,d)['current']['records'][0]

    def act(self,actor,action,role='OPERATOR'):
        T.change(self.directory,actor,role,self.key,action)

    def test_request_claim_release_and_idempotence(self):
        self.assertTrue(self.view()['can_request_attention']);self.assertFalse((self.directory/T.NAME).exists())
        self.act(A,'request-attention');self.act(A,'request-attention')
        self.assertTrue(self.view(B,'SUPPORT')['can_claim_attention'])
        self.act(B,'claim-attention','SUPPORT');self.act(B,'claim-attention','SUPPORT')
        self.assertEqual(self.view()['attention_state'],'ASSIGNED');self.assertEqual(self.view(B,'SUPPORT')['attention_state'],'OWNED')
        with self.assertRaises(T.Conflict):self.act(A,'claim-attention')
        with self.assertRaises(T.Conflict):self.act(A,'release-attention')
        self.act(B,'release-attention','SUPPORT');self.assertEqual(self.view()['attention_state'],'QUEUED')
        with T.database(self.directory) as db:self.assertEqual(db.execute('SELECT count(*) FROM attention_events').fetchone()[0],3)
        self.assertEqual(storage.inspect(self.directory)['integrity'],'OK')

    def test_lease_expiry(self):
        with patch.object(T.time,'time',return_value=100):
            self.act(A,'request-attention');self.act(A,'claim-attention')
        with patch.object(T.time,'time',return_value=100+T.LEASE):
            self.assertEqual(self.view(B)['attention_state'],'QUEUED');self.act(B,'claim-attention')
            self.assertEqual(self.view(B)['attention_state'],'OWNED')

    def test_permission_and_no_resolution(self):
        for role in ('VIEWER','ADMIN','AUDITOR'):
            self.assertFalse(self.view(A,role)['can_request_attention'])
            with self.assertRaises(ValueError):self.act(A,'request-attention',role)
        self.act(A,'request-attention');self.act(A,'claim-attention')
        d=T.decorate(self.directory,A,'OPERATOR',P.personalize(self.directory,A,'OPERATOR',data()))
        self.assertEqual(d['current']['firing_count'],1);self.assertEqual(d['unread_count'],1)
        self.assertFalse(d['network_mutations_authorized']);self.assertFalse(d['current']['records'][0]['acknowledged'])

    def test_missing_and_symlink(self):
        d=data();d['current']['transport']='UNAVAILABLE';self.assertEqual(T.decorate(self.directory,A,'OPERATOR',d),d)
        (self.directory/T.NAME).symlink_to(self.directory/storage.DB_NAME)
        with self.assertRaises(ValueError):self.view()


AVAILABLE=all(importlib.util.find_spec(n) is not None for n in ('fastapi','httpx','pydantic','uvicorn'))

# Ejercitamos las rutas HTTP de atención con sesiones sintéticas y permisos diferentes, sin usar las cuentas instaladas.
@unittest.skipUnless(AVAILABLE and os.geteuid()!=0,'API con dependencias y usuario no root')
class HttpTests(unittest.TestCase):
    # Comprobamos la denegación al perfil de lectura, el requisito CSRF y los conflictos entre dos operadores por la misma alerta.
    def test_shared_actions_and_csrf(self):
        from fastapi.testclient import TestClient
        from netlab_attention_test import sessions
        from netlab_attention_test.main import create_app
        # Preparamos tres identidades sintéticas para contrastar la atención
        # voluntaria de alertas y sus restricciones de autorización.
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)/'estado';storage.initialize(directory);storage.migrate(directory)
            for user,role in (('operator','OPERATOR'),('second-op','OPERATOR'),('viewer','VIEWER')):
                security.create_user(directory,user,'synthetic test phrase only',role)
            key=P.event_key('current',data()['current']['records'][0]);url='/api/v1/notification-center/'+key+'/'
            def call(user,action,headers=True):
                with TestClient(create_app(directory),base_url='http://127.0.0.1:9140') as client:
                    grant=sessions.issue(directory,user);client.cookies.set('netlab360_session',grant['token'])
                    with patch.object(C,'collect',side_effect=data):
                        return client.post(url+action,headers={'Origin':'http://127.0.0.1:9140','X-CSRF-Token':grant['csrf_token']} if headers else {})
            self.assertEqual(call('viewer','request-attention').status_code,403)
            self.assertIn(call('operator','request-attention',False).status_code,(401,403))
            self.assertEqual(call('operator','request-attention').status_code,200)
            r=call('second-op','claim-attention');self.assertEqual(r.status_code,200)
            self.assertEqual(r.json()['current']['records'][0]['attention_state'],'OWNED')
            self.assertEqual(call('operator','claim-attention').status_code,409)
            self.assertEqual(call('operator','release-attention').status_code,409)
            self.assertEqual(call('second-op','release-attention').status_code,200)

    def test_pending_cannot_request(self):
        from fastapi.testclient import TestClient
        from netlab_attention_test import sessions
        from netlab_attention_test.main import create_app
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)/'estado';storage.initialize(directory);storage.migrate(directory)
            security.create_user(directory,'operator','synthetic test phrase only','OPERATOR')
            d=data();d['current']['records'][0]['state']='pending';key=P.event_key('current',d['current']['records'][0])
            with TestClient(create_app(directory),base_url='http://127.0.0.1:9140') as client:
                grant=sessions.issue(directory,'operator');client.cookies.set('netlab360_session',grant['token'])
                with patch.object(C,'collect',return_value=d):
                    r=client.post('/api/v1/notification-center/'+key+'/request-attention',headers={'Origin':'http://127.0.0.1:9140','X-CSRF-Token':grant['csrf_token']})
                self.assertEqual(r.status_code,409)
                self.assertFalse((directory/T.NAME).exists())
