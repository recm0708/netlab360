"""Contrastar catálogo informativo, guardas históricas y ausencia de acciones nuevas."""
import importlib.util
from pathlib import Path
import os
import runpy
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
PACKAGE=ROOT/'servicios/consola-s08/api'
spec=importlib.util.spec_from_file_location('netlab_resilience_test',PACKAGE/'__init__.py',submodule_search_locations=[str(PACKAGE)])
module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
from netlab_resilience_test import resilience_catalog as C,rfc_contract as R


# Verificamos que el contexto informativo conserva el catálogo ejecutable histórico y distingue extensiones no autorizadas.
class ContextTests(unittest.TestCase):
    def test_fixed_catalog(self):
        before=R.catalog();result=C.project()
        self.assertEqual(set(result['scenarios']),{x['action'] for x in before})
        self.assertEqual(R.catalog(),before)
        self.assertFalse(result['network_mutations_authorized'])
        for row in before:
            detail=result['scenarios'][row['action']]
            self.assertEqual(detail['restoration'],row['restoration'])
            self.assertFalse(detail['execution_enabled'])
            self.assertEqual(R.preview({'action':row['action']})['selection'],row)

    def test_watchdog_matches_existing_adapters(self):
        adapters=runpy.run_path(str(ROOT/'scripts/s08/rfc_adaptadores.py'))['ADAPTERS']
        self.assertEqual({a.action:a.watchdog_seconds for a in adapters},{k:v['watchdog_seconds_reference'] for k,v in C.project()['scenarios'].items()})

    def test_extensions_never_selectable(self):
        for row in C.project()['extensions']:
            self.assertEqual(row['status'],'DESIGN_ONLY');self.assertFalse(row['execution_enabled'])
            with self.assertRaises(ValueError): R.preview({'action':row['title']})
        self.assertTrue(C.project()['ordinary_tests'])

    def test_expanded_matrix_remains_non_executable(self):
        result=C.project()
        self.assertEqual(len(result['extensions']),12)
        self.assertEqual(len({r['title'] for r in result['extensions']}),12)
        for name in ('Router virtual','Switch virtual','Servidor o contenedor','Segmento/VLAN','Sede HQ','Sede S1','Sede S2','Topología lógica completa','Nodo VM completo'):
            self.assertIn(name,{r['title'] for r in result['extensions']})
        self.assertEqual(len(R.catalog()),6)

    def test_ui_context_is_separate(self):
        html=(ROOT/'servicios/consola-s08/ui/index.html').read_text()
        js=(ROOT/'servicios/consola-s08/ui/static/rfcs.js').read_text()
        for name in ('rfc-context','rfc-ordinary-tests','rfc-extension-list'):
            self.assertEqual(html.count('id="'+name+'"'),1)
        self.assertIn('catalog=data.scenarios',js)
        self.assertIn('row.status!=="DESIGN_ONLY"',js)
        self.assertNotIn('innerHTML',js)


AVAILABLE=all(importlib.util.find_spec(n) is not None for n in ('fastapi','httpx','pydantic','uvicorn'))
# Contrastamos la entrega autenticada del contexto mediante una aplicación y persistencia sintéticas.
@unittest.skipUnless(AVAILABLE and os.geteuid()!=0,'API con dependencias y usuario no root')
class HttpTests(unittest.TestCase):
    # Exigimos sesión de lectura y comprobamos que el catálogo contextual no altere escenarios ni conceda autoridad de intervención.
    def test_catalog_context_and_anonymous(self):
        import tempfile
        from fastapi.testclient import TestClient
        from netlab_resilience_test import storage,security,sessions
        from netlab_resilience_test.main import create_app
        with tempfile.TemporaryDirectory() as tmp:
            directory=Path(tmp)/'estado';storage.initialize(directory);storage.migrate(directory)
            security.create_user(directory,'viewer','synthetic test phrase only','VIEWER')
            with TestClient(create_app(directory),base_url='http://127.0.0.1:9140') as client:
                url='/api/v1/rfcs/catalog'
                self.assertEqual(client.get(url).status_code,401)
                client.cookies.set('netlab360_session',sessions.issue(directory,'viewer')['token'])
                result=client.get(url);self.assertEqual(result.status_code,200)
                self.assertEqual(result.json()['resilience'],C.project())
                self.assertEqual(result.json()['scenarios'],R.catalog())
                self.assertFalse(result.json()['network_mutations_authorized'])
