"""Probamos el contrato autónomo sin conceder privilegios ni modificar la red."""
import hashlib
from pathlib import Path
import sys
import unittest
from unittest.mock import patch, Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'operacion'))
import recuperacion_contexto as context
import recuperacion_autonoma as auto


# Contrastamos el contexto protegido de recuperación autónoma, la separación de usuarios y la unidad systemd sin ejecutar reconstrucción real.
class AutonomousTests(unittest.TestCase):
    def test_normal_operator_not_administrative(self):
        with patch.object(context.os, 'geteuid', return_value=1000):
            self.assertFalse(context.protected_context(context.SOURCE))

    def test_root_cannot_use_operator_source(self):
        with patch.object(context.os, 'geteuid', return_value=0):
            self.assertFalse(context.protected_context(ROOT))

    def test_root_requires_private_home(self):
        with patch.object(context.os, 'geteuid', return_value=0), patch.object(Path, 'home', return_value=Path('/root')):
            self.assertFalse(context.protected_context(context.SOURCE))

    def test_unknown_marker_rejected(self):
        with patch.object(auto.subprocess, 'run') as run:
            with self.assertRaisesRegex(RuntimeError, 'MIRROR_CONTRACT_INVALID'):
                auto.mirror('UNKNOWN', 'a' * 64)
            run.assert_not_called()

    def test_mirror_drops_privileges(self):
        with patch.object(auto.subprocess, 'run') as run:
            auto.mirror('WAN', 'a' * 64, b'example')
            argv = run.call_args.args[0]
            self.assertEqual(argv[:4], ['/usr/sbin/runuser', '-u', 'rc-aa-ec', '--'])
            self.assertEqual(run.call_args.kwargs['input'], b'example')
            self.assertTrue(run.call_args.kwargs['check'])

    def test_publish_after_success_only(self):
        recovery = auto.AutonomousRecovery({'reference': {}})
        recovery.publish_marker = Mock()
        name, script, flag = auto.NETWORK_COMPONENTS[0]
        with patch.object(auto, 'execute', side_effect=RuntimeError('FAILED')):
            with self.assertRaisesRegex(RuntimeError, 'FAILED'):
                recovery.command('python3', script, 'up', flag)
        recovery.publish_marker.assert_not_called()
        with patch.object(auto, 'execute'):
            recovery.command('python3', script, 'up', flag)
        recovery.publish_marker.assert_called_once_with(name)

    def test_diagnostic_tmpfiles_contract(self):
        """Conservamos permisos y no restauramos estados experimentales."""
        config = ROOT / 'operacion/netlab360-s08-recovery-runtime.conf'
        rows = [line.split() for line in config.read_text().splitlines()
                if line.strip() and not line.lstrip().startswith('#')]
        self.assertEqual(rows, [
            ['d', '/run/netlab360-s06-hq', '0700', 'root', 'root', '-', '-'],
            ['f', '/run/netlab360-s06-hq/lock', '0600', 'root', 'root', '-', '-'],
            ['d', '/run/netlab360-s08-broker', '0755', 'root', 'root', '-', '-'],
            ['f', '/run/netlab360-s08-broker/active.lock', '0600', 'root', 'root', '-', '-'],
            ['d', '/run/netlab360-s08-inference', '0750', 'root', 'netlab360-s08-api', '-', '-'],
            ['d', '/run/netlab360-s08-rca', '0750', 'root', 'netlab360-s08-api', '-', '-'],
        ])

    def test_unit_uses_protected_isolated_entrypoint(self):
        unit = (ROOT / 'operacion/netlab360-recovery-autonomous.service').read_text()
        self.assertIn('ExecStart=/usr/bin/python3 -I -B /var/lib/netlab360/s08-recovery/autonomous/source/', unit)
        self.assertIn('Restart=no', unit)
        self.assertNotIn('/home/rc-aa-ec/', unit)


if __name__ == '__main__':
    unittest.main()
