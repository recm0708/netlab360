"""Validamos conservación de fechas, evidencia independiente y bloqueo de operaciones durante recuperación."""
from pathlib import Path
import os
import importlib.util
import sys
import runpy
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
T=runpy.run_path(str(ROOT/'scripts/s08/inventario_tecnologico.py'))
G=runpy.run_path(str(ROOT/'servicios/consola-s08/api/recovery_gate.py'))


class TechnologyTests(unittest.TestCase):
    """La fecha local pertenece a la versión instalada, no al instante de detección."""
    def test_opentofu_package_alias(self):
        """Preferimos tofu sin perder el identificador lógico histórico."""
        actual = {'name': 'tofu', 'architecture': 'amd64',
                  'version': '1.13.11'}
        legacy = {'name': 'opentofu', 'architecture': 'amd64',
                  'version': '1.13.9'}
        resolve = T['apt_record']
        self.assertEqual(resolve({'a': actual}, 'opentofu'), actual)
        self.assertEqual(resolve({'b': legacy}, 'opentofu'), legacy)
        self.assertEqual(resolve({'a': actual, 'b': legacy},
                                 'opentofu'), actual)
        self.assertIsNone(resolve({}, 'opentofu'))
        self.assertEqual(T['GITHUB']['opentofu'],
                         'opentofu/opentofu')

    def test_apt_alias_rejects_ambiguity(self):
        """No atribuimos una versión a registros ambiguos o de otra arquitectura."""
        resolve = T['apt_record']
        row = {'name': 'tofu', 'architecture': 'amd64',
               'version': '1.13.11'}
        self.assertIsNone(resolve({'a': row, 'b': dict(row)},
                                         'opentofu'))
        other = dict(row, architecture='arm64')
        self.assertIsNone(resolve({'a': other}, 'opentofu'))
        git = dict(row, name='git')
        self.assertEqual(resolve({'a': git}, 'git'), git)

    def test_retains_previous_date(self):
        old={'version':'1.0','installed_at_utc':'2026-01-01T12:00:00+00:00','date_source':'dpkg'}
        self.assertEqual(T['retain_date'](old,'1.0',('2026-12-15T12:00:00+00:00','detection')),(old['installed_at_utc'],'dpkg'))

    def test_new_version_requires_evidence(self):
        old={'version':'1.0','installed_at_utc':'2026-01-01T12:00:00+00:00'}
        self.assertEqual(T['retain_date'](old,'2.0',None),(None,None))
        evidence=('2026-12-15T12:00:00+00:00','transaction')
        self.assertEqual(T['retain_date'](old,'2.0',evidence),evidence)

    def test_naive_date_not_guessed(self):
        self.assertIsNone(T['timestamp']('2026-12-15T10:00:00'))
        self.assertEqual(T['timestamp']('2026-12-15T10:00:00-05:00'),'2026-12-15T15:00:00+00:00')
        self.assertEqual(T['retain_date']({},'2.0',('unknown','file mtime')),(None,None))

    def test_versions_from_executables(self):
        self.assertEqual(T['parse_version']('prometheus, version 3.17.0 (revision abc)'),'3.17.0')
        self.assertEqual(T['parse_version']('FRRouting 10.7.1'),'10.7.1')
        self.assertIsNone(T['parse_version']('Not available'))


    def test_binary_receipt_requires_confirmed_hash(self):
        """Comparamos bytes acreditados con el catálogo administrativo, no nombres de versión."""
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        scope=T['binary_receipt'].__globals__
        with TemporaryDirectory() as tmp:
            root=Path(tmp); receipt=root/'maintenance-backups'/'test'/'transaction.json'
            receipt.parent.mkdir(parents=True); receipt.touch()
            binary=Path('/opt/tool'); digest='a'*64
            tx={'status':'COMMITTED','installed_at_utc':'2026-12-15T12:00:00+00:00',
                'installed_versions':{'prometheus':'3.17.0'},'binaries':{str(binary):{'candidate_sha256':digest}}}
            real_lstat=Path.lstat
            def metadata(p):
                return SimpleNamespace(st_uid=0,st_mode=0o40700) if p==receipt.parent else real_lstat(p)
            with patch.dict(scope,{'ADMIN':root}), patch.object(Path,'lstat',metadata), patch.dict(scope,{'private_json':lambda _:tx}):
                self.assertEqual(T['binary_receipt']('prometheus',binary,digest),('3.17.0',('2026-12-15T12:00:00+00:00','Transacción local confirmada')))
                self.assertEqual(T['binary_receipt']('prometheus',binary,'b'*64),(None,None))
                tx['status']='ROLLED_BACK'
                self.assertEqual(T['binary_receipt']('prometheus',binary,digest),(None,None))

    def test_prometheus_private_group_exception(self):
        """Acotamos la excepción al binario y los tres directorios acreditados."""
        from types import SimpleNamespace
        base=Path('/home/rc-aa-ec/netlab360-bootstrap')
        binary=base/'prometheus/bin/prometheus'
        account=SimpleNamespace(pw_uid=1000,pw_gid=1000)
        info=SimpleNamespace(st_mode=0o40775,st_uid=1000,st_gid=1000)
        allow=T['directory_attested']
        with patch.object(T['pwd'],'getpwnam',return_value=account):
            for parent in (base,base/'prometheus',base/'prometheus/bin'):
                self.assertTrue(allow(binary,parent,info,(0,1000)))
            self.assertFalse(allow(binary,base.parent,info,(0,1000)))
            self.assertFalse(allow(binary.with_name('promtool'),base,info,(0,1000)))
            self.assertFalse(allow(binary,base,info,(0,)))
            info.st_gid=999
            self.assertFalse(allow(binary,base,info,(0,1000)))
            info.st_gid=1000;info.st_mode=0o40777
            self.assertFalse(allow(binary,base,info,(0,1000)))
            info.st_mode=0o40755
            self.assertTrue(allow(binary,base,info,(0,1000)))

    def test_binary_digest_rejects_unsafe_paths(self):
        """Rechazamos enlaces y directorios de escritura ajena."""
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            root=Path(tmp); binary=root/'tool'; binary.write_bytes(b'local')
            # /tmp es deliberadamente escribible; solo verificamos rechazos aquí.
            self.assertIsNone(T['binary_sha256'](binary,(0,os.getuid())))
            link=root/'link';link.symlink_to(binary)
            self.assertIsNone(T['binary_sha256'](link,(0,os.getuid())))
            self.assertEqual(T['binary_receipt']('prometheus',binary,None),(None,None))


class RecoveryGateTests(unittest.TestCase):
    """Durante la recuperación solo habilitamos navegación delimitada y autenticación real."""
    def test_session_and_health(self):
        for state in ('RECOVERY','MAINTENANCE','FAILED','UNKNOWN'):
            for method,path in (('GET','/login'),('GET','/home'),('GET','/api/v1/network-status'),
                                ('GET','/api/v1/technology'),('POST','/api/v1/identity/login/verify'),
                                ('POST','/api/v1/identity/resume'),('POST','/api/v1/identity/logout')):
                self.assertTrue(G['allowed'](method,path,state),(state,path))

    def test_operations_fail_closed(self):
        for state in ('RECOVERY','MAINTENANCE','FAILED','UNKNOWN'):
            for method,path in (('POST','/api/v1/jobs'),('POST','/api/v1/rag'),('GET','/api/v1/rfcs'),
                                ('POST','/api/v1/identity/accounts'),('PUT','/api/v1/identity/profile'),
                                ('DELETE','/api/v1/identity/photo'),('GET','/api/v1/diagnostics'),
                                ('GET','/ui/static/../private')):
                self.assertFalse(G['allowed'](method,path,state),(state,path))

    def test_ready_preserves_normal_rbac(self):
        self.assertTrue(G['allowed']('POST','/api/v1/jobs','READY'))
        # La guarda no sustituye la autorización de cada ruta; solo deja pasar a su validador habitual.
        with patch.dict(os.environ,{'NETLAB360_S08_RECOVERY_GATE':'0'}):
            self.assertEqual(G['state'](),'READY')

    def test_marker_absent_fails_closed(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp, patch.dict(os.environ,{'NETLAB360_S08_RECOVERY_GATE':'1'}):
            with patch.dict(G['state'].__globals__,{'DIRECTORY':Path(tmp)}):
                self.assertEqual(G['state'](),'UNKNOWN')

# La validación HTTP completa requiere las dependencias API del ejecutor no privilegiado.
AVAILABLE=all(importlib.util.find_spec(n) is not None for n in ('fastapi','httpx','pydantic','uvicorn'))


@unittest.skipUnless(AVAILABLE and os.geteuid()!=0,'API de prueba no privilegiada')
class TechnologyHttpTests(unittest.TestCase):
    """Comprobamos el bloqueo HTTP y la autorización del inventario, sin credenciales reales."""
    def test_gate_middleware(self):
        sys.path.insert(0,str(ROOT/'servicios/consola-s08'))
        from fastapi.testclient import TestClient
        from api import main, recovery_gate
        with patch.dict(os.environ,{'NETLAB360_S08_RECOVERY_GATE':'1'}), patch.object(recovery_gate,'state',return_value='RECOVERY'):
            with TestClient(main.create_app(), base_url="http://127.0.0.1:9140") as client:
                self.assertEqual(client.get('/healthz').status_code,200)
                # Conservamos el rechazo de hosts ajenos al loopback.
                self.assertEqual(client.get('/healthz', headers={'Host':'testserver'}).status_code,400)
                self.assertEqual(client.post('/api/v1/jobs').status_code,503)
                self.assertEqual(client.get('/api/v1/rfcs').status_code,503)
                self.assertEqual(client.post('/api/v1/identity/accounts').status_code,503)

    # Contrastamos acceso autorizado, denegacion y revocacion durante la consulta.
    def test_inventory_rbac(self):
        sys.path.insert(0,str(ROOT/'servicios/consola-s08'))
        from fastapi import FastAPI,HTTPException
        from fastapi.testclient import TestClient
        from api import technology_http as T
        app=FastAPI();T.register_technology(app,ROOT)
        synthetic={'records':[]}
        with TestClient(app) as client, patch.object(T,'snapshot',return_value=synthetic):
            with patch.object(T.identity_access,'authorize',side_effect=HTTPException(401)):
                self.assertEqual(client.get('/api/v1/technology').status_code,401)
            with patch.object(T.identity_access,'authorize',return_value={'role':'VIEWER'}):
                self.assertEqual(client.get('/api/v1/technology').json()['snapshot'],synthetic)
                self.assertEqual(client.get('/api/v1/technology?dest=other').status_code,400)
            with patch.object(T.identity_access,'authorize',side_effect=[{'role':'VIEWER'},{'role':'MASTER'}]):
                self.assertEqual(client.get('/api/v1/technology').status_code,403)

if __name__=='__main__':unittest.main()
