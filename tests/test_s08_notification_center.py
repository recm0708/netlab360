"""Contrastar datos actuales, webhooks, permisos y ausencia de autoridad mutadora."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'servicios/consola-s08/api'
spec = importlib.util.spec_from_file_location('netlab_center_test', PACKAGE / '__init__.py', submodule_search_locations=[str(PACKAGE)])
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)
from netlab_center_test import notification_center as C, identity_policy as P

NOW = '2026-12-13T17:00:00+00:00'
START = '2026-12-13T16:59:00+00:00'
LABELS = {'alertname': 'NETLAB360S08ProbeFailed', 'phase': 's08', 'laboratory': 'netlab360-lab', 'probe_id': 's2-hq-tcp'}


def active(*items):
    return {'status': 'success', 'data': {'alerts': list(items)}}


def item(state='firing', **labels):
    return {'labels': {**LABELS, **labels}, 'state': state, 'activeAt': START}


def historical():
    row = {'id': 1, 'scope': 'operational', 'fingerprint': 'a'*64, 'alertname': LABELS['alertname'],
           'labels': dict(LABELS), 'status': 'firing', 'starts_at_utc': START, 'ends_at_utc': None,
           'received_at_utc': NOW}
    return {'transport': 'OK', 'scope': 'operational', 'total': 1, 'records': [row]}


# Contrastamos la proyección independiente de alertas actuales y recepciones históricas, incluidas fuentes inválidas y duplicadas.
class ProjectionTests(unittest.TestCase):
    def test_current_and_history_independent(self):
        with patch.object(C.readers, '_fetch_fixed', return_value=(active(), NOW, 'OK')), patch.object(C.N, 'collect', return_value=historical()):
            result = C.collect()
        self.assertEqual(result['current']['firing_count'], 0)
        self.assertEqual(len(result['history']['records']), 1)
        self.assertIsNone(result['unread_count'])
        self.assertFalse(result['network_mutations_authorized'])

    def test_firing_and_pending(self):
        result = C.project_current(active(item(), item('pending', probe_id='hq-s1-icmp')), NOW, 'OK')
        self.assertEqual((result['firing_count'], result['pending_count']), (1,1))
        self.assertEqual(result['records'][0]['route'], '/observability')
        self.assertNotIn('labels', result['records'][0])

    def test_severity_comes_from_source(self):
        for severity in ('critical', 'warning', 'info', 'unexpected'):
            expected=severity if severity!='unexpected' else 'unknown'
            result=C.project_current(active(item(severity=severity)),NOW,'OK')
            self.assertEqual(result['records'][0]['severity'],expected)
            h=historical();h['records'][0]['labels']['severity']=severity
            self.assertEqual(C.project_history(h)['records'][0]['severity'],expected)
        self.assertEqual(C.project_current(active(item()),NOW,'OK')['records'][0]['severity'],'unknown')

    def test_router_detection_and_scope(self):
        """Aceptamos detención de router de sede conocida y rechazamos etiquetas inconsistentes."""
        labels={'alertname':'NETLAB360S04RouterStopped','phase':'s04','laboratory':'netlab360-lab','router':'R-S1','site':'S1','severity':'critical'}
        row={'labels':labels,'state':'firing','activeAt':START}
        result=C.project_current(active(row),NOW,'OK')
        self.assertEqual(result['firing_count'],1)
        self.assertEqual(result['records'][0]['resource'],'R-S1')
        self.assertEqual(result['records'][0]['severity'],'critical')
        for bad in ({'site':'HQ'},{'router':'R-OTHER'},{'laboratory':'foreign'},{'synthetic':'true'}):
            self.assertEqual(C.project_current(active(dict(row,labels={**labels,**bad})),NOW,'OK')['transport'],'INVALID')

    def test_backend_direct_detection(self):
        """Acreditamos la sede y el recurso fijo de cada sonda y denegamos etiquetas cruzadas."""
        labels={'alertname':'NETLAB360S08BackendUnreachable','phase':'s08','laboratory':'netlab360-lab','job':'netlab360-s08-backends','origin':'S2','module':'backend_s1','probe_id':'s2-backend-s1','backend':'BACKEND_S1','site':'S1','severity':'warning'}
        row={'labels':labels,'state':'firing','activeAt':START}
        result=C.project_current(active(row),NOW,'OK')
        self.assertEqual(result['records'][0]['resource'],'BACKEND_S1')
        self.assertEqual(result['records'][0]['route'],'/services')
        for bad in ({'site':'HQ'},{'backend':'BACKEND_HQ'},{'job':'foreign'},{'synthetic':'true'}):
            self.assertEqual(C.project_current(active(dict(row,labels={**labels,**bad})),NOW,'OK')['transport'],'INVALID')

    def test_source_unavailable(self):
        self.assertIsNone(C.project_current(None, NOW, 'UNAVAILABLE')['firing_count'])
        self.assertIsNone(C.project_history({'transport':'UNAVAILABLE'})['total'])

    def test_invalid_and_synthetic(self):
        for row in (item(probe_id='foreign'), item(synthetic='true'), item(laboratory='foreign'), item('resolved')):
            self.assertEqual(C.project_current(active(row), NOW, 'OK')['transport'], 'INVALID')
        self.assertEqual(C.project_current(active(item(),item()), NOW, 'OK')['transport'], 'INVALID')

    def test_history_deduplication_and_scope(self):
        h=historical(); row=dict(h['records'][0], id=2); h.update(total=2,records=[row,h['records'][0]])
        self.assertEqual(len(C.project_history(h)['records']),1)
        h['scope']='validation'
        self.assertEqual(C.project_history(h)['transport'],'INVALID')

    def test_permissions(self):
        for role in P.ROLES:
            self.assertEqual(P.allows(role,'alerts:read',mfa_verified=True),role!='ADMIN')
        self.assertFalse(P.allows('MASTER','alerts:read',mfa_verified=False))


AVAILABLE = all(importlib.util.find_spec(n) is not None for n in ('fastapi','httpx','pydantic','uvicorn'))


# Comprobamos el perímetro HTTP del centro mediante una cuenta sintética y una fuente de adquisición sustituida.
@unittest.skipUnless(AVAILABLE and os.geteuid()!=0,'API con dependencias y usuario no root')
class HttpTests(unittest.TestCase):
    # Verificamos sesión obligatoria, rechazo de parámetros de alcance, limitación de frecuencia y ausencia de escritura en la ruta GET.
    def test_authorization_and_fixed_scope(self):
        from fastapi.testclient import TestClient
        from netlab_center_test import storage, security, sessions
        from netlab_center_test.main import create_app
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)/'estado'; storage.initialize(directory); storage.migrate(directory)
            security.create_user(directory,'viewer','synthetic test phrase only','VIEWER')
            with TestClient(create_app(directory),base_url='http://127.0.0.1:9140') as client:
                url='/api/v1/notification-center'
                self.assertEqual(client.get(url).status_code,401)
                client.cookies.set('netlab360_session',sessions.issue(directory,'viewer')['token'])
                with patch.object(C,'collect',return_value={'schema':C.SCHEMA,'current':C.project_current(active(),NOW,'OK'),'history':C.project_history(historical())}) as collect:
                    self.assertEqual(client.get(url+'?scope=validation').status_code,400)
                    self.assertEqual(client.get(url).status_code,200)
                    self.assertEqual(client.get(url).status_code,429)
                    self.assertEqual(client.post(url).status_code,405)
                    collect.assert_called_once()
