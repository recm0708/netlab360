"""Probamos la frontera administrativa sin ejecutar operaciones de red."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import subprocess

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('rfc_admin_test', ROOT/'scripts/s08/rfc_admin.py')
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)


class Fake:
    """Backend aislado con observaciones y resultado controlables."""
    def __init__(self):
        self.identity = 'initial'
        self.calls = 0
        self.result = {'restored':True,'stimulus_observed':True}
        self.error = None
        self.after = None

    def snapshot(self, action):
        return {'identity':self.identity,'action':action}

    def cycle(self, action, baseline):
        self.calls += 1
        if self.error:
            raise self.error
        if self.after:
            self.identity = self.after
        return self.result


class AdminTests(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.backend = Fake()
        self.tick = 1
        self.boot = 'boot-one'
        self.j = self.reopen()

    def reopen(self):
        return M.AdminJournal(self.root,self.backend,clock=lambda:self.tick,boot=lambda:self.boot)

    def prepare(self,action='WAN_PRIMARY'):
        return self.j.prepare(action)['binding']['id']

    def test_two_available(self):
        for action in M.AVAILABLE:
            rid = self.prepare(action)
            self.assertEqual(self.j.execute(rid,lambda p:True)['state'],'VERIFIED')
        self.assertEqual(self.backend.calls,2)

    def test_four_disabled_and_arbitrary(self):
        for action in ('OSPF_COST','HTTP_HA','LACP_MEMBER','SDN_PORT','ens33','shell','WAN_PRIMARY;id'):
            with self.assertRaisesRegex(ValueError,'EXECUTOR_UNAVAILABLE'):
                self.prepare(action)
        self.assertEqual(self.backend.calls,0)

    def test_expiry(self):
        rid = self.prepare()
        self.tick += M.TTL
        with self.assertRaisesRegex(ValueError,'EXPIRED'):
            self.j.execute(rid,lambda p:True)
        self.assertEqual(self.j.load(rid)['state'],'EXPIRED')
        self.assertEqual(self.backend.calls,0)

    def test_expiry_during_confirmation(self):
        rid = self.prepare()
        def expired(phrase):
            self.tick += M.TTL
            return True
        with self.assertRaisesRegex(ValueError,'EXPIRED'):
            self.j.execute(rid,expired)
        self.assertEqual(self.backend.calls,0)

    def test_boot_change(self):
        rid = self.prepare()
        self.boot = 'boot-two'
        with self.assertRaisesRegex(ValueError,'EXPIRED'):
            self.j.execute(rid,lambda p:True)
        self.assertEqual(self.backend.calls,0)

    def test_declined_approval(self):
        rid = self.prepare()
        with self.assertRaisesRegex(ValueError,'APPROVAL_DENIED'):
            self.j.execute(rid,lambda p:False)
        self.assertEqual(self.j.load(rid)['state'],'PENDING')
        self.assertEqual(self.backend.calls,0)

    def test_confirmation_binds_digest(self):
        rid = self.prepare()
        expected = 'APROBAR '+rid+' '+self.j.load(rid)['digest']
        self.j.execute(rid,lambda phrase:phrase==expected)
        self.assertEqual(self.backend.calls,1)

    def test_changed_baseline(self):
        rid = self.prepare()
        self.backend.identity = 'different'
        with self.assertRaisesRegex(ValueError,'BASELINE_CHANGED'):
            self.j.execute(rid,lambda p:True)
        self.assertEqual(self.backend.calls,0)

    def test_global_pending(self):
        self.prepare()
        with self.assertRaisesRegex(ValueError,'UNRESOLVED_TRANSACTION'):
            self.prepare('HQ_LATENCY')

    def test_replay_after_reopen(self):
        rid = self.prepare()
        self.j.execute(rid,lambda p:True)
        self.j = self.reopen()
        with self.assertRaisesRegex(ValueError,'NOT_PENDING'):
            self.j.execute(rid,lambda p:True)
        self.assertEqual(self.backend.calls,1)

    def test_cancel(self):
        rid = self.prepare()
        self.j.cancel(rid)
        with self.assertRaisesRegex(ValueError,'NOT_PENDING'):
            self.j.execute(rid,lambda p:True)
        self.prepare('HQ_LATENCY')
        self.assertEqual(self.backend.calls,0)

    def test_consumed_before_cycle(self):
        rid = self.prepare()
        def inspect(action,baseline):
            self.assertEqual(self.j.load(rid)['state'],'EXECUTING')
            return {'restored':True,'stimulus_observed':True}
        self.backend.cycle = inspect
        self.j.execute(rid,lambda p:True)

    def test_uncertain_blocks_new_action(self):
        rid = self.prepare()
        self.backend.error = TimeoutError('unknown')
        with self.assertRaises(TimeoutError):
            self.j.execute(rid,lambda p:True)
        self.j = self.reopen()
        self.assertEqual(self.j.load(rid)['state'],'REVIEW_REQUIRED')
        with self.assertRaisesRegex(ValueError,'UNRESOLVED_TRANSACTION'):
            self.prepare('HQ_LATENCY')

    def test_postcondition_mismatch(self):
        rid = self.prepare()
        self.backend.after = 'other'
        with self.assertRaisesRegex(ValueError,'POSTCONDITIONS_CHANGED'):
            self.j.execute(rid,lambda p:True)
        self.assertEqual(self.j.load(rid)['state'],'REVIEW_REQUIRED')

    def test_missing_stimulus(self):
        rid = self.prepare()
        self.backend.result = {'restored':True,'stimulus_observed':False}
        with self.assertRaisesRegex(ValueError,'CYCLE_UNVERIFIED'):
            self.j.execute(rid,lambda p:True)

    def test_bad_id(self):
        with self.assertRaisesRegex(ValueError,'INVALID_ID'):
            self.j.load('../etc/passwd')

    def test_tampered_binding(self):
        rid = self.prepare()
        row = self.j.load(rid)
        row['binding']['action']='HQ_LATENCY'
        self.j.save(row)
        with self.assertRaisesRegex(ValueError,'INVALID_JOURNAL'):
            self.j.load(rid)

    def test_exclusive_lock(self):
        with self.j.lock():
            with self.assertRaises(BlockingIOError):
                self.prepare()


class RealBackendTests(unittest.TestCase):
    """Ejercitamos secuencias reales con controladores sustituidos por mocks."""
    def test_wan_sequence(self):
        b=M.RealBackend()
        identity={'session':'fixed'}
        rid='a'*32
        values=[{'id':rid,'status':'DOWN','identity':identity},{'status':'UP'},{'status':'VERIFIED'}]
        with patch.object(b,'wan',side_effect=values) as call:
            result=b.cycle('WAN_PRIMARY',{'resource_identity':identity})
        self.assertTrue(result['restored'])
        self.assertEqual([c.args for c in call.call_args_list],[('start',),('restore',rid),('finish',rid)])

    def test_wan_restore_on_identity_mismatch(self):
        b=M.RealBackend()
        rid='b'*32
        with patch.object(b,'wan',side_effect=[{'id':rid,'status':'DOWN','identity':'wrong'},{'status':'UP'}]) as call:
            with self.assertRaisesRegex(ValueError,'WAN_STIMULUS_UNVERIFIED'):
                b.cycle('WAN_PRIMARY',{'resource_identity':'correct'})
        self.assertEqual([c.args for c in call.call_args_list],[('start',),('restore',rid)])

    def test_netem_watchdog_sequence(self):
        b=M.RealBackend()
        token='a'*16
        values=[{'state':'APPLIED','qdisc':'OWN_NETEM','token':token,'ns_identity':[1,2]},
                {'state':'RESTORED','qdisc':'BASELINE','token':token,'restoration_trigger':'WATCHDOG'}]
        with patch.object(b,'netem',side_effect=['S06_042_PRODUCTION_QDISC=APPLIED\n','S06_042_CLEANUP=OK\n']) as call, patch.object(b,'netem_status',side_effect=values):
            result=b.cycle('HQ_LATENCY',{'resource_identity':[1,2]})
        self.assertTrue(result['restored'])
        self.assertEqual(call.call_args_list[-1].args,('cleanup',))

    def test_netem_foreign_state_never_cleans(self):
        b=M.RealBackend()
        with patch.object(b,'netem',return_value='S06_042_PRODUCTION_QDISC=APPLIED\n') as call, patch.object(b,'netem_status',return_value={'state':'ESCALATED','qdisc':'OTHER'}):
            with self.assertRaisesRegex(ValueError,'NETEM_APPLY_UNVERIFIED'):
                b.cycle('HQ_LATENCY',{'resource_identity':[1,2]})
        self.assertEqual(call.call_count,1)

    def test_unsupported_no_backend(self):
        with self.assertRaisesRegex(ValueError,'EXECUTOR_UNAVAILABLE'):
            M.RealBackend().cycle('SDN_PORT',{})

    def test_legacy_file_hash_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'s07-preflight.py'
            path.write_text('changed')
            with patch.object(M,'trusted',return_value=path), patch.object(subprocess,'run') as call:
                with self.assertRaisesRegex(ValueError,'CONTROLLER_CHANGED'):
                    M.RealBackend().preflight()
            call.assert_not_called()
