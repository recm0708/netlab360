"""Validamos el contraste declarativo y los límites de la auditoría cromática."""
from pathlib import Path
import runpy
import unittest

ROOT = Path(__file__).resolve().parents[1]
AUDIT = runpy.run_path(str(ROOT / 'scripts/validacion/auditar_paleta_ui.py'))
UI = ROOT / 'servicios/consola-s08/ui/static'


# Verificamos el cálculo sRGB, los pares cromáticos declarados de ambos temas y la detección de un contraste insuficiente.
class PaletteTests(unittest.TestCase):
    # Validamos ratios de contraste, equivalencia de temas y detección de colores inseguros en los tokens; no inferimos conformidad WCAG integral.
    def test_reference_ratios(self):
        """Contrastamos extremos, simetría y rechazo de entradas fuera del contrato."""
        contrast = AUDIT['contrast']
        self.assertAlmostEqual(contrast('#ffffff', '#000000'), 21)
        self.assertEqual(contrast('#000000', '#000000'), 1)
        self.assertEqual(contrast('#005319', '#eaf6ff'), contrast('#eaf6ff', '#005319'))
        with self.assertRaises(ValueError):
            contrast('#fff', '#000000')

    def test_all_declared_pairs_and_auto(self):
        """Los temas explícitos y automático cumplen todos los pares declarados."""
        result = AUDIT['measure']((UI / 'styles.css').read_text(), (UI / 'swagger-theme.css').read_text())
        self.assertTrue(result['automatic_equal'])
        self.assertGreaterEqual(len(result['rows']), 180)
        self.assertEqual([r for r in result['rows'] if not r['passed']], [])
        for name in ('claro', 'oscuro'):
            self.assertIn('maintenance', result['themes'][name])
            self.assertEqual(result['themes'][name]['ok'], result['swagger'][name]['method-post'])

    def test_detects_unsafe_green(self):
        """Una sustitución sintética de bajo contraste debe detectarse, no aprobarse por color."""
        source = (UI / 'styles.css').read_text().replace('--ok: #005319', '--ok: #aaaaaa')
        result = AUDIT['measure'](source, (UI / 'swagger-theme.css').read_text())
        self.assertTrue(any(not r['passed'] and r['foreground'] == 'ok' for r in result['rows']))

    def test_grid_and_dot_contract(self):
        """Las pistas y los puntos usan selectores compartidos, no estados inventados."""
        source = (UI / 'styles.css').read_text()
        for count in (5, 4, 3, 2):
            self.assertIn(f'#home-view :is(.status-grid,.dashboard-grid,.site-grid) {{ grid-template-columns:repeat({count},minmax(0,1fr));', source)
        self.assertIn('background:var(--ok-dot);', source)
        self.assertIn('[data-state="maintenance"] { color:var(--maintenance); }', source)
        self.assertIn('grid-template-columns:minmax(0,1fr)', source)
