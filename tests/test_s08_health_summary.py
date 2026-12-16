"""Verificamos agregación, vigencia y la proyección pública mínima."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'servicios/consola-s08'))
from api import health_summary as H, network_health as N


# Construimos cortes sintéticos de adquisición y sondas para distinguir salud normal, pérdida de redundancia y evidencia desconocida.
class HealthSummaryTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        stamp = self.now.isoformat()
        self.cut = {'started_at_utc': stamp, 'routers': dict.fromkeys(N.SITES, True),
                    'wan_redundancy': dict.fromkeys(('S1','S2'), 'NORMAL'),
                    'vlans': {k:{'state':'NORMAL'} for k in N.VLAN}, 'sdn':{'state':'NORMAL'}}
        self.obs = [{'source':'NOC_S05', 'resource': k, 'quality':'VALID', 'state':'NORMAL',
                     'observed_at_utc':stamp} for k in ('LACP-HQ','LACP-S1','LACP-S2','FRONTAL_HQ')]
        self.probes = {'probes':[{'probe':{'id':k}, 'quality':'VALID', 'latest':{
            'timestamp_unix':self.now.timestamp()-1, 'scrape_up':1, 'probe_success':1}} for k in H.PROBES]}

    def build(self):
        return H.build(self.cut, self.obs, self.probes, {}, self.now, 'boot')

    # Fallos medidos, ausencia de evidencia y pérdida de redundancia son distintos.
    def test_normal(self):
        self.assertEqual(self.build()['state'], 'NORMAL')
    def test_degraded(self):
        self.cut['wan_redundancy']['S1']='DEGRADED'
        self.assertEqual(self.build()['state'], 'DEGRADED')
    def test_missing(self):
        self.obs.pop()
        self.assertEqual(self.build()['state'], 'UNKNOWN')
    def test_fault(self):
        self.probes['probes'][0]['latest']['probe_success']=0
        self.assertEqual(self.build()['state'], 'FAULT')
    def test_offline(self):
        self.cut['routers']=dict.fromkeys(N.SITES, False)
        self.assertEqual(self.build()['state'], 'OFFLINE')
    def test_stale_probe(self):
        self.probes['probes'][0]['latest']['timestamp_unix']-=21
        self.assertEqual(self.build()['state'], 'UNKNOWN')
    def test_scope_denominators(self):
        """Los denominadores provienen del catálogo, no de las respuestas recibidas."""
        snapshot = self.build()
        scopes = H.scope_summary(snapshot['checks'], snapshot['state'])
        self.assertEqual(scopes['global']['expected'], 24)
        self.assertEqual(scopes['global']['known'], 24)
        self.assertEqual(scopes['global']['state'], 'NORMAL')
        self.assertEqual(set(scopes['sites']), {'HQ', 'S1', 'S2'})
        self.assertEqual(scopes['sites']['HQ']['expected'], 13)
        self.assertEqual(scopes['sites']['S1']['expected'], 7)
        self.assertEqual(scopes['sites']['S2']['expected'], 11)
        self.assertEqual(scopes['domains']['vlan']['expected'], 9)

    def test_scope_partial_coverage(self):
        """La ausencia de una fuente no reduce el denominador ni acredita normalidad."""
        scopes = H.scope_summary({'router:HQ': 'NORMAL'}, 'UNKNOWN')
        self.assertEqual(scopes['global']['known'], 1)
        self.assertEqual(scopes['global']['unknown'], 23)
        self.assertEqual(scopes['global']['state'], 'UNKNOWN')
        self.assertEqual(scopes['sites']['S1']['known'], 0)
        self.assertEqual(scopes['sites']['S1']['state'], 'UNKNOWN')

    def test_scope_failure_not_hidden(self):
        """Un fallo observado permanece explícito aunque otras fuentes estén ausentes."""
        scopes = H.scope_summary({'vlan:220': 'FAULT'}, 'FAULT')
        self.assertEqual(scopes['domains']['vlan']['state'], 'FAULT')
        self.assertEqual(scopes['sites']['S1']['state'], 'FAULT')
        self.assertEqual(scopes['sites']['HQ']['state'], 'UNKNOWN')
        self.assertEqual(scopes['global']['fault'], 1)

    def test_scope_redundancy_degraded(self):
        """Una pérdida de redundancia afecta al enlace compartido sin fingir caída de sede."""
        checks = self.build()['checks']
        checks['wan:S1'] = 'DEGRADED'
        scopes = H.scope_summary(checks, 'DEGRADED')
        self.assertEqual(scopes['sites']['HQ']['state'], 'DEGRADED')
        self.assertEqual(scopes['sites']['S1']['state'], 'DEGRADED')
        self.assertEqual(scopes['sites']['S2']['state'], 'NORMAL')

    def test_scope_invalid_input(self):
        """Los valores arbitrarios y las claves ajenas no acreditan observaciones."""
        scopes = H.scope_summary({'router:HQ': 'INVALID', 'unlisted': 'NORMAL'}, 'NORMAL')
        self.assertEqual(scopes['global']['known'], 0)
        self.assertEqual(scopes['global']['state'], 'UNKNOWN')
        self.assertEqual(H.scope_summary(None, 'NORMAL')['global']['unknown'], 24)

    def test_scope_offline(self):
        """La condición global fuera de línea exige los tres routers en fallo."""
        checks = dict.fromkeys(('router:HQ', 'router:S1', 'router:S2'), 'FAULT')
        self.assertEqual(H.scope_summary(checks, 'OFFLINE')['global']['state'], 'OFFLINE')
        self.assertNotEqual(H.scope_summary({}, 'OFFLINE')['global']['state'], 'OFFLINE')

    def test_service_process_does_not_prove_function(self):
        """Un proceso activo no se transforma en disponibilidad funcional."""
        cut = self.build()
        cut['services']['netlab360-s08-rag.service'] = 'ACTIVE'
        row = H.service_evidence(cut)['netlab360-s08-rag.service']
        self.assertEqual(row['process'], 'ACTIVE')
        self.assertEqual(row['state'], 'UNKNOWN')
        self.assertEqual(row['kind'], 'UNAVAILABLE')

    def test_service_probe_failure_preserves_coverage(self):
        """Una falla HTTP observada no implica una falla de Prometheus."""
        cut = self.build()
        cut['checks']['probe:s2-hq-http'] = 'FAULT'
        rows = H.service_evidence(cut)
        self.assertEqual(rows['netlab360-s04-prometheus.service']['state'], 'NORMAL')
        self.assertEqual(rows['netlab360-s05-ha-frontal-hq.service']['state'], 'FAULT')

    def test_service_missing_sources(self):
        """La pérdida de una fuente degrada cobertura sin inventar resultados."""
        cut = self.build()
        cut['checks']['probe:hq-s1-icmp'] = 'UNKNOWN'
        rows = H.service_evidence(cut)
        self.assertEqual(rows['netlab360-s04-prometheus.service']['known'], 4)
        self.assertEqual(rows['netlab360-s04-prometheus.service']['state'], 'DEGRADED')
        self.assertEqual(rows['netlab360-s08-observe-bb-hq.service']['known'], 1)

    def test_service_catalog_and_modes(self):
        """Conservamos los 29 procesos y dos recursos lógicos independientes."""
        rows = H.service_evidence(self.build())
        self.assertEqual(len(rows), 31)
        self.assertEqual(rows['resource:frr']['process'], 'NOT_APPLICABLE')
        self.assertEqual(rows['resource:faucet']['state'], 'NORMAL')
        self.assertEqual(rows['netlab360-s08-inference.timer']['mode'], 'TIMER')
        self.assertEqual(rows['netlab360-s08-inference.service']['mode'], 'PERIODIC_ONESHOT')

    def test_public_minimum(self):
        self.assertEqual(set(H.public(self.build(),self.now,'boot')), {'schema','state','observed_at_utc','valid_for_ms'})
    def test_wrong_boot(self):
        self.assertEqual(H.public(self.build(),self.now,'other')['state'],'UNKNOWN')
    def test_expiry(self):
        self.assertEqual(H.public(self.build(),self.now+timedelta(seconds=26),'boot')['state'],'UNKNOWN')
    def test_periodic_idle(self):
        self.assertEqual(H.unit_state('netlab360-s08-rca.service', {'LoadState':'loaded','ActiveState':'inactive','Result':'success'}),'WAITING')
    def test_failed_unit(self):
        self.assertEqual(H.unit_state('x', {'LoadState':'loaded','ActiveState':'failed','Result':'exit-code'}),'FAILED')
    def test_unknown_unit(self):
        self.assertEqual(H.unit_state('x', None),'UNKNOWN')
