"""Comprobamos selección fija, observaciones y contrato sintético de retorno."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('nl360_rfc_adapters_test', ROOT/'scripts/s08/rfc_adaptadores.py')
module = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = module
SPEC.loader.exec_module(module)
M = module


def valid_output(adapter):
    if adapter.action == 'WAN_PRIMARY':
        return json.dumps({'ok':True,'mode':'READ_ONLY','target':'HQ/s1p','admin_up':True,'identity':{'ifindex':42}})
    if adapter.action == 'OSPF_COST':
        return json.dumps({'ok':True,'identity_verified':True,'configuration_status':'MET',
                           'costs':[{'site':'S1','interface':'s1b','desired':100,'observed':100}],
                           'execution_authorized':False,'network_mutations_authorized':False})
    return '\n'.join(adapter.markers)


def trace():
    stages = ('BASELINE','ARMED','APPLYING','FAULT_OBSERVED','RESTORING','RESTORED','VERIFIED','WATCHDOG_CANCELLED')
    return [{'stage':stage,'tick_ms':i*100,'identity':'resource-pin-test',
             'watchdog_active':0<i<7} for i,stage in enumerate(stages)]


# Contrastamos seis acciones fijas, trazas ordenadas y watchdog previo al estímulo, sin asumir restauración.
class AdapterTests(unittest.TestCase):
    def test_six_actions(self):
        self.assertEqual(len(M.ADAPTERS),6)
        self.assertEqual(len({a.action for a in M.ADAPTERS}),6)

    def test_fixed_scope(self):
        for action in ('ens33','execute','WAN_PRIMARY; id',None,{'action':'WAN_PRIMARY'}):
            with self.assertRaises(ValueError): M.select(action)

    def test_all_read_only(self):
        for adapter in M.ADAPTERS:
            runner=Mock(return_value=subprocess.CompletedProcess(adapter.argv,0,valid_output(adapter),''))
            value=M.observe(adapter.action,runner=runner)
            self.assertEqual(value['baseline'],'VERIFIED_READ_ONLY')
            self.assertIs(value['execution_authorized'],False)
            self.assertIs(value['network_mutations_authorized'],False)
            self.assertEqual(runner.call_args.args[0],adapter.argv)
            self.assertNotIn('shell',runner.call_args.kwargs)

    def test_nonzero_denied(self):
        runner=Mock(return_value=subprocess.CompletedProcess([],1,'',''))
        with self.assertRaisesRegex(ValueError,'PRECHECK_FAILED'): M.observe('WAN_PRIMARY',runner=runner)

    def test_timeout_denied(self):
        with self.assertRaisesRegex(ValueError,'OBSERVATION_UNAVAILABLE'):
            M.observe('WAN_PRIMARY',runner=Mock(side_effect=subprocess.TimeoutExpired([],1)))

    def test_missing_markers(self):
        with self.assertRaisesRegex(ValueError,'BASELINE_NOT_VERIFIED'):
            M.verify_output(M.select('HTTP_HA'),'OK')

    def test_wan_not_up(self):
        a=M.select('WAN_PRIMARY'); value=json.loads(valid_output(a)); value['admin_up']=False
        with self.assertRaises(ValueError): M.verify_output(a,json.dumps(value))

    def test_ospf_wrong_cost(self):
        a=M.select('OSPF_COST'); value=json.loads(valid_output(a)); value['costs'][0]['observed']=150
        with self.assertRaises(ValueError): M.verify_output(a,json.dumps(value))

    def test_duplicate_json(self):
        with self.assertRaisesRegex(ValueError,'DUPLICATE_KEY'):
            M.verify_output(M.select('WAN_PRIMARY'),'{"ok":true,"ok":false}')

    def test_traces_all_actions(self):
        for a in M.ADAPTERS:
            result=M.validate_trace(a.action,trace())
            self.assertTrue(result['trace_valid']); self.assertFalse(result['execution_authorized'])

    def test_watchdog_before_mutation(self):
        events=trace(); events[1]['watchdog_active']=False
        with self.assertRaisesRegex(ValueError,'WATCHDOG_NOT_VERIFIED'): M.validate_trace('WAN_PRIMARY',events)

    def test_identity_change(self):
        events=trace(); events[4]['identity']='replacement'
        with self.assertRaisesRegex(ValueError,'RESOURCE_CHANGED'): M.validate_trace('SDN_PORT',events)

    def test_cancel_before_verify(self):
        events=trace(); events[5]['watchdog_active']=False
        with self.assertRaisesRegex(ValueError,'WATCHDOG_NOT_VERIFIED'): M.validate_trace('LACP_MEMBER',events)

    def test_expired_watchdog(self):
        events=trace()
        for event in events[2:]: event['tick_ms']+=35000
        with self.assertRaisesRegex(ValueError,'WATCHDOG_DEADLINE'): M.validate_trace('HQ_LATENCY',events)

    def test_out_of_order(self):
        events=trace(); events[2],events[3]=events[3],events[2]
        with self.assertRaisesRegex(ValueError,'TRACE_INVALID'): M.validate_trace('HTTP_HA',events)

    def test_incomplete_restore(self):
        with self.assertRaisesRegex(ValueError,'TRACE_INCOMPLETE'): M.validate_trace('OSPF_COST',trace()[:-2])
