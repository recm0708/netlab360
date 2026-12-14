"""Verificamos la presentación compartida sin modificar instantes ni estado de sesión."""
from pathlib import Path
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "servicios/consola-s08/ui"

# Contrastamos el formato horario de Panamá y la reutilización de los controles de apariencia y reloj de las vistas principales.
class SharedPresentationTests(unittest.TestCase):
    # Ejecutamos el formateador JavaScript con fechas sintéticas para contrastar los límites de día y los intervalos de actualización.
    @unittest.skipUnless(shutil.which("node"), "Node requerido")
    def test_panama_time_and_tick_boundaries(self):
        script = r"""
const assert=require("node:assert/strict");
require(process.argv[1]);
const t=globalThis.NetlabTime;
assert.equal(t.format("2026-12-12T05:00:00Z"),"12/12/2026 · 12:00:00 AM");
assert.equal(t.format("2026-12-12T17:00:00Z"),"12/12/2026 · 12:00:00 PM");
assert.equal(t.format(new Date("2026-12-12T05:00:00Z")),"12/12/2026 · 12:00:00 AM");
assert.equal(t.format(Date.parse("2026-12-12T05:00:00Z")/1000),"12/12/2026 · 12:00:00 AM");
for(const v of [null,undefined,"",false,NaN,"inválido"])assert.equal(t.format(v),"No disponible");
assert.deepEqual(t.ticks([Date.parse("2026-12-12T04:59:59Z")/1000,Date.parse("2026-12-12T05:00:00Z")/1000]),["11/12/2026 · 11:59:59 PM","12/12/2026 · 12:00:00 AM"]);
assert.deepEqual(t.ticks([Date.parse("2026-12-12T05:00:00Z")/1000]),["12:00:00 AM"]);
"""
        result = subprocess.run(["node","-e",script,str(UI/"static/ui-polish.js")],capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_shared_appearance_and_clock(self):
        for name in ("index.html","login.html","identity-access.html"):
            page = (UI/name).read_text(encoding="utf-8")
            self.assertEqual(page.count('id="appearance-menu"'),1)
            self.assertEqual(page.count('id="theme-select"'),1)
            self.assertIn('/ui/static/app.js',page)
        identity = (UI/"static/identity-access.js").read_text(encoding="utf-8")
        self.assertIn("NetlabAppearance.useProfileTheme(data.theme, savedTheme)",identity)
        self.assertIn("NetlabTime.format(value)",identity)
        for name in ("history.js","observation.js"):
            source = (UI/"static"/name).read_text(encoding="utf-8")
            self.assertIn("NetlabTime.ticks(",source)
            self.assertNotIn("new Intl.DateTimeFormat",source)
