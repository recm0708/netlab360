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


# Contrastamos preparación, consumo único, vigencia y retorno del ejecutor con un backend de prueba.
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

    def test_six_available(self):
        for action in M.AVAILABLE:
            rid = self.prepare(action)
            self.assertEqual(self.j.execute(rid,lambda p:True)['state'],'VERIFIED')
        self.assertEqual(self.backend.calls,6)

    def test_arbitrary_actions_denied(self):
        for action in ('ens33','shell','WAN_PRIMARY;id','UNKNOWN'):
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
            M.RealBackend().cycle('ens33',{})

    def test_legacy_file_hash_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'s07-preflight.py'
            path.write_text('changed')
            with patch.object(M,'trusted',return_value=path), patch.object(subprocess,'run') as call:
                with self.assertRaisesRegex(ValueError,'CONTROLLER_CHANGED'):
                    M.RealBackend().preflight()
            call.assert_not_called()


class ResourceGuardTests(unittest.TestCase):
    """Ensayamos el journal de recuperación con recursos y temporizadores simulados."""
    # Preparamos la persistencia temporal y los sustitutos del backend para probar las guardas sin intervenir recursos reales.
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.guard=M.ResourceGuard(Path(tmp.name))
        self.identity={'resource':'fixed'}
        self.up=True
        self.armed=False
        self.changes=[]
        self.action='HTTP_HA'
        self.patch('trusted',side_effect=lambda p,**kw: p)
        self.patch('boot_id',return_value='boot-a')
        self.patch('resource_identity',side_effect=lambda a:(self.identity,self.up))
        self.patch('observe_resource',side_effect=self.observe)
        self.patch('wait_observed',side_effect=self.wait)
        self.patch('set_resource',side_effect=self.change)
        self.patch('output',side_effect=self.command)
        self.arm=patch.object(self.guard,'arm',side_effect=self.arm_timer).start()
        self.addCleanup(patch.stopall)
        patch.object(self.guard,'active',side_effect=lambda rid:self.armed).start()

    def patch(self,name,**kw):
        return patch.object(M,name,**kw).start()

    def observe(self,action,up):
        M.require(self.up is up,'MOCK_STATE_MISMATCH')
        return self.identity

    def wait(self,action,up,identity):
        M.require(self.observe(action,up)==identity,'MOCK_IDENTITY_MISMATCH')

    def change(self,action,identity,up):
        M.require(self.identity==identity,'MOCK_IDENTITY_MISMATCH')
        M.require(up or self.armed,'MOCK_NOT_ARMED')
        self.changes.append((action,up))
        self.up=up

    def arm_timer(self,rid):
        self.armed=True

    def command(self,*args,**kw):
        if args[:2]==('/usr/bin/systemctl','stop'):
            self.armed=False
        else:
            raise AssertionError(args)
        return ''

    def row(self):
        files=list(self.guard.directory.glob('*.json'))
        self.assertEqual(len(files),1)
        return self.guard.read(files[0].stem)

    def test_three_resource_cycles(self):
        for action in M.RESOURCE_ACTIONS:
            result=self.guard.cycle(action,self.identity)
            self.assertTrue(result['restored'])
            self.assertTrue(self.up)
            self.assertFalse(self.armed)
        self.assertEqual(self.changes,[(a,up) for a in M.RESOURCE_ACTIONS for up in (False,True)])

    def test_watchdog_order_and_journal(self):
        result=self.guard.cycle(self.action,self.identity)
        row=self.guard.read(result['resource_id'])
        self.assertEqual([e['state'] for e in row['events']],['PREPARED','ARMED','APPLYING','FAULT_OBSERVED','RESTORING','RESTORED','VERIFIED'])

    def test_arm_failed_no_mutation(self):
        self.arm.side_effect=ValueError('arm failed')
        with self.assertRaises(ValueError):
            self.guard.cycle(self.action,self.identity)
        self.assertEqual(self.changes,[])
        self.assertEqual(self.row()['state'],'PREPARED')

    def test_unarmed_no_mutation(self):
        self.arm.side_effect=lambda rid:None
        with self.assertRaisesRegex(ValueError,'RESOURCE_WATCHDOG_NOT_READY'):
            self.guard.cycle(self.action,self.identity)
        self.assertEqual(self.changes,[])

    def test_observation_failure_restores(self):
        def wait(action,up,identity):
            if not up:
                raise ValueError('no fault observation')
            self.wait(action,up,identity)
        M.wait_observed.side_effect=wait
        with self.assertRaisesRegex(ValueError,'no fault observation'):
            self.guard.cycle(self.action,self.identity)
        self.assertTrue(self.up)
        self.assertTrue(self.armed)
        self.assertEqual(self.row()['state'],'VERIFIED')

    def test_apply_failure_retains_watchdog(self):
        M.set_resource.side_effect=ValueError('apply uncertain')
        with self.assertRaises(ValueError):
            self.guard.cycle(self.action,self.identity)
        self.assertTrue(self.armed)
        self.assertEqual(self.row()['state'],'APPLYING')

    def test_restore_refuses_replaced_identity(self):
        M.set_resource.side_effect=ValueError('apply uncertain')
        with self.assertRaises(ValueError):
            self.guard.cycle(self.action,self.identity)
        row=self.row()
        self.identity={'resource':'foreign'}
        with self.assertRaisesRegex(ValueError,'RESOURCE_IDENTITY_CHANGED'):
            self.guard.restore(row['binding']['id'])
        self.assertEqual(self.row()['state'],'REVIEW_REQUIRED')
        self.assertTrue(self.armed)
        self.assertEqual(M.set_resource.call_count,1)

    def test_unowned_change_not_restored(self):
        self.arm.side_effect=ValueError('arm failed')
        with self.assertRaises(ValueError):
            self.guard.cycle(self.action,self.identity)
        row=self.row()
        self.up=False
        with self.assertRaisesRegex(ValueError,'UNOWNED_RESOURCE_CHANGE'):
            self.guard.restore(row['binding']['id'])
        self.assertEqual(self.changes,[])

    def test_old_boot_never_restored(self):
        self.arm.side_effect=ValueError('arm failed')
        with self.assertRaises(ValueError):
            self.guard.cycle(self.action,self.identity)
        row=self.row()
        M.boot_id.return_value='boot-b'
        with self.assertRaisesRegex(ValueError,'RESOURCE_BOOT_CHANGED'):
            self.guard.restore(row['binding']['id'])
        self.assertEqual(self.changes,[])

    def test_verified_history_survives_boot(self):
        rid=self.guard.cycle(self.action,self.identity)['resource_id']
        M.boot_id.return_value='boot-b'
        self.assertEqual(self.guard.read(rid)['state'],'VERIFIED')
        self.guard.cycle(self.action,self.identity)

    def test_unresolved_blocks_next_cycle(self):
        self.arm.side_effect=ValueError('arm failed')
        with self.assertRaises(ValueError):
            self.guard.cycle(self.action,self.identity)
        self.arm.side_effect=self.arm_timer
        with self.assertRaisesRegex(ValueError,'RESOURCE_UNRESOLVED'):
            self.guard.cycle('SDN_PORT',self.identity)
        self.assertEqual(self.changes,[])

    def test_guard_refuses_unknown_action(self):
        with self.assertRaisesRegex(ValueError,'RESOURCE_ACTION_DENIED'):
            self.guard.cycle('ens33',self.identity)
        self.assertEqual(self.changes,[])


class NewExecutorTests(unittest.TestCase):
    """El despacho selecciona exclusivamente los adaptadores definidos."""
    def test_dispatch_ospf(self):
        with patch.object(M,'ospf_cycle',return_value={'restored':True}) as cycle:
            self.assertTrue(M.RealBackend().cycle('OSPF_COST',{'resource_identity':{'id':'test'}})['restored'])
            cycle.assert_called_once_with({'id':'test'})

    def test_dispatch_three_resources(self):
        for action in M.RESOURCE_ACTIONS:
            with patch.object(M,'ResourceGuard') as guard:
                M.RealBackend().cycle(action,{'resource_identity':{'id':'test'}})
                guard.return_value.cycle.assert_called_once_with(action,{'id':'test'})

    def test_set_resource_checks_identity(self):
        with patch.object(M,'resource_identity',return_value=({'id':'other'},False)), patch.object(M,'output') as command:
            with self.assertRaisesRegex(ValueError,'RESOURCE_IDENTITY_CHANGED'):
                M.set_resource('SDN_PORT',{'id':'original'},True)
            command.assert_not_called()

    def test_set_resource_exact_commands(self):
        expected={
            'HTTP_HA':('/usr/bin/systemctl','stop',M.HTTP_UNIT),
            'LACP_MEMBER':('/usr/sbin/ip','-n',M.CLIENT_NS,'link','set','dev','s5c1','down'),
            'SDN_PORT':('/usr/sbin/ip','link','set','dev','sdna0','down'),
        }
        for action,args in expected.items():
            with patch.object(M,'resource_identity',side_effect=[({'id':'fixed'},True),({'id':'fixed'},False)]), patch.object(M,'output') as command:
                M.set_resource(action,{'id':'fixed'},False)
                self.assertEqual(command.call_args.args,args)

    def test_ping_partial_is_not_isolation(self):
        from subprocess import CompletedProcess
        with patch.object(M,'fixed_run',return_value=CompletedProcess([],1,'2 packets transmitted, 1 received, 50% packet loss','')):
            with self.assertRaisesRegex(ValueError,'ICMP_COUNT_MISMATCH'):
                M.ping('nl360-s05-sdn-b','198.18.41.13',False)


class OspfCycleTests(unittest.TestCase):
    """La secuencia OSPF reutiliza el contrato de la transacción histórica."""
    # Preparamos la persistencia temporal y los sustitutos del backend para probar las guardas sin intervenir recursos reales.
    def setUp(self):
        from unittest.mock import MagicMock
        from contextlib import nullcontext
        self.m=MagicMock()
        self.pf=MagicMock()
        self.b=MagicMock()
        self.trial=self.m.Trial.return_value
        self.expected={'costs':{'S1/s1b':100}}
        self.b.snapshot.return_value=self.expected
        self.pf.exclusive.side_effect=lambda path:nullcontext()
        self.pf.profile.return_value={'S1':{'s1b':100}}
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.m.STATE=Path(tmp.name)
        self.m.PREFSTATE=Path(tmp.name)
        self.m.unit.return_value='netlab360-s07-ospf-test'
        self.trial.start.return_value={'baseline':self.expected,'status':'DRIFT_VERIFIED'}
        self.trial.load.return_value={'status':'VERIFIED','final_observation':self.expected,'events':[{'state':'VERIFIED','source':'WATCHDOG'}]}
        self.b.timer_active.side_effect=[True,False,False]

    def test_verified_watchdog(self):
        with patch.object(M,'ospf_objects',return_value=(self.m,self.pf,self.b)):
            self.assertTrue(M.ospf_cycle(self.expected)['restored'])
        self.trial.request.assert_called_once_with(0,{'S1/s1b':100})
        self.trial.start.assert_called_once()

    def test_no_mutation_if_snapshot_changes(self):
        self.b.snapshot.return_value={'changed':True}
        with patch.object(M,'ospf_objects',return_value=(self.m,self.pf,self.b)):
            with self.assertRaisesRegex(ValueError,'OSPF_BASELINE_CHANGED'):
                M.ospf_cycle(self.expected)
        self.trial.request.assert_not_called()

    def test_reject_unverified_restore_source(self):
        self.trial.load.return_value={'status':'VERIFIED','final_observation':self.expected,'events':[{'state':'VERIFIED','source':'OTHER'}]}
        with patch.object(M,'ospf_objects',return_value=(self.m,self.pf,self.b)):
            with self.assertRaisesRegex(ValueError,'OSPF_RESTORE_UNVERIFIED'):
                M.ospf_cycle(self.expected)


class SdnNamespaceTests(unittest.TestCase):
    """Los extremos de cliente se llaman eth0 tras el despliegue SDN."""
    # Simulamos el inventario OVS y sus extremos para contrastar la identidad del puerto y del controlador esperados.
    def test_sdn_identity_uses_final_peer_name(self):
        answers = {
            ('get','Bridge','br-s05-sdn','external_ids:netlab360-owner'): 'NETLAB360_S05_SDN_V1',
            ('list-ports','br-s05-sdn'): 'sdna0\nsdnb0\nsdnc0',
            ('get','Interface','sdna0','ofport'): '1',
            ('get','Bridge','br-s05-sdn','controller'): '[12345678-1234-1234-1234-123456789abc]',
            ('get','Controller','12345678-1234-1234-1234-123456789abc','target'): 'tcp:127.0.0.1:16653',
            ('get','Bridge','br-s05-sdn','_uuid'): 'bridge-id',
            ('get','Interface','sdna0','_uuid'): 'interface-id',
        }
        host = {'kind':'veth','ifindex':10,'link_index':20}
        peer = {'kind':'veth','ifindex':20,'link_index':10}
        with patch.object(M,'ovs',side_effect=lambda *a:answers[a]), \
             patch.object(M,'output',return_value='a'*64+' NETLAB360_S05_SDN_V1'), \
             patch.object(M,'link_identity',side_effect=[(host,True),(peer,True)]) as links:
            identity, up = M.resource_identity('SDN_PORT')
        self.assertTrue(up)
        self.assertEqual(identity['peer'],peer)
        self.assertEqual([c.args for c in links.call_args_list],[(None,'sdna0'),(M.SDN_NS,'eth0')])

    # Verificamos identidad de interfaces y el contraste ICMP permitido y aislado del dominio SDN.
    def test_sdn_observation_uses_eth0_in_three_namespaces(self):
        import json
        identity = {'controller_uuid':'controller-id'}
        def addr(*args):
            ns = args[2]
            self.assertEqual(args,('/usr/sbin/ip','-n',ns,'-j','-4','addr','show','dev','eth0'))
            site = ns[-1]
            return json.dumps([{'addr_info':[{'local':'198.18.41.'+str({'a':11,'b':12,'c':13}[site]),'prefixlen':24}]}])
        for up in (True,False):
            with patch.object(M,'resource_identity',return_value=(identity,up)), \
                 patch.object(M,'ovs',return_value='true'), \
                 patch.object(M,'link_identity',return_value=({},True)) as links, \
                 patch.object(M,'output',side_effect=addr), patch.object(M,'ping') as ping:
                self.assertEqual(M.observe_resource('SDN_PORT',up),identity)
            self.assertEqual([c.args for c in links.call_args_list],[(f'nl360-s05-sdn-{site}','eth0') for site in 'abc'])
            self.assertEqual([c.args for c in ping.call_args_list],[(M.SDN_NS,'198.18.41.12',up),('nl360-s05-sdn-b','198.18.41.13',False)])


class ReconciliationTests(unittest.TestCase):
    """Reconciliación de fallos sin aceptación ni reejecución del estímulo."""
    setUp = AdminTests.setUp
    reopen = AdminTests.reopen
    prepare = AdminTests.prepare
    def failed(self):
        rid=self.prepare()
        self.backend.error=M.ControllerFailure('s07-wan-trial.py','start',3,'RESOURCE_BUSY')
        with self.assertRaises(M.ControllerFailure):
            self.j.execute(rid,lambda _:True)
        self.backend.reconciliation_snapshot=lambda:self.backend.snapshot('WAN_PRIMARY')
        return rid

    def test_reconcile_failed_baseline(self):
        rid=self.failed(); before=self.j.load(rid)
        result=self.j.reconcile_wan(rid,lambda p:p=='RECONCILIAR '+rid+' '+before['digest'])
        self.assertEqual(result['state'],'FAILED_BASELINE_VERIFIED')
        self.assertEqual(result['events'][:-1],before['events'])
        self.assertEqual(result['binding'],before['binding'])
        self.assertFalse(result['reconciliation']['cycle_accepted'])
        self.assertNotIn('outcome',result)
        self.assertEqual(self.backend.calls,1)
        self.j.prepare('HQ_LATENCY')

    def test_reconcile_requires_confirmation(self):
        rid=self.failed()
        with self.assertRaisesRegex(ValueError,'RECONCILIATION_DENIED'):
            self.j.reconcile_wan(rid,lambda _:False)
        self.assertEqual(self.j.load(rid)['state'],'REVIEW_REQUIRED')

    def test_reconcile_rejects_changed_identity(self):
        rid=self.failed(); self.backend.identity='changed'
        with self.assertRaisesRegex(ValueError,'RECONCILIATION_BASELINE_CHANGED'):
            self.j.reconcile_wan(rid,lambda _:True)
        self.assertEqual(self.j.load(rid)['state'],'REVIEW_REQUIRED')

    def test_reconcile_rechecks_after_confirmation(self):
        rid=self.failed()
        def confirm(_):
            self.backend.identity='changed'; return True
        with self.assertRaisesRegex(ValueError,'RECONCILIATION_BASELINE_CHANGED'):
            self.j.reconcile_wan(rid,confirm)

    def test_reconcile_expiration(self):
        rid=self.failed()
        def confirm(_):
            self.tick+=M.TTL; return True
        with self.assertRaisesRegex(ValueError,'RECONCILIATION_EXPIRED'):
            self.j.reconcile_wan(rid,confirm)

    def test_reconcile_boot_change(self):
        rid=self.failed(); self.boot='new'
        with self.assertRaisesRegex(ValueError,'RECONCILIATION_BOOT_CHANGED'):
            self.j.reconcile_wan(rid,lambda _:True)

    def test_reconcile_cannot_replay(self):
        rid=self.failed(); self.j.reconcile_wan(rid,lambda _:True)
        with self.assertRaisesRegex(ValueError,'NOT_PENDING'):
            self.j.execute(rid,lambda _:True)
        with self.assertRaisesRegex(ValueError,'RECONCILIATION_DENIED'):
            self.j.reconcile_wan(rid,lambda _:True)

    def test_reconcile_persists_failure_detail(self):
        rid=self.failed(); self.assertEqual(self.j.load(rid)['failure']['reason'],'RESOURCE_BUSY')

    def test_reconcile_pending_denied(self):
        rid=self.prepare()
        with self.assertRaisesRegex(ValueError,'RECONCILIATION_DENIED'):
            self.j.reconcile_wan(rid,lambda _:True)

# Contrastamos la conservación del motivo estructurado del controlador y el rechazo de una conciliación con watchdog activo.
class ControllerDiagnosisTests(unittest.TestCase):
    def test_structured_reason_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            import hashlib
            p=Path(tmp)/'s07-wan-trial.py'; p.write_text('fixture')
            with patch.object(M,'trusted',return_value=p), patch.dict(M.HASHES,{p.name:hashlib.sha256(p.read_bytes()).hexdigest()}), patch.object(subprocess,'run',return_value=subprocess.CompletedProcess([],3,'{"ok":false,"reason":"RESOURCE_BUSY"}','')):
                with self.assertRaisesRegex(M.ControllerFailure,'RESOURCE_BUSY'):
                    M.RealBackend().wan('start')

    def test_reconciliation_active_watchdog_denied(self):
        b=M.RealBackend()
        with patch.object(subprocess,'run',return_value=subprocess.CompletedProcess([],0,'netlab360-s07-wan-rescue-'+'a'*32+'.service loaded active running\n','')), patch.object(b,'snapshot') as snap:
            with self.assertRaisesRegex(ValueError,'RECONCILIATION_WATCHDOG_ACTIVE'):
                b.reconciliation_snapshot()
            snap.assert_not_called()


class ExplicitRootAuthorizationTests(unittest.TestCase):
    """Probamos el enlace exacto de la autorización CLI sin entrada interactiva."""
    setUp = AdminTests.setUp
    reopen = AdminTests.reopen
    prepare = AdminTests.prepare

    def test_explicit_execution(self):
        rid=self.prepare(); d=self.j.load(rid)['digest']
        result=self.j.execute(rid,M.bound_confirmation('APROBAR',rid,d))
        self.assertEqual(result['state'],'VERIFIED')
        self.assertEqual(self.backend.calls,1)

    def test_wrong_digest_denied(self):
        rid=self.prepare(); d=self.j.load(rid)['digest']; wrong=('a' if d[0]!='a' else 'b')+d[1:]
        with self.assertRaisesRegex(ValueError,'APPROVAL_DENIED'):
            self.j.execute(rid,M.bound_confirmation('APROBAR',rid,wrong))
        self.assertEqual(self.backend.calls,0)

    def test_wrong_operation_denied(self):
        rid=self.prepare(); d=self.j.load(rid)['digest']
        with self.assertRaisesRegex(ValueError,'APPROVAL_DENIED'):
            self.j.execute(rid,M.bound_confirmation('RECONCILIAR',rid,d))
        self.assertEqual(self.backend.calls,0)

    def test_explicit_authorization_not_valid_after_expiry(self):
        rid=self.prepare(); d=self.j.load(rid)['digest']; self.tick+=M.TTL
        with self.assertRaisesRegex(ValueError,'EXPIRED'):
            self.j.execute(rid,M.bound_confirmation('APROBAR',rid,d))
        self.assertEqual(self.backend.calls,0)

    def test_explicit_reconciliation(self):
        rid=self.prepare(); self.backend.error=ValueError('RESOURCE_BUSY')
        with self.assertRaises(ValueError):
            self.j.execute(rid,lambda _:True)
        self.backend.reconciliation_snapshot=lambda:self.backend.snapshot('WAN_PRIMARY')
        result=self.j.reconcile_wan(rid,M.bound_confirmation('RECONCILIAR',rid,self.j.load(rid)['digest']))
        self.assertEqual(result['state'],'FAILED_BASELINE_VERIFIED')
        self.assertFalse(result['reconciliation']['cycle_accepted'])
        self.assertEqual(self.backend.calls,1)


# Comprobamos plazos, reintentos acotados y rechazo de resultados ICMP inconsistentes.
class SdnProbeRecoveryTests(unittest.TestCase):
    def probe(self,rc,summary,allowed):
        with patch.object(M,'fixed_run',return_value=subprocess.CompletedProcess([],rc,summary,'')) as call:
            M.ping('nl360-s05-sdn-b','198.18.41.13',allowed)
            self.assertIn('-w',call.call_args.args)
            self.assertEqual(call.call_args.kwargs['timeout'],15)

    def test_denied_three_transmitted(self):
        self.probe(1,'3 packets transmitted, 0 received, +3 errors, 100% packet loss',False)

    def test_allowed_two_replies(self):
        self.probe(0,'2 packets transmitted, 2 received, 0% packet loss',True)

    def test_partial_not_allowed(self):
        with self.assertRaisesRegex(ValueError,'ICMP_COUNT_MISMATCH'):
            self.probe(1,'1 packets transmitted, 1 received, 0% packet loss',True)

    def test_timeout_not_isolation(self):
        with patch.object(M,'fixed_run',side_effect=subprocess.TimeoutExpired('ping',15)) as call:
            with self.assertRaises(subprocess.TimeoutExpired):
                M.ping('nl360-s05-sdn-b','198.18.41.13',False)
            self.assertEqual(call.call_count,2)

    def test_incomplete_then_valid(self):
        with patch.object(M,'fixed_run',side_effect=[subprocess.CompletedProcess([],1,'1 packets transmitted, 1 received',''),subprocess.CompletedProcess([],0,'2 packets transmitted, 2 received','')]):
            M.ping('nl360-s05-sdn-a','198.18.41.12',True)

    def test_denied_positive_never_retried(self):
        with patch.object(M,'fixed_run',return_value=subprocess.CompletedProcess([],0,'2 packets transmitted, 2 received','')) as call:
            with self.assertRaisesRegex(ValueError,'ICMP_COUNT_MISMATCH'):
                M.ping('nl360-s05-sdn-b','198.18.41.13',False)
            self.assertEqual(call.call_count,1)

    def evidence(self):
        states=['PREPARED','ARMED','APPLYING','FAULT_OBSERVED','RESTORING','RESTORED','VERIFIED']
        row={'binding':{'action':'SDN_PORT','boot':'b','baseline':{'resource_identity':'fixed'}},'events':[{'tick':0},{'tick':10},{'tick':30}]}
        r={'binding':{'id':'a'*32,'action':'SDN_PORT','identity':'fixed','boot':'b'},'state':'VERIFIED',
           'events':[{'state':state,'boot':'b','tick':11+i} for i,state in enumerate(states)]}
        return row,r

    def test_matching_resource(self):
        row,r=self.evidence(); M.validate_sdn_recovery(row,r,'a'*32)

    def test_wrong_resource_identity(self):
        row,r=self.evidence(); r['binding']['identity']='replaced'
        with self.assertRaisesRegex(ValueError,'RECONCILIATION_RESOURCE_MISMATCH'): M.validate_sdn_recovery(row,r,'a'*32)

    def test_outside_execution_interval(self):
        row,r=self.evidence(); row['events'][2]['tick']=12
        with self.assertRaisesRegex(ValueError,'RECONCILIATION_RESOURCE_INTERVAL'): M.validate_sdn_recovery(row,r,'a'*32)

    def test_missing_fault_observation(self):
        row,r=self.evidence(); r['events'].pop(3)
        with self.assertRaisesRegex(ValueError,'RECONCILIATION_RESOURCE_UNVERIFIED'): M.validate_sdn_recovery(row,r,'a'*32)


# Verificamos la reconciliación de un resultado incierto sin repetir una actuación ni borrar sus eventos originales.
class SdnReconciliationTests(unittest.TestCase):
    setUp=AdminTests.setUp
    reopen=AdminTests.reopen
    prepare=AdminTests.prepare
    def failed(self):
        rid=self.prepare('SDN_PORT'); self.backend.error=subprocess.TimeoutExpired('ping',6)
        with self.assertRaises(subprocess.TimeoutExpired): self.j.execute(rid,lambda _:True)
        self.backend.sdn_reconciliation_snapshot=lambda row,key:{'baseline':self.backend.snapshot('SDN_PORT'),'resource_digest':'d'}
        return rid

    def test_sdn_reconciles_without_acceptance(self):
        rid=self.failed(); before=self.j.load(rid)
        row=self.j.reconcile_sdn(rid,'a'*32,M.bound_confirmation('RECONCILIAR',rid,before['digest']))
        self.assertEqual(row['state'],'FAILED_BASELINE_VERIFIED')
        self.assertEqual(row['events'][:-1],before['events'])
        self.assertFalse(row['reconciliation']['cycle_accepted']); self.assertTrue(row['reconciliation']['stimulus_verified'])
        self.assertEqual(self.backend.calls,1)
        with self.assertRaisesRegex(ValueError,'NOT_PENDING'): self.j.execute(rid,lambda _:True)

    def test_sdn_reconcile_rejects_changed_baseline(self):
        rid=self.failed(); self.backend.identity='changed'
        with self.assertRaisesRegex(ValueError,'RECONCILIATION_BASELINE_CHANGED'): self.j.reconcile_sdn(rid,'a'*32,lambda _:True)
        self.assertEqual(self.j.load(rid)['state'],'REVIEW_REQUIRED')
