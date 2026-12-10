"""Verificamos identidad y alcance fijo del servicio persistente NOOP."""
import importlib
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT/'servicios/consola-s08/api'
NAME = 'netlab360_s08_rfc_service_test'
spec = importlib.util.spec_from_file_location(NAME, PACKAGE/'__init__.py', submodule_search_locations=[str(PACKAGE)])
module = importlib.util.module_from_spec(spec)
sys.modules[NAME] = module
spec.loader.exec_module(module)
service = importlib.import_module(NAME+'.rfc_noop_service')


# Contrastamos identidad y rutas fijas del broker y ausencia de autoridad de red en su unidad.
class ServiceTests(unittest.TestCase):
    def setUp(self):
        for target, kwargs in (
            ('pwd.getpwnam', {'return_value': SimpleNamespace(pw_uid=1001, pw_gid=1002)}),
            ('grp.getgrnam', {'return_value': SimpleNamespace(gr_gid=1002)}),
            ('os.geteuid', {'return_value': 0}),
            ('os.getegid', {'return_value': 1002}),
            ('trusted_dir', {}), ('Store', {}), ('listen', {}),
        ):
            p = patch.object(service, target, **kwargs) if '.' not in target else patch.object(getattr(service, target.split('.')[0]), target.split('.')[1], **kwargs)
            m = p.start()
            self.addCleanup(p.stop)
            setattr(self, target.replace('.', '_'), m)
        self.runtime = self.trusted_dir.return_value
        self.runtime.stat.return_value = SimpleNamespace(st_mode=0o40750, st_gid=1002)

    def test_fixed_paths_and_identity(self):
        listener, store = service.open_service()
        self.assertEqual(self.trusted_dir.call_args_list[0].args, (service.RUNTIME,))
        self.assertEqual(self.trusted_dir.call_args_list[1].args, (service.STATE,))
        self.assertEqual(self.trusted_dir.call_args_list[1].kwargs, {'private': True})
        self.Store.assert_called_once_with(self.runtime, 1001)
        self.listen.assert_called_once_with(self.runtime/'rfc-noop.sock', 1002)
        self.assertIs(listener, self.listen.return_value)
        self.assertIs(store, self.Store.return_value)

    def test_non_root_rejected(self):
        self.os_geteuid.return_value = 1001
        with self.assertRaisesRegex(ValueError, 'INVALID_SERVICE_IDENTITY'):
            service.open_service()
        self.Store.assert_not_called()

    def test_wrong_group_rejected(self):
        self.os_getegid.return_value = 1003
        with self.assertRaisesRegex(ValueError, 'INVALID_SERVICE_IDENTITY'):
            service.open_service()
        self.listen.assert_not_called()

    def test_invalid_runtime_mode(self):
        self.runtime.stat.return_value.st_mode = 0o40777
        with self.assertRaisesRegex(ValueError, 'INVALID_RUNTIME_MODE'):
            service.open_service()
        self.Store.assert_not_called()

    def test_storage_guard_propagates(self):
        self.trusted_dir.side_effect = [self.runtime, ValueError('UNSAFE_PRIVATE_MODE')]
        with self.assertRaisesRegex(ValueError, 'UNSAFE_PRIVATE_MODE'):
            service.open_service()
        self.listen.assert_not_called()

    def test_unit_no_network_authority(self):
        unit = (ROOT/'servicios/consola-s08/systemd/netlab360-s08-rfc.service').read_text()
        for line in ('PrivateNetwork=yes','RestrictAddressFamilies=AF_UNIX','CapabilityBoundingSet=','NoNewPrivileges=yes','ProtectSystem=strict','StateDirectoryMode=0700','RuntimeDirectoryMode=0750'):
            self.assertIn(line, unit.splitlines())
        self.assertNotIn('ExecStartPre=', unit)
        self.assertNotIn('ExecStopPost=', unit)
