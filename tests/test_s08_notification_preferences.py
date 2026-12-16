"""Contrastamos lectura compartida, persistencia y separación del estado de red."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
PACKAGE=ROOT/'servicios/consola-s08/api'
spec=importlib.util.spec_from_file_location('netlab_pref_test',PACKAGE/'__init__.py',submodule_search_locations=[str(PACKAGE)])
module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
from netlab_pref_test import notification_preferences as P, notification_center as C, storage, security


def data():
    row={'rule':'NETLAB360S08ProbeFailed','resource':'s2-hq-tcp','started_at_utc':'2026-12-13T00:00:00+00:00','state':'firing'}
    return {'schema':C.SCHEMA,'current':{'transport':'OK','records':[row],'firing_count':1},'history':{'transport':'OK','records':[]},'network_mutations_authorized':False}


# Validamos lectura compartida, identidad del actor, caducidad, integridad y rechazo de enlaces simbólicos.
@unittest.skipIf(os.geteuid()==0,'Persistencia bajo identidad no root')
class PreferenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.directory=Path(self.tmp.name)/'estado';storage.initialize(self.directory);storage.migrate(self.directory)
        for u,r in [('viewer','VIEWER'),('operator','OPERATOR')]:security.create_user(self.directory,u,'synthetic test phrase only',r)
        self.a=P.owner(self.directory,{'username':'viewer'});self.b=P.owner(self.directory,{'username':'operator'})

    def test_shared_read_and_idempotence(self):
        d=P.personalize(self.directory,self.a,'VIEWER',data());key=d['current']['records'][0]['key']
        self.assertEqual(d['unread_count'],1);self.assertFalse((self.directory/P.NAME).exists())
        P.mark(self.directory,self.a,key,'read');P.mark(self.directory,self.a,key,'read')
        self.assertEqual(P.personalize(self.directory,self.a,'VIEWER',data())['unread_count'],0)
        self.assertEqual(P.personalize(self.directory,self.b,'OPERATOR',data())['unread_count'],0)
        P.mark(self.directory,self.b,key,'read')
        with P.database(self.directory) as db:
            self.assertEqual(db.execute('SELECT owner FROM preferences').fetchall(),[(self.a,)])
        self.assertFalse(P.personalize(self.directory,self.b,'OPERATOR',data())['current']['records'][0]['acknowledged'])
        self.assertEqual(storage.inspect(self.directory)['integrity'],'OK')
        self.assertEqual((self.directory/P.NAME).stat().st_mode&0o777,0o600)

    def test_shared_journal_scope_and_migration(self):
        # Creamos una base v1 con marca anterior y verificamos migración sin atribución inventada.
        import sqlite3
        old=self.directory/P.NAME
        fd=os.open(old,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(fd)
        with sqlite3.connect(old) as db:
            db.execute(P.DDL);db.execute(f'PRAGMA application_id={P.APP_ID}');db.execute('PRAGMA user_version=1')
            db.execute('INSERT INTO preferences VALUES (?,?,?,NULL)',(self.a,'f'*64,int(P.time.time())))
        self.assertEqual(P.journal(self.directory,self.a,'VIEWER')['records'],[])
        row=data()['current']['records'][0];key=P.event_key('current',row)
        P.mark(self.directory,self.a,key,'read',actor={'username':'viewer','role':'VIEWER'},kind='current',row=row)
        P.mark(self.directory,self.b,key,'read',actor={'username':'operator','role':'OPERATOR'},kind='current',row=row)
        self.assertEqual(P.journal(self.directory,self.b,'OPERATOR')['records'],[])
        self.assertEqual(P.journal(self.directory,self.b,'ADMIN')['records'],[])
        log=P.journal(self.directory,self.b,'MASTER')['records']
        self.assertEqual(len(log),1);self.assertEqual(log[0]['actor'],'viewer')
        self.assertEqual(P.journal(self.directory,self.a,'VIEWER')['records'],log)
        with P.database(self.directory) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],2)
            self.assertEqual(db.execute('SELECT count(*) FROM preferences').fetchone()[0],2)
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')

    def test_journal_security_and_pagination(self):
        # Contrastamos el cursor y la separación de registros de seguridad por permisos de lectura.
        row={'id':1,'rule':'LOGIN_FAILED','resource':'viewer','started_at_utc':'2026-12-13T00:00:00+00:00'}
        for eid in (1,2):
            row['id']=eid;key=P.event_key('security',row)
            P.mark(self.directory,self.b,key,'read',actor={'username':'operator','role':'MASTER'},kind='security',row=row)
        page=P.journal(self.directory,self.a,'ADMIN',limit=1)
        self.assertEqual(len(page['records']),1);self.assertIsNotNone(page['next_before'])
        older=P.journal(self.directory,self.a,'ADMIN',before=page['next_before'],limit=1)
        self.assertEqual(len(older['records']),1);self.assertIsNone(older['next_before'])
        self.assertNotEqual(page['records'][0]['key'],older['records'][0]['key'])
        self.assertEqual(P.journal(self.directory,self.b,'OPERATOR')['records'],[])
        self.assertEqual(P.journal(self.directory,self.a,'AUDITOR')['records'],[])

    def test_ack_not_resolution(self):
        d=P.personalize(self.directory,self.b,'OPERATOR',data());r=d['current']['records'][0]
        self.assertTrue(r['can_acknowledge']);P.mark(self.directory,self.b,r['key'],'acknowledge')
        d=P.personalize(self.directory,self.b,'OPERATOR',data());r=d['current']['records'][0]
        self.assertTrue(r['acknowledged']);self.assertTrue(r['read']);self.assertEqual(r['state'],'firing');self.assertEqual(d['current']['firing_count'],1)
        self.assertFalse(d['network_mutations_authorized'])

    def test_unknown_and_truncated(self):
        for field in ('transport','truncated'):
            d=data();d['history'][field]='UNAVAILABLE' if field=='transport' else True
            projected=P.personalize(self.directory,self.a,'VIEWER',d)
            self.assertIsNone(projected['unread_count'])
            self.assertEqual(projected['unread_visible_count'],1)
            self.assertFalse(projected['unread_complete'])

    def test_bulk_atomic_first_actor_and_capacity(self):
        """Verificamos idempotencia, primera atribución y reversión de un lote rechazado sobre SQLite temporal."""
        from concurrent.futures import ThreadPoolExecutor
        a={'username':'viewer','role':'VIEWER'};b={'username':'operator','role':'OPERATOR'}
        r1=data()['current']['records'][0];r2=dict(r1,resource='hq-s1-icmp')
        r3=dict(r1,resource='hq-s2-icmp');events=[('current',r1),('current',r2)]
        result=P.mark_many(self.directory,self.a,a,events+[events[0]])
        self.assertEqual(result,{'selected_count':2,'marked_count':2})
        self.assertEqual(P.mark_many(self.directory,self.b,b,events)['marked_count'],0)
        # El esquema ya existe; dos actores compiten por la primera lectura de la tercera alerta.
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs=[pool.submit(P.mark_many,self.directory,identity,actor,[('current',r3)]) for identity,actor in ((self.a,a),(self.b,b))]
            self.assertEqual(sum(j.result()['marked_count'] for j in jobs),1)
        log=P.journal(self.directory,self.a,'MASTER')['records']
        self.assertEqual(len(log),3);self.assertEqual({r['actor'] for r in log if r['key'] in (P.event_key('current',r1),P.event_key('current',r2))},{'viewer'})
        projected=P.personalize(self.directory,self.b,'OPERATOR',data())
        self.assertTrue(projected['current']['records'][0]['read']);self.assertFalse(projected['current']['records'][0]['acknowledged'])
        self.assertEqual(projected['current']['firing_count'],1)
        # La capacidad del actor se agota antes de escribir; una operación de dos claves no deja media lectura.
        r4=dict(r1,resource='limit-a');r5=dict(r1,resource='limit-b')
        with P.database(self.directory,write=True) as db:
            own=db.execute('SELECT count(*) FROM preferences WHERE owner=?',(self.a,)).fetchone()[0]
            db.executemany('INSERT INTO preferences VALUES (?,?,?,NULL)',[(self.a,format(i,'064x'),int(P.time.time())) for i in range(4999-own)])
            db.commit()
        with self.assertRaises(ValueError):P.mark_many(self.directory,self.a,a,[('current',r4),('current',r5)])
        with P.database(self.directory) as db:
            self.assertEqual(db.execute('SELECT count(*) FROM read_log').fetchone()[0],3)
            self.assertEqual(db.execute('SELECT count(*) FROM preferences WHERE event_key IN (?,?)',(P.event_key('current',r4),P.event_key('current',r5))).fetchone()[0],0)
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0],'ok')

    def test_account_generation(self):
        with storage._connect(self.directory/storage.DB_NAME,readonly=False) as db:
            db.execute("UPDATE users SET created_at_utc='2026-12-13T01:00:00+00:00' WHERE username='viewer'")
        self.assertNotEqual(self.a,P.owner(self.directory,{'username':'viewer'}))

    def test_expiry(self):
        key=P.event_key('current',data()['current']['records'][0])
        with patch.object(P.time,'time',return_value=100):P.mark(self.directory,self.a,key,'read')
        with patch.object(P.time,'time',return_value=100+P.RETENTION+1):
            self.assertEqual(P.personalize(self.directory,self.a,'VIEWER',data())['unread_count'],1)

    def test_symlink_rejected(self):
        (self.directory/P.NAME).symlink_to(self.directory/storage.DB_NAME)
        with self.assertRaises(ValueError):P.personalize(self.directory,self.a,'VIEWER',data())


AVAILABLE=all(importlib.util.find_spec(n) is not None for n in ('fastapi','httpx','pydantic','uvicorn'))

# Contrastamos el permiso de reconocimiento y la protección CSRF con clientes HTTP de lectura y operación.
@unittest.skipUnless(AVAILABLE and os.geteuid()!=0,'API con dependencias y usuario no root')
class HttpTests(unittest.TestCase):
    # Usamos sesiones sintéticas separadas para confirmar que solo un rol autorizado reconoce y que ambos pueden marcar lectura.
    def test_actions(self):
        from fastapi.testclient import TestClient
        from netlab_pref_test import sessions
        from netlab_pref_test.main import create_app
        # Preparamos usuarios de lectura y operación para contrastar
        # reconocimiento, permisos y protección CSRF.
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)/'estado';storage.initialize(directory);storage.migrate(directory)
            for u,r in [('viewer','VIEWER'),('operator','OPERATOR')]:security.create_user(directory,u,'synthetic test phrase only',r)
            key=P.event_key('current',data()['current']['records'][0]);url='/api/v1/notification-center/'+key
            for user in ('viewer','operator'):
                with TestClient(create_app(directory),base_url='http://127.0.0.1:9140') as client:
                    token=sessions.issue(directory,user)
                    client.cookies.set('netlab360_session',token['token'])
                    headers={'Origin':'http://127.0.0.1:9140','X-CSRF-Token':token['csrf_token']}
                    self.assertIn(client.post(url+'/read').status_code,(401,403))
                    with patch.object(C,'collect',side_effect=data):
                        response=client.post(url+'/acknowledge',headers=headers)
                        self.assertEqual(response.status_code,403 if user=='viewer' else 200)
                        if user=='operator':self.assertTrue(response.json()['current']['records'][0]['acknowledged'])
                        else:
                            response=client.post(url+'/read',headers=headers);self.assertEqual(response.status_code,200)
                            self.assertEqual(response.json()['unread_count'],0)

    def test_consecutive_reads_and_bulk_scope(self):
        """Contrastamos GET seguido de POST, repetición, confirmación, cobertura parcial y ausencia de mutación operacional."""
        from fastapi.testclient import TestClient
        from netlab_pref_test import sessions
        from netlab_pref_test.main import create_app
        def catalog():
            """Proyectamos tres alertas sintéticas y un historial parcial."""
            d=data();r=d['current']['records'][0]
            d['current']['records']=[r,dict(r,resource='hq-s1-icmp'),dict(r,resource='hq-s2-icmp')]
            d['current']['firing_count']=3;d['history']['truncated']=True
            return d
        # Aislamos la persistencia para comprobar lecturas consecutivas y
        # masivas sin modificar alertas reales.
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)/'estado';storage.initialize(directory);storage.migrate(directory)
            security.create_user(directory,'viewer','synthetic test phrase only','VIEWER')
            # Vinculamos las escrituras a una sesión de prueba, origen y
            # confirmación explícita del alcance.
            with TestClient(create_app(directory),base_url='http://127.0.0.1:9140') as client:
                base='/api/v1/notification-center';token=sessions.issue(directory,'viewer')
                client.cookies.set('netlab360_session',token['token'])
                headers={'Origin':'http://127.0.0.1:9140','X-CSRF-Token':token['csrf_token']}
                confirmed={**headers,'X-Netlab360-Read-All':'confirmed'}
                # Contrastamos el límite de consultas, las lecturas
                # consecutivas, las denegaciones y la confirmación de lectura
                # masiva.
                with patch.object(C,'collect',side_effect=catalog):
                    first=client.get(base);self.assertEqual(first.status_code,200)
                    keys=[r['key'] for r in first.json()['current']['records']]
                    self.assertEqual(client.get(base).status_code,429)
                    for key in keys[:2]:
                        response=client.post(base+'/'+key+'/read',headers=headers);self.assertEqual(response.status_code,200)
                    self.assertEqual(client.post(base+'/read-all',headers=headers).status_code,400)
                    self.assertIn(client.post(base+'/read-all',headers={'X-Netlab360-Read-All':'confirmed'}).status_code,(401,403))
                    response=client.post(base+'/read-all',headers=confirmed);self.assertEqual(response.status_code,200)
                    result=response.json();self.assertEqual(result['bulk_read'],{'selected_count':1,'marked_count':1,'coverage_complete':False,'scope':'all-authorized'})
                    self.assertIsNone(result['unread_count']);self.assertEqual(result['unread_visible_count'],0)
                    self.assertEqual(result['current']['firing_count'],3);self.assertTrue(all(r['read'] and not r['acknowledged'] for r in result['current']['records']))
                    self.assertFalse(result['network_mutations_authorized'])
                    self.assertEqual(client.post(base+'/read-all',headers=confirmed).json()['bulk_read']['marked_count'],0)
                    self.assertEqual(client.post('/api/v1/notification-security/read-all',headers=confirmed).status_code,403)


# Contrastamos el panel de alertas activas independiente de las lecturas, el contrato de cabecera y la limpieza de datos al cambiar sesión.
class VisualContractTests(unittest.TestCase):
    def test_active_management_independent_of_read(self):
        ui=ROOT/'servicios/consola-s08/ui';html=(ui/'index.html').read_text();js=(ui/'static/app.js').read_text()
        self.assertIn('id="active-notification-panel"',html)
        active=js.split('function drawActiveNotifications(){',1)[1].split('function drawNotifications(){',1)[0]
        self.assertIn('const rows=section.records;',active)
        self.assertNotIn('row.read===false',active)
        self.assertIn('row.can_claim_attention===true',active)
        self.assertIn('notificationData=data;drawNotifications();drawActiveNotifications();',js)

    def test_header_and_session_cleanup(self):
        ui=ROOT/'servicios/consola-s08/ui';html=(ui/'index.html').read_text();js=(ui/'static/app.js').read_text()
        self.assertEqual(html.count('id="notification-menu"'),1)
        self.assertIn('id="notification-list" role="region"',html)
        self.assertIn('session = null;\n    resetNotifications();',js)
        self.assertIn('epoch===notificationEpoch&&notificationAllowed()',js)
        self.assertIn('notificationList.replaceChildren()',js)
