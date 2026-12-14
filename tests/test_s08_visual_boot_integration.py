"""Contrastamos las guardas de arranque y la presentación de estados sin servicios reales."""
from pathlib import Path
import configparser
import unittest

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / 'servicios/consola-s08/ui/static'


# Contrastamos las dependencias declarativas de arranque y el consumo visual de estados sin activar unidades del sistema.
class VisualBootTests(unittest.TestCase):
    # Contrastamos las dependencias declarativas del temporizador y los renderizadores de estado sin arrancar unidades ni ejecutar la recuperación.
    def test_timer_order_without_reconstruction(self):
        """El temporizador no solicita iniciar la recuperación ni se ordena antes de timers.target."""
        config = configparser.ConfigParser(interpolation=None)
        config.read(ROOT / 'operacion/netlab360-s08-health.timer')
        self.assertEqual(config.sections(), ['Unit', 'Timer', 'Install'])
        unit = config['Unit']
        self.assertEqual(unit['DefaultDependencies'], 'no')
        self.assertEqual(unit['Requisite'], 'netlab360-recovery-autonomous.service')
        self.assertIn('netlab360-recovery-autonomous.service', unit['After'].split())
        self.assertNotIn('Requires', unit)
        self.assertNotIn('Wants', unit)
        self.assertEqual(unit['Before'], 'shutdown.target')
        self.assertEqual(unit['Conflicts'], 'shutdown.target')
        self.assertEqual(config['Install']['WantedBy'], 'multi-user.target')
        self.assertEqual(config['Timer']['OnUnitInactiveSec'], '3s')

    def test_runtime_and_service_guard(self):
        """Solo recreamos la ruta de publicación, no cortes ni estado de sesión."""
        rows = [line for line in (ROOT / 'operacion/netlab360-s08-health.conf').read_text().splitlines() if line and not line.startswith('#')]
        self.assertEqual(rows, ['d /run/netlab360-s08-health 0750 root netlab360-s08-api - -'])
        service = (ROOT / 'operacion/netlab360-s08-health.service').read_text()
        self.assertIn('Requisite=netlab360-recovery-autonomous.service', service)
        self.assertIn('ExecCondition=/usr/bin/systemctl is-active --quiet netlab360-s08-console.service', service)

    def test_renderers_preserve_controls(self):
        """La presentación consume estados existentes y no envuelve celdas con controles."""
        self.assertIn('td.childElementCount', (UI / 'app.js').read_text())
        for name in ('jobs.js', 'observation.js', 'aiops.js', 'rfcs.js'):
            with self.subTest(name=name):
                self.assertIn('typeof presentStateCell==="function"', (UI / name).read_text())
        self.assertIn('FAILED_BASELINE_VERIFIED:"fault"', (UI / 'rfcs.js').read_text())
