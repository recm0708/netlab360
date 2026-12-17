"""Pruebas aisladas de aprobación web; no se usa Docker, sudo ni red."""
import contextlib
import hashlib
import json
import subprocess
import importlib
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT/'servicios/consola-s08/api'
if not PACKAGE.exists():
    PACKAGE = ROOT/'api'
NAME = 'netlab360_s08_rfc_web_approval_test'
spec = importlib.util.spec_from_file_location(NAME, PACKAGE/'__init__.py',
                                              submodule_search_locations=[str(PACKAGE)])
mod = importlib.util.module_from_spec(spec)
sys.modules[NAME] = mod
spec.loader.exec_module(mod)
S = importlib.import_module(NAME+'.rfc_supervised_store')
W = importlib.import_module(NAME+'.rfc_web_approval')
I = importlib.import_module(NAME+'.rfc_web_identity')


class WebApprovalTests(unittest.TestCase):
    """Validamos la autorización supervisada y la coordinación del controlador mediante recursos sintéticos."""
    def setUp(self):
        """Preparamos una solicitud temporal y dobles de prueba sin intervenir recursos reales."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tick = 100
        self.store = S.SupervisedStore(tmp.name, 997, clock=lambda: self.tick, boot='test')
        self.owner = {'actor': 'operator', 'session': 'a'*64}
        self.rid = '1'*32
        self.row = self.store.dispatch(997, dict(self.owner, op='supervised_request',
                                                   id=self.rid, action='SDN_PORT'))['request']
        self.proof = dict(id=self.rid, digest=self.row['digest'], token='A'*43,
                          csrf='B'*43, password='fixture-password', code='123456')
        self.master = Mock(return_value=True)
        self.requester = Mock(return_value=True)
        self.binding = {'id': '2'*32, 'action': 'SDN_PORT'}
        self.controller = Mock(side_effect=self.fake)
        self.locked = False

    @contextlib.contextmanager
    def exclusive(self):
        self.assertFalse(self.locked)
        self.locked = True
        try:
            yield 17
        finally:
            self.locked = False

    def fake(self, op, *args, coordination_fd):
        """Simulamos el controlador y comprobamos la exclusión y las transiciones de la solicitud."""
        self.assertTrue(self.locked)
        self.assertEqual(coordination_fd, 17)
        if op == 'prepare':
            self.assertEqual(self.state(), 'CLAIMED')
            self.assertEqual(args, ('SDN_PORT',))
            return dict(binding=self.binding, digest='b'*64, state='PENDING')
        if op == 'execute':
            self.assertEqual(self.state(), 'LINKED')
            self.assertEqual(args, ('2'*32, '--digest', 'b'*64))
            return dict(binding=self.binding, digest='b'*64, state='VERIFIED',
                        outcome={'restored': True, 'stimulus_observed': True})
        if op == 'cancel':
            return {'state': 'CANCELLED'}
        self.fail(op)

    def state(self):
        return self.store.local_list()[0]['state']

    def approve(self):
        return W.approve(self.store, self.proof, verify_master=self.master,
                         verify_requester=self.requester, controller=self.controller,
                         exclusive=self.exclusive)

    def test_valid_approval(self):
        self.assertEqual(self.approve()['state'], 'VERIFIED')
        self.assertEqual(self.controller.call_count, 2)
        self.assertEqual(self.master.call_count, 3)
        self.master.assert_any_call(self.proof, True)
        for call in self.master.call_args_list[1:]:
            self.assertNotIn('password', call.args[0])
            self.assertNotIn('code', call.args[0])
        self.requester.assert_called_with('operator', 'a'*64)

    def test_unsupported_action_preserves_pending(self):
        """Rechazamos un escenario no implementado sin consumir la propuesta."""
        # Liberamos la propuesta sintética inicial sin modificar el límite por sesión.
        cancelled = self.store.dispatch(
            997, dict(self.owner, op="supervised_cancel", id=self.rid)
        )
        self.assertTrue(cancelled["ok"], cancelled)
        self.assertEqual(cancelled["request"]["state"], "CANCELLED")

        rid = "9" * 32
        created = self.store.dispatch(
            997, dict(self.owner, op="supervised_request",
                      id=rid, action="MULTISITE_ISOLATE")
        )
        self.assertTrue(created["ok"], created)
        row = created["request"]

        proof = dict(self.proof, id=rid, digest=row["digest"])

        with patch.object(W, "EXECUTABLE_ACTIONS", W.EXECUTABLE_ACTIONS - {"MULTISITE_ISOLATE"}), \
                self.assertRaisesRegex(ValueError, "ACTION_NOT_IMPLEMENTED"):
            W.approve(
                self.store, proof, verify_master=self.master,
                verify_requester=self.requester,
                controller=self.controller, exclusive=self.exclusive,
            )

        current = self.store.dispatch(
            997, dict(self.owner, op="supervised_get", id=rid)
        )["request"]

        self.assertEqual(current["state"], "PENDING")
        self.assertEqual(current["digest"], row["digest"])
        self.controller.assert_not_called()
        self.requester.assert_not_called()

    def test_restricted_catalog(self):
        """Contrastamos el alcance de la web con el catálogo fijo y el controlador."""
        from runpy import run_path
        contract = importlib.import_module(NAME + '.rfc_contract')
        installed = run_path(str(ROOT / 'scripts/s08/rfc_admin.py'))
        self.assertEqual(len(W.EXECUTABLE_ACTIONS), 42)
        self.assertEqual(W.EXECUTABLE_ACTIONS, set(installed['ACTIONS']))
        self.assertEqual(W.EXECUTABLE_ACTIONS,
                         {row['action'] for row in contract.supervised_catalog()})

    def test_master_queue_read_only_and_expiry(self):
        """La cola transversal no altera solicitudes ni expone comprobantes de sesión."""
        trace = importlib.import_module(NAME+'.rfc_trace')
        before = self.store.local_list()
        self.store.audit_verify = Mock(return_value=False)
        msg = dict(self.owner, op='supervised_audit', scope='approval', offset=0)
        self.assertFalse(self.store.dispatch(997, msg)['ok'])
        self.store.audit_verify.return_value = True
        result = self.store.dispatch(997, msg)
        view = trace.projection(result, 'approval', 0)
        self.assertEqual(view['records'][0]['digest'], self.row['digest'])
        self.assertNotIn('session', view['records'][0])
        self.assertEqual(self.store.local_list(), before)
        self.tick += S.TTL_NS
        self.assertEqual(trace.read(self.store, 'approval', 0)['records'], [])
        self.assertEqual(trace.read(self.store, 'full', 0)['records'][0]['state'], 'PENDING')

    def test_master_denied(self):
        self.master.return_value = False
        with self.assertRaisesRegex(ValueError, 'APPROVAL_DENIED'):
            self.approve()
        self.controller.assert_not_called()
        self.assertEqual(self.state(), 'PENDING')

    def test_requester_revoked(self):
        self.requester.return_value = False
        with self.assertRaisesRegex(ValueError, 'SESSION_REVOKED'):
            self.approve()
        self.controller.assert_not_called()

    def test_master_revoked_after_prepare(self):
        self.master.side_effect = [True, True, False]
        self.assertEqual(self.approve()['state'], 'FAILED_NO_STIMULUS')
        self.assertEqual(self.controller.call_args.args[0], 'cancel')

    def test_expired(self):
        self.tick += S.TTL_NS
        with self.assertRaisesRegex(ValueError, 'EXPIRED'):
            self.approve()
        self.controller.assert_not_called()

    def test_wrong_digest(self):
        self.proof['digest'] = 'f'*64
        with self.assertRaisesRegex(ValueError, 'DIGEST_MISMATCH'):
            self.approve()
        self.controller.assert_not_called()

    def test_no_extra_fields(self):
        self.proof['action'] = 'ens33'
        with self.assertRaisesRegex(ValueError, 'INVALID_APPROVAL'):
            self.approve()
        self.master.assert_not_called()
        self.controller.assert_not_called()

    def test_click_replay(self):
        self.approve()
        with self.assertRaisesRegex(ValueError, 'NOT_PENDING'):
            self.approve()
        self.assertEqual(self.controller.call_count, 2)

    def test_timeout_no_retry(self):
        self.controller.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.approve()
        self.assertEqual(self.state(), 'REVIEW_REQUIRED')
        self.controller.assert_called_once()

    def test_unverified_restore(self):
        self.controller.side_effect = [
            dict(binding=self.binding, digest='b'*64, state='PENDING'),
            dict(binding=self.binding, digest='b'*64, state='VERIFIED',
                 outcome={'restored': False, 'stimulus_observed': True})]
        with self.assertRaisesRegex(ValueError, 'ADMIN_OUTCOME_UNCONFIRMED'):
            self.approve()
        self.assertEqual(self.state(), 'REVIEW_REQUIRED')


class IdentityContractTests(unittest.TestCase):
    """Comprobamos los requisitos de identidad, alcance, MFA y auditoría de la autorización."""
    def setUp(self):
        """Construimos una identidad MASTER sintética y una prueba de autorización vinculada."""
        self.actor = dict(username='master-test', role='MASTER', scope='FULL', mfa_verified=True)
        self.proof = dict(id='1'*32, digest='a'*64, token='A'*43, csrf='B'*43,
                          password='fixture-password', code='123456')

    def test_read_only_checks_role_scope_factor(self):
        for role in ('ADMIN', 'OPERATOR', 'AUDITOR', 'SUPPORT', 'VIEWER', 'MASTER'):
            for scope in ('FULL', 'RECOVERY_REQUIRED', 'PASSWORD_CHANGE_REQUIRED'):
                for factor in (False, True):
                    actor = dict(self.actor, role=role, scope=scope, mfa_verified=factor)
                    with patch.object(I.sessions, 'resolve', return_value=actor):
                        proof = {k: self.proof[k] for k in ('id', 'digest', 'token', 'csrf')}
                        self.assertIs(I.verify('/not-used', proof, False),
                                      role == 'MASTER' and scope == 'FULL' and factor)

    def test_credential_check_and_bound_audit(self):
        """Verificamos la reautenticación y la auditoría vinculada sin registrar credenciales ni factores."""
        db = Mock()
        with patch.object(I.mfa, 'transaction', return_value=contextlib.nullcontext(db)), \
             patch.object(I.sessions, 'authorized', return_value=self.actor) as auth, \
             patch.object(I.accounts, '_reauth', return_value='MASTER') as reauth, \
             patch.object(I.custody, 'load_key', return_value=b'K'*32):
            self.assertTrue(I.verify('/not-used', self.proof, True))
            auth.assert_called_once_with(db, self.proof['token'], 'rfcs:audit',
                                         csrf=self.proof['csrf'], require_csrf=True)
            reauth.assert_called_once_with(db, 'master-test', self.proof['password'],
                                            self.proof['code'], b'K'*32, 'rfcs:audit')
            audit = db.execute.call_args.args[1]
            self.assertEqual(audit[0], 'RFC_WEB_APPROVAL_AUTHENTICATED')
            self.assertIn(self.proof['id'], audit[2])
            self.assertNotIn(self.proof['password'], audit[2])
            self.assertNotIn(self.proof['token'], audit[2])
            self.assertNotIn(self.proof['code'], audit[2])

    def test_invalid_factor_no_audit(self):
        db = Mock()
        with patch.object(I.mfa, 'transaction', return_value=contextlib.nullcontext(db)), \
             patch.object(I.sessions, 'authorized', return_value=self.actor), \
             patch.object(I.accounts, '_reauth', return_value=None), \
             patch.object(I.custody, 'load_key', return_value=b'K'*32):
            self.assertFalse(I.verify('/not-used', self.proof, True))
            db.execute.assert_not_called()


class RealFactorTests(unittest.TestCase):
    """Comprobar la base sintética, contraseña real, MFA y revocación sin mocks de factores."""
    def setUp(self):
        """Inicializamos una persistencia temporal con contraseña y TOTP sintéticos para verificar factores reales."""
        if os.geteuid() == 0:
            self.skipTest("La persistencia de identidad exige usuario sin privilegios")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)/'estado'
        storage = importlib.import_module(NAME+'.storage')
        self.totp = importlib.import_module(NAME+'.identity_totp')
        storage.initialize(self.directory)
        storage.migrate(self.directory)
        storage.migrate_v3(self.directory)
        I.persistence.migrate_v4(self.directory)
        self.clock = patch.object(I.mfa, '_now', return_value=3000)
        self.now = self.clock.start()
        self.addCleanup(self.clock.stop)
        self.key = I.custody.initialize_key(self.directory)
        self.password = 'synthetic password only'
        self.seed = I.mfa.bootstrap_master(self.directory, 'test-master', self.password, self.key)
        self.assertTrue(I.mfa.confirm_master(self.directory, 'test-master', self.password,
                                             self.totp.code_for(self.seed, 100), self.key))
        self.now.return_value = 3030
        grant = I.sessions.login(self.directory, 'test-master', self.password,
                                 self.totp.code_for(self.seed, 101), self.key)
        self.assertIsNotNone(grant)
        self.now.return_value = 3060
        self.proof = dict(id='1'*32, digest='a'*64, token=grant['token'],
                          csrf=grant['csrf_token'], password=self.password,
                          code=self.totp.code_for(self.seed, 102))

    def test_fresh_totp_consumed_once_and_logout(self):
        self.assertTrue(I.verify(self.directory, self.proof, True))
        self.assertFalse(I.verify(self.directory, self.proof, True))
        live = {k: self.proof[k] for k in ('id', 'digest', 'token', 'csrf')}
        self.assertTrue(I.verify(self.directory, live, False))
        self.assertTrue(I.sessions.logout(self.directory, self.proof['token'], self.proof['csrf']))
        self.assertFalse(I.verify(self.directory, live, False))

    def test_approval_scope_only_master(self):
        """Ejercitamos la política SQL del verificador con una sesión MFA real y revocación."""
        protected = importlib.import_module(NAME+'.rfc_supervised_admin')
        code = protected.CHECK_TRACE.replace(
            "Path('/var/lib/netlab360-s08-console/estado/consola.sqlite3')",
            'Path('+repr(str(self.directory/'consola.sqlite3'))+')'
        ).replace('now=int(time.time())', 'now='+str(self.now.return_value))

        def verify(actor, token, scope):
            """Ejecutamos el verificador bajo el mismo usuario sin tocar la base operacional."""
            digest = hashlib.sha256(token.encode()).hexdigest()
            result = subprocess.run([sys.executable, '-I', '-B', '-c', code],
                                    input=json.dumps([actor, digest, scope]), text=True,
                                    capture_output=True, timeout=10)
            return result.returncode == 0 and result.stdout.strip() == 'VALID'

        self.assertTrue(verify('test-master', self.proof['token'], 'approval'))
        self.assertFalse(verify('test-master', self.proof['token'], 'summary'))
        self.assertFalse(verify('wrong-name', self.proof['token'], 'approval'))
        self.assertTrue(I.sessions.logout(self.directory, self.proof['token'], self.proof['csrf']))
        self.assertFalse(verify('test-master', self.proof['token'], 'approval'))

    def test_wrong_csrf_denied_before_factor_consumption(self):
        self.assertFalse(I.verify(self.directory, dict(self.proof, csrf='B'*43), True))
        self.assertTrue(I.verify(self.directory, self.proof, True))


if __name__ == '__main__':
    unittest.main()

