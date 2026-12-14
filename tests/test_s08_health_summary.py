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
