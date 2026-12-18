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
assert.deepEqual(t.plotTicks([Date.parse("2026-12-12T04:59:59Z")/1000,Date.parse("2026-12-12T05:00:00Z")/1000]),["11/12/2026<br>11:59:59 PM","12/12/2026<br>12:00:00 AM"]);
assert.deepEqual(t.plotTicks([null]),["No disponible"]);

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
            self.assertIn("NetlabTime.ticks(" if name == "history.js" else "NetlabTime.plotTicks(",source)
            self.assertNotIn("new Intl.DateTimeFormat",source)

    def test_mfa_actions_centered(self):
        """Comprobamos la igualdad de las acciones MFA y su adaptación estrecha."""
        page = (UI/"identity-access.html").read_text(encoding="utf-8")
        css = (UI/"static/identity-access.css").read_text(encoding="utf-8")
        self.assertIn('class="identity-actions identity-verify-actions"', page)
        self.assertIn('id="cancel-verify" type="button"', page)
        self.assertIn('<button type="submit">Verificar código</button>', page)
        self.assertIn(".identity-verify-actions { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:.7rem; width:min(100%,24rem); justify-self:center; }", css)
        self.assertIn(".identity-page .identity-verify-actions > button { width:100%; min-height:42px; }", css)
        self.assertIn("@media(max-width:430px) { .identity-verify-actions { grid-template-columns:1fr; } }", css)

    def test_profile_avatar_action_spacing(self):
        page = (UI/"identity-access.html").read_text(encoding="utf-8")
        css = (UI/"static/identity-access.css").read_text(encoding="utf-8")
        self.assertIn('class="identity-photo-row"', page)
        self.assertIn('id="username-change-controls" hidden', page)
        self.assertRegex(css, r"#profile-panel #username-change-controls:not\(\[hidden\]\)\s*\{\s*margin-block-start:\.65rem;")
        self.assertIn("[hidden] { display: none !important; }", (UI/"static/styles.css").read_text(encoding="utf-8"))

    @unittest.skipUnless(shutil.which("node"), "Node requerido")
    def test_jobs_count_plural(self):
        # Evaluamos la expresión de presentación que realmente utiliza el historial.
        script = r"""
const assert=require("node:assert/strict");
const source=require("node:fs").readFileSync(process.argv[1],"utf8");
const match=source.match(/text\("history-status",([^\n]+)\);/);
assert(match);
for(const [n,label] of [[0,"0 trabajos"],[1,"1 trabajo"],[2,"2 trabajos"]]){
  const body={jobs:Array(n)}, number=String;
  const result=require("node:vm").runInNewContext(match[1],{body,number});
  assert.equal(result,label+" · Historial actualizado automáticamente.");
}
"""
        result = subprocess.run(["node","-e",script,str(UI/"static/jobs.js")],capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
