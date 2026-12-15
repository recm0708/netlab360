"""Contrastamos propuestas ampliadas, digests históricos y aislamiento de NOOP sin ejecutar intervenciones."""
import hashlib
import importlib
from pathlib import Path
import tempfile
import unittest

import test_s08_rfc_admin as admin
import test_s08_rfc_supervisadas as sup
import test_s08_resilience_context as context

C=importlib.import_module(sup.NAME+'.rfc_contract')


class ExpandedCatalogTests(unittest.TestCase):
    """Probamos el contrato fijo y las solicitudes inertes con persistencia temporal."""
    def test_exact_controller_catalog(self):
        self.assertEqual(tuple(r['action'] for r in C.supervised_catalog()),admin.M.AVAILABLE)
        self.assertEqual(len(C.supervised_catalog()),42)
        self.assertEqual(C.supervised_catalog()[:6],C.catalog())

    def test_historical_digest_unchanged(self):
        for action in admin.M.HISTORICAL_ACTIONS:
            row=dict(id='1'*32,actor='operator',session='a'*64,action=action,boot='boot',created=1,expires=2)
            expected=hashlib.sha256(sup.S.canonical(dict(sup.S.binding(row),selection=C.preview({'action':action})['selection'])).encode()).hexdigest()
            self.assertEqual(sup.S.bound_digest(row),expected)
            self.assertEqual(C.preview({'action':action}),C.supervised_preview({'action':action}))

    def test_noop_denies_all_additions(self):
        for row in C.supervised_catalog()[6:]:
            with self.assertRaises(ValueError):C.preview({'action':row['action']})

    def test_expanded_proposals_persist_and_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=sup.S.SupervisedStore(Path(tmp),997,clock=lambda:1000,boot='boot')
            owner=dict(actor='operator',session='a'*64)
            # Registramos y cancelamos cada propuesta con una base temporal; jamás reclamamos autoridad.
            for i,row in enumerate(C.supervised_catalog(),1):
                rid=f'{i:032x}';msg=dict(owner,op='supervised_request',id=rid,action=row['action'])
                reply=store.dispatch(997,msg)
                self.assertTrue(reply['ok'],row['action']);self.assertEqual(reply['request']['state'],'PENDING')
                self.assertFalse(reply['execution_enabled']);self.assertFalse(reply['network_mutations_authorized'])
                self.assertEqual(store.dispatch(997,msg),reply)
                self.assertEqual(store.dispatch(997,dict(owner,op='supervised_cancel',id=rid))['request']['state'],'CANCELLED')

    def test_reject_client_controls(self):
        for payload in ({'action':'ens33'},{'action':'MULTISITE_ISOLATE','target':'ens33'}, {'action':'WAN_PRIMARY','supervised':True},{'action':'MULTISITE_ISOLATE','approved':True}):
            with self.assertRaises(ValueError):C.supervised_preview(payload)

    def test_context_preserves_limits(self):
        expanded=context.C.project(supervised=True);old=context.C.project()
        self.assertEqual(set(expanded['scenarios']),set(admin.M.AVAILABLE))
        self.assertEqual({key:expanded['scenarios'][key] for key in old['scenarios']},old['scenarios'])
        self.assertTrue(all(not r['execution_enabled'] for r in expanded['scenarios'].values()))
        self.assertIn('capa 2',expanded['scenarios']['VLAN_GATEWAY_120']['impact'])
        self.assertIn('no detiene',expanded['scenarios']['MULTISITE_ISOLATE']['impact'])

    def test_unknown_catalog_not_executable(self):
        for action in ('VM_STOP','DOCKER_STOP','MULTISITE_ISOLATE;id',''):
            with self.assertRaises(ValueError):C.supervised_preview({'action':action})
