"""Contrato de propuesta, consumo y enlace; ninguna prueba actúa sobre red."""
import importlib
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock

ROOT=Path(__file__).resolve().parents[1]
PACKAGE=ROOT/'servicios/consola-s08/api'
if not PACKAGE.exists(): PACKAGE=ROOT/'api'
NAME='netlab360_s08_rfc_supervised_test'
spec=importlib.util.spec_from_file_location(NAME,PACKAGE/'__init__.py',submodule_search_locations=[str(PACKAGE)])
mod=importlib.util.module_from_spec(spec);sys.modules[NAME]=mod;spec.loader.exec_module(mod)
S=importlib.import_module(NAME+'.rfc_supervised_store')
A=importlib.import_module(NAME+'.rfc_supervised_admin')


# Comprobamos idempotencia, TTL, aislamiento por sesión y consumo único, incluido el retorno incierto sin replay.
class SupervisedTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.tick=1000;self.store=S.SupervisedStore(Path(self.temp.name),997,clock=lambda:self.tick,boot='boot')
        self.owner={'actor':'operator','session':'a'*64};self.rid='1'*32
    def ask(self,op='request',**kw):
        fields=dict(self.owner,op='supervised_'+op)
        if op!='list':fields['id']=self.rid
        if op=='request':fields['action']='SDN_PORT'
        fields.update(kw);return self.store.dispatch(997,fields)
    def proposal(self):
        r=self.ask();self.assertTrue(r['ok']);return r['request']
    def test_request_is_inert(self):
        r=self.ask();self.assertTrue(r['ok']);self.assertEqual(r['request']['state'],'PENDING');self.assertNotIn('session',r['request']);self.assertFalse(r['execution_enabled']);self.assertFalse(r['network_mutations_authorized'])
    def test_exact_idempotency(self):
        self.assertEqual(self.ask(),self.ask());self.assertEqual(self.ask(action='WAN_PRIMARY')['reason'],'ID_CONFLICT')
    def test_busy(self):
        self.proposal();self.assertEqual(self.ask(id='2'*32)['reason'],'REQUEST_BUSY')
    def test_owner_session_isolation(self):
        self.proposal();self.assertEqual(self.ask('get',session='b'*64)['reason'],'NOT_FOUND');self.assertEqual(self.ask('list',session='b'*64)['requests'],[]);self.assertEqual(self.ask('cancel',actor='another')['reason'],'NOT_FOUND')
    def test_arbitrary_rejected(self):
        for msg in ({'target':'ens33'},{'action':'ens33'},{'command':'id'},{'approved':True},{'session':'invalid'}):self.assertFalse(self.ask(**msg)['ok'])
    def test_socket_approval_denied(self):
        self.assertFalse(self.store.dispatch(0,dict(self.owner,op='supervised_request',id=self.rid,action='SDN_PORT'))['ok']);self.assertFalse(self.ask('approve')['ok']);self.assertFalse(self.store.dispatch(985,dict(self.owner,op='supervised_list'))['ok'])
    def test_cancel_and_replay(self):
        r=self.proposal();self.assertEqual(self.ask('cancel')['request']['state'],'CANCELLED');self.assertEqual(self.ask('cancel')['reason'],'NOT_PENDING')
        with self.assertRaisesRegex(ValueError,'NOT_PENDING'):self.store.claim(self.rid,r['digest'],lambda *_:True)
    def test_ttl(self):
        r=self.proposal();self.tick+=S.TTL_NS
        with self.assertRaisesRegex(ValueError,'EXPIRED'):self.store.claim(self.rid,r['digest'],lambda *_:True)
        self.assertEqual(self.ask('get')['request']['state'],'EXPIRED')
    def test_boot(self):
        self.proposal();self.store.boot='new';self.assertEqual(self.ask('get')['request']['state'],'EXPIRED')
    def test_wrong_digest(self):
        self.proposal()
        with self.assertRaisesRegex(ValueError,'DIGEST_MISMATCH'):self.store.claim(self.rid,'b'*64,lambda *_:True)
    def test_revoked_session(self):
        r=self.proposal()
        with self.assertRaisesRegex(ValueError,'SESSION_REVOKED'):self.store.claim(self.rid,r['digest'],lambda *_:False)
        self.assertEqual(self.ask('get')['request']['state'],'PENDING')
    def test_consume_before_call(self):
        r=self.proposal();self.store.claim(self.rid,r['digest'],lambda *_:True)
        self.assertEqual(self.ask('get')['request']['state'],'CLAIMED')
        with self.assertRaisesRegex(ValueError,'NOT_PENDING'):self.store.claim(self.rid,r['digest'],lambda *_:True)
    def test_uncertain_blocks_other(self):
        r=self.proposal();self.store.claim(self.rid,r['digest'],lambda *_:True);self.store.finish(self.rid,'REVIEW_REQUIRED','ADMIN_UNCONFIRMED')
        r2=self.ask(id='2'*32)['request']
        with self.assertRaisesRegex(ValueError,'UNRESOLVED_SUPERVISED'):self.store.claim(r2['id'],r2['digest'],lambda *_:True)
    def test_restore_persistence(self):
        r=self.proposal();other=S.SupervisedStore(Path(self.temp.name),997,clock=lambda:self.tick,boot='boot');self.assertEqual(other.local_list(),[r])
    def test_audit(self):
        r=self.proposal();self.store.claim(self.rid,r['digest'],lambda *_:True);self.store.link(self.rid,'2'*32,'b'*64);self.store.finish(self.rid,'VERIFIED','ADMIN_BASELINE_RESTORED')
        with self.store.connect() as db:self.assertEqual([tuple(x) for x in db.execute('SELECT event,uid FROM audit ORDER BY seq')],[('PENDING',997),('CLAIMED',0),('LINKED',0),('VERIFIED',0)])
    def controller(self):
        b={'id':'2'*32,'action':'SDN_PORT'}; d='b'*64
        def call(*args):
            if args[0]=='prepare':self.assertEqual(self.ask('get')['request']['state'],'CLAIMED');return dict(binding=b,digest=d,state='PENDING')
            if args[0]=='execute':self.assertEqual(self.ask('get')['request']['state'],'LINKED');return dict(binding=b,digest=d,state='VERIFIED',outcome={'restored':True,'stimulus_observed':True})
            if args[0]=='cancel':return dict(state='CANCELLED')
            raise AssertionError(args)
        return Mock(side_effect=call)
    def test_linked_execution(self):
        r=self.proposal();c=self.controller();out=A.execute(self.store,self.rid,r['digest'],lambda *_:True,c);self.assertEqual(out['state'],'VERIFIED');self.assertEqual(out['admin_id'],'2'*32);self.assertEqual(c.call_count,2)
    def test_revoked_after_prepare(self):
        r=self.proposal();c=self.controller();v=Mock(side_effect=[True,False]);out=A.execute(self.store,self.rid,r['digest'],v,c);self.assertEqual(out['state'],'FAILED_NO_STIMULUS');self.assertEqual(c.call_args.args[0],'cancel')
    def test_failed_controller_does_not_replay(self):
        r=self.proposal();c=Mock(side_effect=TimeoutError())
        with self.assertRaises(TimeoutError):A.execute(self.store,self.rid,r['digest'],lambda *_:True,c)
        self.assertEqual(self.ask('get')['request']['state'],'REVIEW_REQUIRED');self.assertEqual(c.call_count,1)
    def test_no_false_success(self):
        r=self.proposal();c=Mock(side_effect=[dict(binding={'id':'2'*32,'action':'SDN_PORT'},digest='b'*64,state='PENDING'),dict(binding={'id':'2'*32,'action':'SDN_PORT'},digest='b'*64,state='VERIFIED',outcome={'restored':False,'stimulus_observed':True})])
        with self.assertRaisesRegex(ValueError,'ADMIN_OUTCOME_UNCONFIRMED'):A.execute(self.store,self.rid,r['digest'],lambda *_:True,c)
        self.assertEqual(self.ask('get')['request']['state'],'REVIEW_REQUIRED')
    def test_reconcile_linked_without_replay(self):
        r=self.proposal();self.store.claim(self.rid,r['digest'],lambda *_:True);self.store.link(self.rid,'2'*32,'b'*64);self.store.finish(self.rid,'REVIEW_REQUIRED','ADMIN_UNCONFIRMED')
        admin=dict(binding={'id':'2'*32,'action':'SDN_PORT'},digest='b'*64,state='VERIFIED',outcome={'restored':True,'stimulus_observed':True})
        read=Mock(return_value=admin);out=self.store.reconcile_linked(self.rid,r['digest'],read);self.assertEqual(out['state'],'VERIFIED');read.assert_called_once_with('2'*32)
    def test_reconcile_denies_pending_admin(self):
        r=self.proposal();self.store.claim(self.rid,r['digest'],lambda *_:True);self.store.link(self.rid,'2'*32,'b'*64)
        admin=dict(binding={'id':'2'*32,'action':'SDN_PORT'},digest='b'*64,state='PENDING')
        with self.assertRaisesRegex(ValueError,'ADMIN_UNRESOLVED'):self.store.reconcile_linked(self.rid,r['digest'],lambda _:admin)
    def test_reconcile_cannot_accept_failure(self):
        r=self.proposal();self.store.claim(self.rid,r['digest'],lambda *_:True);self.store.link(self.rid,'2'*32,'b'*64)
        admin=dict(binding={'id':'2'*32,'action':'SDN_PORT'},digest='b'*64,state='FAILED_BASELINE_VERIFIED',reconciliation={'baseline_verified':True,'cycle_accepted':False})
        self.assertEqual(self.store.reconcile_linked(self.rid,r['digest'],lambda _:admin)['state'],'FAILED_BASELINE_VERIFIED')
    def test_mux_legacy_unchanged(self):
        noop=Mock(uid=997);m=S.Multiplex(noop,self.store);self.assertIs(m.dispatch(0,{'op':'approve_noop'}),noop.dispatch.return_value);self.assertTrue(m.dispatch(997,dict(self.owner,op='supervised_list'))['ok'])


if __name__=='__main__': unittest.main()
