"""Protegemos la navegación por teclado en las tablas desplazables de la consola."""
from html.parser import HTMLParser
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / 'servicios/consola-s08/ui'


class TableRegions(HTMLParser):
    """Inventariamos las regiones sin interpretar datos de usuarios."""
    def __init__(self):
        super().__init__()
        self.regions = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == 'div' and 'dashboard-table-wrap' in attributes.get('class', '').split():
            self.regions.append(attributes)


# Contrastamos regiones desplazables estáticas y dinámicas, foco visible y consistencia del entorno sintético de accesibilidad.
class ScrollAccessibilityTests(unittest.TestCase):
    # Verificamos regiones accesibles, foco de teclado y semántica de tablas estáticas y dinámicas; no sustituimos la aceptación en navegador.
    def test_real_regions(self):
        parser = TableRegions()
        parser.feed((UI / 'index.html').read_text())
        self.assertEqual(len(parser.regions), 17)
        names = []
        for region in parser.regions:
            self.assertEqual(region.get('tabindex'), '0')
            self.assertEqual(region.get('role'), 'region')
            self.assertTrue(region.get('aria-label', '').strip())
            names.append(region['aria-label'])
        self.assertEqual(len(names), len(set(names)))
        # Conservamos ambas regiones independientes y sus nombres accesibles.
        self.assertIn("Componentes y dependencias", names)
        self.assertIn("Estado de los servicios", names)
        # La gestión de alertas sigue accesible fuera del buzón de notificaciones.
        self.assertIn("Gestión de alertas vigentes", names)

        # El registro de lecturas conserva navegación por teclado y nombre accesible.
        class IdentityRegions(HTMLParser):
            def __init__(self):
                super().__init__()
                self.matches = []

            def handle_starttag(self, tag, attrs):
                values = dict(attrs)
                if (tag == "div" and values.get("aria-label")
                        == "Registro de lecturas de notificaciones"):
                    self.matches.append(values)

        identity = IdentityRegions()
        identity.feed((UI / "identity-access.html").read_text())
        self.assertEqual(len(identity.matches), 1)
        region = identity.matches[0]
        self.assertEqual(region.get("role"), "region")
        self.assertEqual(region.get("tabindex"), "0")
        self.assertIn("identity-table-scroll", region.get("class", "").split())

    def test_dynamic_region_and_focus(self):
        app = (UI / 'static/app.js').read_text()
        self.assertIn('scroll.tabIndex=0;', app)
        self.assertIn('scroll.setAttribute("role","region");', app)
        self.assertIn('scroll.setAttribute("aria-label","Tabla de la respuesta del copiloto");', app)
        self.assertIn('.dashboard-table-wrap:focus-visible', (UI / 'static/styles.css').read_text())

    def test_fixture_uses_same_semantics(self):
        auditor = (ROOT / 'scripts/validacion/auditar_navegador_ui.cjs').read_text()
        self.assertIn('class="dashboard-table-wrap" tabindex="0" role="region" aria-label="Recursos operacionales"', auditor)
        self.assertIn('chromiumSandbox:true', auditor)
