"""Verificamos selección fija, separación de roles y ausencia de ejecución."""
import importlib.util
from pathlib import Path
import os
import sys
import unittest
import test_s08_ui as ui

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("rfc_catalogo_test", ROOT / "servicios/consola-s08/api/rfc_contract.py")
contract = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = contract
spec.loader.exec_module(contract)


# Validamos el catálogo inmutable y vistas previas inertes ante selecciones arbitrarias.
class ContractTests(unittest.TestCase):
    def test_inventory(self):
        rows = contract.catalog()
        self.assertEqual(len(rows), 6)
        self.assertEqual(len({row['action'] for row in rows}), 6)
        self.assertEqual({row['family'] for row in rows}, {'WAN', 'HTTP', 'LACP', 'SDN', 'NETEM'})
        self.assertTrue(all(row['execution_enabled'] is False for row in rows))

    def test_all_previews_are_inert(self):
        for row in contract.catalog():
            result = contract.preview({'action': row['action']})
            self.assertEqual(result['selection'], row)
            for field in ('approval_granted', 'network_mutations_authorized', 'persisted'):
                self.assertIs(result[field], False)
            self.assertIn('WATCHDOG_BEFORE_CHANGE', result['requirements'])

    def test_invalid_selection(self):
        for payload in (None, [], {}, {'action': 1}, {'action': True}, {'action': 'ens33'},
                        {'action': 'WAN_PRIMARY', 'target': 'ens33'}, {'action': 'WAN_PRIMARY', 'command': 'ip link'},
                        {'action': 'WAN_PRIMARY', 'approved': True}, {'action': 'WAN_PRIMARY '}, {'action': 'wan_primary'}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                contract.preview(payload)

    def test_catalog_cannot_be_modified_by_caller(self):
        row = contract.catalog()[0]
        row['resource'] = 'ens33'
        row['execution_enabled'] = True
        self.assertEqual(contract.catalog()[0]['resource'], 'R-HQ/s1p')
        self.assertFalse(contract.catalog()[0]['execution_enabled'])


# Exigimos sesión, rol, origen y CSRF; comprobamos que no existan rutas de ejecución web.
@unittest.skipUnless(ui.AVAILABLE and os.geteuid()!=0, 'API S08 con dependencias y sin root')
class HttpTests(unittest.TestCase):
    def setUp(self):
        ui.UIHttpTests.setUp(self)

    def login(self, role):
        name = role.lower()
        ui.security.create_user(self.directory, name, 'synthetic test phrase only', role)
        issued = ui.sessions.issue(self.directory, name)
        self.client.cookies.set('netlab360_session', issued['token'])
        return {'Origin': 'http://127.0.0.1:9140', 'X-CSRF-Token': issued['csrf_token']}

    def test_anonymous(self):
        self.assertEqual(self.client.get('/api/v1/rfcs/catalog').status_code, 401)
        self.assertEqual(self.client.post('/api/v1/rfcs/preview', json={'action':'WAN_PRIMARY'}).status_code, 401)

    def test_viewer(self):
        headers = self.login('VIEWER')
        response = self.client.get('/api/v1/rfcs/catalog')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()['scenarios']), 6)
        self.assertEqual(response.headers['cache-control'], 'no-store')
        self.assertEqual(self.client.post('/api/v1/rfcs/preview', headers=headers, json={'action':'WAN_PRIMARY'}).status_code, 403)

    def test_operator(self):
        headers = self.login('OPERATOR')
        for row in contract.catalog():
            response = self.client.post('/api/v1/rfcs/preview', headers=headers, json={'action':row['action']})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), contract.preview({'action':row['action']}))

    def test_origin_csrf(self):
        headers = self.login('OPERATOR')
        path = '/api/v1/rfcs/preview'
        for supplied in ({}, {'Origin':headers['Origin']}, dict(headers, Origin='http://example.invalid'), dict(headers, **{'X-CSRF-Token':'invalid'})):
            self.assertEqual(self.client.post(path, headers=supplied, json={'action':'WAN_PRIMARY'}).status_code, 403)

    def test_reject_untrusted_input(self):
        headers = self.login('OPERATOR')
        path = '/api/v1/rfcs/preview'
        self.assertEqual(self.client.get('/api/v1/rfcs/catalog?target=ens33').status_code, 400)
        self.assertEqual(self.client.post(path+'?target=ens33', headers=headers, json={'action':'WAN_PRIMARY'}).status_code, 400)
        self.assertEqual(self.client.post(path, headers=headers, json={'action':'WAN_PRIMARY','target':'ens33'}).status_code, 400)
        self.assertEqual(self.client.post(path, headers=dict(headers, **{'Content-Type':'application/json'}), content='{"action":"WAN_PRIMARY","action":"SDN_PORT"}').status_code, 400)
        self.assertEqual(self.client.post(path, headers=headers, json={'action':'x'*5000}).status_code, 413)
        self.assertEqual(self.client.post(path, headers=headers, content='text').status_code, 415)

    def test_no_execution_routes(self):
        headers = self.login('OPERATOR')
        for path in ('/api/v1/rfcs', '/api/v1/rfcs/approve', '/api/v1/rfcs/execute', '/api/v1/rfcs/restore'):
            self.assertEqual(self.client.post(path, headers=headers, json={}).status_code, 404)
        schema = self.client.get('/openapi.json').json()
        self.assertEqual(set(schema['paths']['/api/v1/rfcs/catalog']), {'get'})
        self.assertEqual(schema['paths']['/api/v1/rfcs/catalog']['get']['tags'], ['Intervenciones supervisadas'])
        self.assertIn('no ejecutable', schema['paths']['/api/v1/rfcs/preview']['post']['description'])
