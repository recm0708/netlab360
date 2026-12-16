"""Probamos consumidores v7 y exclusión RFC con cuentas y archivos temporales, sin operaciones de red."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import test_s08_identity_names as fixture
from netlab360_accounts_candidate import identity_names as names, identity_sessions as sessions
from netlab360_accounts_candidate import identity_coordination as coord, jobs, rfc_supervised_admin as rfc
from netlab360_accounts_candidate import rfc_supervised_store as store

ROOT=Path(__file__).resolve().parents[1]
SHORT={'action':'test.ping.short','route':'HQ_A_S1','profile':'default'}
LONG={'action':'test.ping.long','route':'HQ_A_S1','profile':'default'}


class ConsumerTests(unittest.TestCase):
    """Reutilizamos preparación de identidades, no los casos de prueba por herencia."""
    P,Q,M=fixture.NameTests.P,fixture.NameTests.Q,fixture.NameTests.M
    setUp=fixture.NameTests.setUp
    rows=fixture.NameTests.rows
    fresh=fixture.NameTests.fresh
    ordinary=fixture.NameTests.ordinary
    migrate=fixture.NameTests.migrate
    master=fixture.NameTests.master
    rename=fixture.NameTests.rename

    def auth(self,grant):
        return grant['token'],grant['csrf_token']

    def job(self,grant,selection=SHORT):
        return jobs.enqueue(self.directory,grant['username'],selection,auth=self.auth(grant))

    def verify(self, script, grant, scope=None, actor=None):
        """Ejecutamos el verificador SQL real, sustituyendo solo ruta y reloj por los del fixture."""
        path='/var/lib/netlab360-s08-console/estado/consola.sqlite3'
        self.assertEqual(script.count(path),1)
        self.assertEqual(script.count('now=int(time.time())'),1)
        self.assertNotIn("'",str(self.path))
        program=script.replace(path,str(self.path)).replace('now=int(time.time())','now='+str(self.clock.return_value))
        payload=[actor or grant['username'],sessions.digest(grant['token']).hex()]
        if scope is not None: payload.append(scope)
        p=subprocess.run([sys.executable,'-I','-B','-c',program],input=json.dumps(payload),text=True,capture_output=True,timeout=10)
        self.assertEqual(p.returncode,0,p.stderr)
        return p.stdout.strip()=='VALID'

    def test_production_factory_explicit_gate(self):
        """La factoría real requiere autorización explícita y un bloqueo disponible; no migra el fixture por sí sola."""
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from netlab360_accounts_candidate.main import create_app
        from netlab360_accounts_candidate import identity_http as http
        self.migrate(); grant=self.master()
        # Comprobamos la aplicación completa, no la factoría aislada que inyecta el núcleo de pruebas.
        with patch.object(coord,'ready',return_value=True):
            for flag in (False,True):
                app=create_app(self.directory,identity_key=self.key,identity_rename_enabled=flag)
                with TestClient(app,base_url='http://127.0.0.1:9140') as client:
                    client.cookies.set(http.COOKIE,grant['token'])
                    response=client.get('/api/v1/identity/username-change')
                    self.assertEqual(response.status_code,200)
                    self.assertEqual(response.json(),{'available':flag})
                    if not flag:
                        self.assertEqual(client.post('/api/v1/identity/username-change',json={'new_username':'new-master','password':self.P,'code':self.fresh()},headers={'Origin':'http://127.0.0.1:9140','X-CSRF-Token':grant['csrf_token']}).status_code,403)
        with patch.object(coord,'ready',return_value=False):
            app=create_app(self.directory,identity_key=self.key,identity_rename_enabled=True)
            with TestClient(app,base_url='http://127.0.0.1:9140') as client:
                client.cookies.set(http.COOKIE,grant['token'])
                self.assertEqual(client.get('/api/v1/identity/username-change').json(),{'available':False})
        self.assertEqual(self.rows('SELECT username FROM users'),[(self.M,)])
        with self.assertRaises(ValueError):
            create_app(self.directory,identity_key=self.key,identity_rename_enabled=True,console_port=9145)

    def test_jobs_history_and_attribution(self):
        """La cuenta actual consulta sus trabajos anteriores; no cambiamos el actor de auditoría."""
        self.migrate(); grant=self.ordinary('old-operator','OPERATOR')
        job=self.job(grant); jid=job['job_id']
        jobs.cancel_queued(self.directory,grant['username'],jid,auth=self.auth(grant))
        self.assertTrue(self.rename(grant,'new-operator'))
        renewed=sessions.login(self.directory,'new-operator',self.P,None,self.key)
        item=jobs.get(self.directory,'new-operator',jid,auth=self.auth(renewed))
        self.assertEqual(item['actor_id'],'old-operator')
        self.assertEqual([x['job_id'] for x in jobs.history(self.directory,'new-operator',auth=self.auth(renewed))],[jid])
        self.assertEqual(self.rows('SELECT actor_id FROM jobs'),[('old-operator',)])
        with self.assertRaises(ValueError): jobs.get(self.directory,'old-operator',jid,auth=self.auth(grant))
        other=self.ordinary('other-operator','OPERATOR')
        self.assertEqual(jobs.history(self.directory,'other-operator',auth=self.auth(other)),[])
        with self.assertRaises(ValueError): jobs.get(self.directory,'other-operator',jid,auth=self.auth(other))

    def test_active_job_blocks_rename(self):
        """Una reserva o ejecución vigente impide modificar su identidad asociada."""
        self.migrate(); grant=self.ordinary('old-active','OPERATOR')
        job=self.job(grant)
        self.assertFalse(self.rename(grant,'new-active'))
        self.assertEqual(jobs.claim(self.directory,job['job_id'],auth=self.auth(grant))['status'],'RUNNING')
        self.assertFalse(self.rename(grant,'new-active'))
        self.assertEqual(self.rows('SELECT status FROM jobs'),[('RUNNING',)])

    def test_support_restriction_survives_rename(self):
        """Los alias no convierten el permiso de sondas limitadas en ejecución general."""
        self.migrate(); grant=self.ordinary('old-support','SUPPORT')
        self.assertTrue(self.rename(grant,'new-support'))
        renewed=sessions.login(self.directory,'new-support',self.P,None,self.key)
        with self.assertRaises(ValueError): self.job(renewed,LONG)
        self.assertEqual(self.job(renewed)['actor_id'],'new-support')

    def test_rfc_execution_verifier_v7(self):
        """El verificador separado exige actor actual y sesión vigente, no acepta el alias como autorización."""
        self.migrate(); viewer=self.ordinary('test-view','VIEWER')
        self.assertFalse(self.verify(rfc.CHECK,viewer))
        grant=self.master()
        self.assertTrue(self.verify(rfc.CHECK,grant))
        self.assertTrue(self.rename(grant,'renamed-master',code=self.fresh()))
        new=self.master('renamed-master')
        self.assertFalse(self.verify(rfc.CHECK,grant))
        self.assertFalse(self.verify(rfc.CHECK,new,actor=self.M))
        self.assertTrue(self.verify(rfc.CHECK,new))

    def test_rfc_trace_verifier_v7(self):
        """Conservamos los ámbitos separados de auditoría y soporte y rechazamos sesiones revocadas."""
        self.migrate(); audit=self.ordinary('old-audit','AUDITOR')
        self.assertTrue(self.verify(rfc.CHECK_TRACE,audit,'full'))
        self.assertFalse(self.verify(rfc.CHECK,audit))
        self.assertFalse(self.verify(rfc.CHECK_TRACE,audit,'summary'))
        self.assertTrue(self.rename(audit,'new-audit'))
        new=sessions.login(self.directory,'new-audit',self.P,None,self.key)
        self.assertTrue(self.verify(rfc.CHECK_TRACE,new,'full'))
        self.assertFalse(self.verify(rfc.CHECK_TRACE,audit,'full'))
        self.assertFalse(self.verify(rfc.CHECK_TRACE,new,'full',actor='old-audit'))
        support=self.ordinary('test-support','SUPPORT')
        self.assertTrue(self.verify(rfc.CHECK_TRACE,support,'summary'))
        self.assertFalse(self.verify(rfc.CHECK_TRACE,support,'full'))

    def test_rfc_session_binding_stays_immutable(self):
        """El cambio propio no transfiere una propuesta, su digest ni su autorización a otra sesión."""
        self.migrate(); grant=self.ordinary('old-rfc','OPERATOR')
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        uid=os.geteuid(); s=store.SupervisedStore(Path(tmp.name),uid)
        owner={'actor':'old-rfc','session':sessions.digest(grant['token']).hex()}
        rid='a'*32
        a=s.dispatch(uid,dict(owner,op='supervised_request',id=rid,action='WAN_PRIMARY'))
        self.assertTrue(a['ok']); old=a['request']
        self.assertTrue(self.rename(grant,'new-rfc'))
        new=sessions.login(self.directory,'new-rfc',self.P,None,self.key)
        b=s.dispatch(uid,{'op':'supervised_get','actor':'new-rfc','session':sessions.digest(new['token']).hex(),'id':rid})
        self.assertFalse(b['ok'])
        self.assertFalse(self.verify(rfc.CHECK,grant))
        self.assertEqual(s.local_list()[0]['digest'],old['digest'])
        self.assertFalse(a['network_mutations_authorized'])


class CoordinationTests(unittest.TestCase):
    """Usamos un inode temporal propiedad del proceso para probar el contrato de exclusión."""
    def test_contention_and_release(self):
        """Impedimos dos operaciones concurrentes y liberamos la exclusión tras una excepción."""
        # Contrastamos la exclusión mutua y liberación del bloqueo ante
        # concurrencia y excepciones mediante un archivo temporal.
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'lock'; p.touch(mode=0o640);p.chmod(0o640)
            uid,gid=os.geteuid(),p.stat().st_gid
            with coord._exclusive(p,uid,gid):
                with self.assertRaises(coord.CoordinationDenied):
                    with coord._exclusive(p,uid,gid): self.fail('Exclusión simultánea')
            with coord._exclusive(p,uid,gid): pass
            with self.assertRaisesRegex(RuntimeError,'synthetic'):
                with coord._exclusive(p,uid,gid): raise RuntimeError('synthetic')
            with coord._exclusive(p,uid,gid): pass
            # El proceso hijo hereda el mismo bloqueo; cerrar el descriptor del padre no lo libera prematuramente.
            child=None
            try:
                with coord._exclusive(p,uid,gid) as fd:
                    child=subprocess.Popen([sys.executable,'-I','-B','-c','import sys; sys.stdin.read()'],stdin=subprocess.PIPE,pass_fds=(fd,))
                with self.assertRaises(coord.CoordinationDenied):
                    with coord._exclusive(p,uid,gid): self.fail('El hijo conserva la exclusión')
            finally:
                if child is not None:
                    try: child.communicate(timeout=5)
                    except subprocess.TimeoutExpired: child.kill();child.communicate()
            with coord._exclusive(p,uid,gid): pass

    def test_invalid_lock_and_contract(self):
        """Denegamos inodes inexistentes o inseguros y conservamos cerrada la activación real."""
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'lock'; uid=os.geteuid(); gid=os.getegid()
            with self.assertRaises(coord.CoordinationDenied): coord._open(p,uid,gid)
            p.touch(mode=0o600);p.chmod(0o600)
            with self.assertRaises(coord.CoordinationDenied): coord._open(p,uid,p.stat().st_gid)
            p.chmod(0o640);other=Path(tmp)/'link';other.symlink_to(p)
            with self.assertRaises(coord.CoordinationDenied): coord._open(other,uid,p.stat().st_gid)
        conf=(ROOT/'servicios/consola-s08/systemd/netlab360-s08-identity.conf').read_text()
        self.assertIn('f /run/netlab360-s08-identity.lock 0640 root netlab360-s08-api - -',conf)
        api=ROOT/'servicios/consola-s08/api'
        self.assertIn('with identity_coordination.exclusive() as coordination_fd:',(api/'rfc_supervised_admin.py').read_text())
        self.assertIn('register_identity(app, directory, identity_key, rename_enabled=identity_rename_enabled)',(api/'main.py').read_text())
        self.assertIn('identity_rename_enabled=False',(api/'main.py').read_text())
        self.assertIn("os.environ.get('NETLAB360_S08_IDENTITY_RENAME','0')",(api/'service_runtime.py').read_text())
        self.assertIn('rename_enabled=False',(api/'identity_http.py').read_text())
