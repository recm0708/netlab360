"""Pruebas HTTP y estructura documental de la interfaz base S08."""
from html.parser import HTMLParser
import importlib.util
from pathlib import Path
import os
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "servicios/consola-s08/ui"
AVAILABLE = all(importlib.util.find_spec(name) is not None
                for name in ("fastapi", "httpx", "pydantic", "uvicorn"))


class PageParser(HTMLParser):
    """Inventario de recursos, identificadores y contenido ejecutable inline."""
    def __init__(self):
        super().__init__()
        self.ids = []
        self.resources = []
        self.inline = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "script":
            self.resources.append(attrs.get("src"))
        if tag == "link":
            self.resources.append(attrs.get("href"))
        if tag == "style" or "style" in attrs or any(k.startswith("on") for k in attrs):
            self.inline.append(tag)


class StructureTests(unittest.TestCase):
    # Comprobamos recursos exclusivamente locales, identificadores únicos y ausencia de scripts en línea.
    def test_local_resources_and_unique_ids(self):
        parser = PageParser()
        parser.feed((UI / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(set(parser.resources), {"/ui/static/styles.css", "/ui/static/app.js",
                                                 "/ui/static/history.js", "/ui/static/topology.js",
                                                 "/ui/static/jobs.js", "/ui/static/observation.js",
                                                  "/ui/static/rca.js", "/ui/static/aiops.js", "/ui/static/rfcs.js",
                                                  "/ui/static/ui-polish.js"})
        self.assertEqual(len(parser.ids), len(set(parser.ids)))
        self.assertTrue({"main", "refresh", "notice", "api-state", "capabilities", "observed"} <= set(parser.ids))
        self.assertFalse(parser.inline)
        self.assertTrue({"jobs-title", "jobs-result-panel", "jobs-transfer-panel",
                         "jobs-diagnostic-panel", "jobs-diagnostic-rows",
                         "jobs-history", "console-mode"} <= set(parser.ids))
        html = (UI / "index.html").read_text(encoding="utf-8")
        self.assertIn("<th>Fecha y hora</th><th>Tipo de prueba</th><th>Configuración</th>", html)
        self.assertIn('id="jobs-title" tabindex="-1"', html)
        self.assertIn('class="dashboard-table jobs-table"', html)
        css = (UI / "static/styles.css").read_text(encoding="utf-8")
        self.assertIn("#main table { width:100%; max-width:100%; min-width:0; table-layout:auto;", css)
        self.assertIn("#main table :is(th,td) { text-align:left; vertical-align:middle; padding:8px 14px;", css)
        self.assertIn("#main .dashboard-table-wrap { margin-block:12px 0; }", css)
        self.assertIn("#main .action-row { display:flex; flex-wrap:wrap; align-items:center; gap:10px; margin-block:12px; }", css)
        self.assertNotIn('id="jobs-refresh"', html)
        self.assertIn('id="jobs-history-status"', html)
        self.assertNotIn("#jobs-view .jobs-table { min-width:", css)
        self.assertNotIn("Fecha y hora (Panamá)", html)

    def test_separate_login_resources(self):
        parser = PageParser()
        html = (UI / "login.html").read_text(encoding="utf-8")
        parser.feed(html)
        self.assertEqual(set(parser.resources),{"/ui/static/styles.css","/ui/static/app.js","/ui/static/login.js","/ui/static/ui-polish.js"})
        self.assertEqual(len(parser.ids),len(set(parser.ids)))
        self.assertFalse(parser.inline)
        self.assertNotIn("data-view=",html)
        self.assertNotIn('id="login-form"',(UI / "index.html").read_text(encoding="utf-8"))
        js = (UI / "static/login.js").read_text(encoding="utf-8")
        self.assertIn('location.replace("/home")',js)
        for value in ("localStorage","sessionStorage","document.cookie","innerHTML"):
            self.assertNotIn(value,js)

    # Verificamos restricciones del cliente sobre HTML dinámico, código arbitrario y almacenamiento de secretos.
    def test_no_arbitrary_fetch_or_secret_storage(self):
        js = (UI / "static/app.js").read_text(encoding="utf-8")
        for value in ("innerHTML",
                      "document.cookie", "eval(", "new Function("):
            self.assertNotIn(value, js)
        self.assertIn('credentials: "omit"', js)
        jobs_js = (UI / "static/jobs.js").read_text(encoding="utf-8")
        for value in ("innerHTML", "document.cookie", "eval(", "new Function(",
                      "localStorage", "sessionStorage"):
            self.assertNotIn(value, jobs_js)
        for fragment in ('"test.ping.short":"Ping corto"', '"test.ping.long":"Ping extendido"',
                         '"test.traceroute":"Traceroute"', '"4 paquetes ICMP"', '"20 paquetes ICMP"',
                         "dateLabel(job.created_at_utc)", "actionLabel(job.selection)",
                         "profileLabel(job.selection)", "statusLabel(job)",
                         "mountHistorical()", "historyFingerprint", "row.after(detail)",
                         "preferred || body.jobs.find(active)?.job_id || selected?.job_id",
                         '"fecha_utc","fecha_panama","accion_id","prueba"'):
            self.assertIn(fragment, jobs_js)
        self.assertIn("validCatalog(result,context()?.role)", jobs_js)
        self.assertIn("expected.delete(row.action", jobs_js)
        self.assertIn("test.http:S2_A_FRONTAL_HQ", jobs_js)
        rfc_js = (UI / "static/rfcs.js").read_text(encoding="utf-8")
        self.assertIn("propose.hidden = !mayRequest()", rfc_js)
        self.assertIn('getElementById("rfc-own-panel").hidden = !mayRequest()', rfc_js)
        self.assertIn("const disabled = !canRead() || !catalog.length", rfc_js)
        self.assertIn("if(select.disabled!==disabled)select.disabled=disabled", rfc_js)
        self.assertIn("document.activeElement!==select", rfc_js)
        self.assertIn("signature!==catalogSignature", rfc_js)
        self.assertNotIn('id="rfc-reload"', (UI / "index.html").read_text())
        self.assertNotIn("scrollIntoView", jobs_js)
        self.assertIn(
            "authRequest, formatPanama, preserveConsoleScroll)",
            js
        )

    # Verificamos estructura, actualización sin mutaciones y rutas compartidas de lectura.
    def test_dashboard_structure_and_read_only_polling(self):
        html = (UI / "index.html").read_text(encoding="utf-8")
        for key in ("coverage", "routers", "wan", "vlan", "ha", "lacp", "sdn", "inference", "advisory"):
            self.assertIn(f'id="dash-{key}"', html)
        self.assertIn('id="refresh-auto" type="checkbox" checked', html)
        self.assertIn('id="dashboard-rows"', html)
        js = (UI / "static/app.js").read_text(encoding="utf-8")
        self.assertIn("dashboardBatch(key,data,started)", js)
        self.assertIn("dashboardEpoch++", js)
        self.assertIn('if(reason==="auto"&&(!autoPage||!refreshPreference.auto))return', js)
        self.assertIn("scheduler.configure({...refreshPreference,auto:autoPage&&refreshPreference.auto})", js)
        self.assertIn('await debugRead(path,key==="aiops"?2097152:524288)', js)
        # Salud se adquiere independientemente sin ampliar su vigencia.
        self.assertIn('async function refreshDashboardHealth()', js)
        self.assertIn('await debugRead("/api/v1/operational-health",524288)', js)
        self.assertIn('setInterval(()=>{void refreshDashboardHealth();},2000)', js)
        self.assertIn('if(!dashboardAllowed()||healthBusy||document.hidden||serverNow()>=session.warningAt)return;', js)
        self.assertIn('if(epoch!==dashboardEpoch||!dashboardAllowed())return;', js)
        self.assertIn('if(status===401||status===403){clearDashboard();void recover();return;}', js)
        self.assertIn('healthCut=NetlabHealthUI.accept(data,started,performance.now())', js)
        self.assertIn('healthCut&&now<healthCut.until', js)
        self.assertIn('await debugRead(dashboardPaths[key])', js)
        self.assertIn('const dashboardPaths = Object.freeze({', js)
        self.assertIn("clearDashboard();", js)

    # Comprobamos rutas de diagnóstico permitidas, límites de respuesta y exportaciones controladas.
    def test_debug_structure_and_exports(self):
        html = (UI / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="debug-view" hidden', html)
        for name in ("refresh", "debug-copy", "debug-json", "debug-csv"):
            self.assertIn(f'id="{name}"', html)
        js = (UI / "static/app.js").read_text(encoding="utf-8")
        self.assertIn('debugPaths.has(debugSelect.value)', js)
        self.assertIn('debugRead("/api/v1/debug/probe/" + key)', js)
        self.assertIn('maxBytes = 262144', js)
        self.assertIn('size > maxBytes', js)
        self.assertIn('debugEpoch++', js)
        self.assertIn('URL.revokeObjectURL(url)', js)
        self.assertIn('csvCell', js)
        self.assertIn('debugOutput.textContent = JSON.stringify(data, null, 2)', js)
        start = js.index('alertsExport.addEventListener("click"')
        end = js.index("async function updateAlerts", start)
        export = js[start:end]
        self.assertIn("row.map(csvCell)", export)
        self.assertNotIn("const cell=", export)
        self.assertNotIn("let historyEpoch", export)
        self.assertIn("Copia histórica puntual, sin adquisición continua de transiciones.", html)

    def test_vector_icons_and_scroll_layout(self):
        html = (UI / "index.html").read_text(encoding="utf-8")
        self.assertEqual(html.count('<svg class="nav-symbol"'), 16)
        self.assertEqual(html.count('class="nav-text"'), 16)
        self.assertIn('title="Diagnóstico técnico"', html)
        self.assertNotIn('<span class="nav-symbol"', html)
        css = (UI / "static/styles.css").read_text(encoding="utf-8")
        for rule in ("scrollbar-color:", "--scroll-thumb", "height: 100dvh",
                     "overflow-y: auto", "overscroll-behavior: contain",
                     "width: 22px; height: 22px",
                     ".menu-collapsed .nav-symbol { width: 22px; height: 22px; flex-basis: 22px; }"):
            self.assertIn(rule, css)

    def test_presentation_storage_is_limited(self):
        js = (UI / "static/app.js").read_text(encoding="utf-8")
        self.assertEqual(js.count("sessionStorage."), 2)
        self.assertIn("sessionStorage.getItem(presentationKey)", js)
        self.assertIn("sessionStorage.setItem(presentationKey, JSON.stringify(presentation))", js)
        self.assertIn('const clean = {collapsed: false, menu: {expanded: 0, collapsed: 0}, pages: {}}', js)
        self.assertIn("for (const path of allowedPages)", js)
        self.assertIn('window.addEventListener("pagehide", savePresentation)', js)
        self.assertIn("restorePresentation()", js)

    # Contrastamos el selector de tema compartido y los elementos del menú adaptable.
    def test_shared_theme_and_hamburger(self):
        for name in ("index.html", "login.html"):
            html = (UI / name).read_text(encoding="utf-8")
            self.assertEqual(html.count('id="theme-select"'), 1)
            for value in ("auto", "light", "dark"):
                self.assertIn(f'value="{value}"', html)
            self.assertIn('<script src="/ui/static/app.js"></script>', html)
        html = (UI / "index.html").read_text(encoding="utf-8")
        self.assertEqual(html.count('class="menu-line'), 3)
        js = (UI / "static/app.js").read_text(encoding="utf-8")
        self.assertIn('if (document.getElementById("console-shell")) initializeConsole()', js)
        css = (UI / "static/styles.css").read_text(encoding="utf-8")
        self.assertIn(':root[data-theme="light"]', css)
        self.assertIn(':root:not([data-theme])', css)
        self.assertIn("prefers-reduced-motion: reduce", css)
        self.assertIn("animation: selected-icon", css)

    def test_header_own_profile_and_appearance(self):
        html = (UI / "index.html").read_text(encoding="utf-8")
        js = (UI / "static/app.js").read_text(encoding="utf-8")
        for identifier in ("appearance-menu", "session-name", "session-email", "own-profile-link"):
            self.assertEqual(html.count(f'id="{identifier}"'), 1)
        self.assertIn('authRequest("/api/v1/identity/profile")', js)
        self.assertIn("session.csrf !== owner.csrf", js)
        self.assertIn("epoch !== profileEpoch", js)
        self.assertIn("ownEmail.textContent = data.email", js)
        self.assertIn("return formatPanama(date);", js)
        self.assertIn('id="session-photo"', html)
        self.assertIn('authRequest("/api/v1/identity/photo")', js)
        self.assertIn("profileStillCurrent(owner, epoch)", js)
        self.assertLess(html.index('id="session-panel"'), html.index('id="console-mode"'))

    # Limitamos el almacenamiento persistente a preferencias enumeradas, sin datos de sesión ni eventos.
    def test_theme_storage_is_enum_only(self):
        js = (UI / "static/app.js").read_text(encoding="utf-8")
        self.assertEqual(js.count("localStorage."), 6)
        calls = re.findall(r"localStorage\.(getItem|setItem)\(\s*([A-Za-z][A-Za-z0-9_]*)\s*(?:,|\))", js)
        self.assertEqual(sorted(calls), sorted((op, key) for op in ("getItem", "setItem")
                         for key in ("themeKey", "preferenceKey", "SOUND_KEY")))
        self.assertIn('localStorage.setItem(SOUND_KEY,pref?"on":"off")', js)
        self.assertIn('localStorage.getItem(SOUND_KEY)==="on"', js)
        self.assertNotIn("netlab360.toast.ledger", js)
        self.assertIn('localStorage.setItem(preferenceKey,value)', js)
        self.assertIn('const themeKey = "netlab360.theme.v1"', js)
        self.assertIn('const themes = ["auto", "light", "dark"]', js)
        self.assertIn("themePreference = validTheme(value)", js)
        self.assertIn("localStorage.setItem(themeKey, themePreference)", js)
        self.assertIn("localStorage.getItem(themeKey)", js)
        self.assertIn('systemTheme.addEventListener("change"', js)

    # Calculamos contraste a partir de los colores reales de los temas, no de capturas.
    def test_semantic_palette_contrast(self):
        css = (UI / "static/styles.css").read_text(encoding="utf-8")

        def palette(selector):
            match = re.search(re.escape(selector) + r"\s*\{([^}]+)\}", css)
            self.assertIsNotNone(match)
            return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{3,6})", match.group(1)))

        def luminance(color):
            value = color.lstrip("#")
            if len(value) == 3:
                value = "".join(channel * 2 for channel in value)
            channels = [int(value[i:i+2], 16) / 255 for i in (0, 2, 4)]
            linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
                      for v in channels]
            return sum(a * b for a, b in zip(linear, (0.2126, 0.7152, 0.0722)))

        def contrast(first, second):
            low, high = sorted((luminance(first), luminance(second)))
            return (high + 0.05) / (low + 0.05)

        history = (UI / "static/history.js").read_text(encoding="utf-8")
        # Contrastamos las relaciones de luminancia de los tokens semánticos
        # en los temas oscuro, claro y automático.
        for selector in (":root", ':root[data-theme="light"]', ":root:not([data-theme])"):
            colors = palette(selector)
            for state in ("ok", "warn", "fault", "recovery", "unknown", "text", "muted", "accent"):
                for background in ("bg", "surface", "sidebar", "table-head"):
                    with self.subTest(theme=selector, state=state, background=background):
                        self.assertGreaterEqual(contrast(colors[state], colors[background]), 7)
            self.assertGreaterEqual(contrast(colors["button-text"], colors["accent"]), 7)
            for state in ("ok", "warn", "fault", "recovery", "unknown"):
                self.assertGreaterEqual(contrast(colors[state], colors[state + "-bg"]), 7)
            for background in ("bg", "surface", "sidebar", "table-head"):
                self.assertGreaterEqual(contrast(colors["control-line"], colors[background]), 3)
            theme = "dark" if selector == ":root" else "light"
            series = re.search(theme + r":Object\.freeze\(\[([^]]+)\]\)", history)
            self.assertIsNotNone(series)
            markers = re.findall(r"#[0-9a-fA-F]{6}", series.group(1))
            self.assertEqual(len(set(markers)), 9)
            for color in markers:
                self.assertGreaterEqual(contrast(color, colors["surface"]), 4.5)

        self.assertEqual(palette(':root[data-theme="light"]'),
                         palette(":root:not([data-theme])"))
        self.assertIn("#network-view td[data-state] { font-weight: var(--state-weight, 400); }", css)
        self.assertIn(".dashboard-table td[data-state] { font-weight: var(--state-weight, 600); }", css)
        self.assertIn("background: var(--state-bg, transparent);", css)
        for state in ("ok", "warn", "fault", "recovery", "unknown"):
            self.assertIn("--state-bg: var(--" + state + "-bg, transparent);", css)
        self.assertIn("border-color: var(--control-line, var(--line));", css)

    def test_solid_current_navigation(self):
        css = (UI / "static/styles.css").read_text(encoding="utf-8")
        self.assertNotIn("border-left:", css)
        self.assertNotIn("border-left-color:", css)
        self.assertIn('#navigation a.current, #navigation a[aria-current="page"]', css)
        self.assertIn("background: var(--accent);\n  color: var(--button-text);", css)
        self.assertIn("width: 42px; height: 42px;", css)
        self.assertIn('[data-state="unknown"] { color: var(--unknown); }', css)
        self.assertIn('[data-state="fault"] { color: var(--fault); }', css)

    def test_login_structure(self):
        html = (UI / "login.html").read_text(encoding="utf-8")
        for fragment in ('id="login-form" method="post"', 'id="login-fields" disabled',
                         'type="password"', 'autocomplete="current-password"',
                         'id="login-button" type="submit"'):
            self.assertIn(fragment, html)

    def test_product_labels_and_clock(self):
        html = (UI / "index.html").read_text(encoding="utf-8")
        # El UID estable de Grafana es técnico, no una etiqueta visible del producto.
        destination = 'href="http://127.0.0.1:3000/d/netlab360-s08-observacion"'
        self.assertEqual(html.count(destination), 1)
        self.assertNotRegex(html.replace(destination, '').lower(), r"\bfase\s*\d+|\bs0[1-9]\b|laboratorio académico")
        self.assertIn("CENTRO DE OPERACIONES DE RED", html)
        self.assertIn('<span class="muted">Vencimiento de sesión</span>', html)
        self.assertIn('id="session-expiry" aria-describedby="session-expiry-note"', html)
        self.assertIn('id="session-expiry-note" class="muted">Por inactividad o límite máximo.', html)
        css = (UI / "static/styles.css").read_text(encoding="utf-8")
        self.assertIn(".own-profile-expiry strong", css)
        self.assertIn("white-space:nowrap", css)
        self.assertNotIn("Expiración (Panamá)", html)
        self.assertEqual(html.count("data-view="), 16)
        js = (UI / "static/app.js").read_text(encoding="utf-8")
        shared = (UI / "static/ui-polish.js").read_text(encoding="utf-8")
        self.assertIn('timeZone: "America/Panama"', shared)
        self.assertIn('hourCycle: "h12"', shared)
        self.assertIn('p.day + "/" + p.month + "/" + p.year', shared)
        self.assertIn('p.date + " · " + p.time', shared)
        self.assertIn("p.dayPeriod", shared)
        self.assertIn("globalThis.NetlabTime.format(date)", js)
        self.assertIn("formatPanama(stamp)", js)
        self.assertIn("formatPanama(new Date(session.expiresAt * 1000))", js)

    def test_auth_client_fixed_routes(self):
        js = (UI / "static/app.js").read_text(encoding="utf-8") + (UI / "static/login.js").read_text(encoding="utf-8")
        for route in ("/api/v1/auth/login", "/api/v1/auth/resume", "/api/v1/auth/logout",
                      "/api/v1/auth/activity", "/api/v1/auth/continue"):
            self.assertIn(route, js)
        self.assertIn('"X-CSRF-Token": session.csrf', js)
        self.assertIn('credentials: "same-origin"', js)
        self.assertNotIn("document.cookie", js)
        self.assertNotIn("console.log", js)
        self.assertNotIn("/api/v1/actions", js)

    def test_voluntary_logout_confirmation(self):
        """Conservar la confirmación explícita y el cierre independiente por inactividad."""
        html=(UI/'index.html').read_text(encoding='utf-8')
        js=(UI/'static/app.js').read_text(encoding='utf-8')
        self.assertEqual(html.count('id="logout-confirm-dialog"'),1)
        self.assertIn('id="logout-confirm-close"',html)
        self.assertIn('© 2026 Ruben Enrique Cañizares Miranda · NETLAB360',html)
        self.assertNotIn('Licencia MIT',html)
        self.assertIn('class="logout-icon"',html)
        self.assertIn('Deberá iniciar sesión nuevamente para acceder a NETLAB360.',html)
        self.assertIn('NETLAB360Forms.confirmLogout(closeSession)',js)
        self.assertIn('idleLogout.addEventListener("click", closeSession)',js)
        self.assertIn('NETLAB360Forms.cancelLogout()',js)
        self.assertIn('prefers-reduced-motion:reduce',(UI/'static/styles.css').read_text())

    def test_idle_dialog_and_resume(self):
        html = (UI / "index.html").read_text(encoding="utf-8")
        self.assertIn('<dialog id="idle-dialog"', html)
        self.assertIn('id="idle-continue"', html)
        self.assertIn('id="idle-logout"', html)
        js = (UI / "static/app.js").read_text(encoding="utf-8")
        self.assertIn('"X-Netlab360-Resume": "1"', js)
        self.assertIn("event.isTrusted", js)
        self.assertIn("performance.now()", js)
        self.assertIn("setInterval(tick, 1000)", js)


if AVAILABLE:
    from fastapi.testclient import TestClient
    package = ROOT / "servicios/consola-s08/api"
    spec = importlib.util.spec_from_file_location(
        "netlab360_s08_ui", package / "__init__.py", submodule_search_locations=[str(package)])
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    from netlab360_s08_ui import storage, security, sessions
    from netlab360_s08_ui.main import create_app


# Usamos una base temporal por prueba y un cliente HTTP local sin tocar la consola instalada.
@unittest.skipUnless(AVAILABLE and os.geteuid()!=0, "API S08 con dependencias y sin root")
# Comprobamos sesiones, CSP, recursos locales y protección de rutas de la consola.
class UIHttpTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        directory = Path(tmp.name) / "estado"
        storage.initialize(directory)
        storage.migrate(directory)
        self.directory = directory
        self.client = TestClient(create_app(directory), base_url="http://127.0.0.1:9140")
        self.addCleanup(self.client.close)

    def test_html_and_csp(self):
        r = self.client.get("/login")
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/html", r.headers["content-type"])
        self.assertIn("NETLAB360", r.text)
        self.assertNotIn("console-shell", r.text)
        csp = r.headers["content-security-policy"]
        for part in ("script-src 'self'", "style-src 'self'", "connect-src 'self'",
                     "form-action 'none'", "frame-ancestors 'none'"):
            self.assertIn(part, csp)
        self.assertNotIn("unsafe-inline", csp)
        self.assertEqual(r.headers["cache-control"], "no-store")

    # Verificamos los recursos locales explícitos, su MIME, nosniff y el rechazo de POST.
    def test_assets(self):
        for path, mime in (("/ui/static/styles.css", "text/css"),
                           ("/ui/static/app.js", "text/javascript"),
                           ("/ui/static/login.js", "text/javascript"),
                           ("/ui/static/ui-polish.js", "text/javascript"),
                           ("/ui/static/history.js", "text/javascript"),
                           ("/ui/static/topology.js", "text/javascript"),
                           ("/ui/static/jobs.js", "text/javascript"),
                           ("/ui/static/observation.js", "text/javascript"),
                           ("/ui/static/rca.js", "text/javascript"),
                           ("/ui/static/aiops.js", "text/javascript")):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 200)
            self.assertIn(mime, r.headers["content-type"])
            self.assertEqual(r.headers["x-content-type-options"], "nosniff")
            self.assertEqual(self.client.post(path).status_code, 405)

    # Contrastamos CSP de observabilidad con el resto de vistas y exigimos que Plotly sea local, autenticado y sin orígenes externos.
    def test_observability_csp_is_delimited(self):
        self.assertEqual(self.client.get("/ui/static/plotly.js").status_code,401)
        security.create_user(self.directory,"viewer","synthetic test phrase only","VIEWER")
        self.client.cookies.set("netlab360_session",sessions.issue(self.directory,"viewer")["token"])
        for path in ("/home","/debug","/administration"):
            response=self.client.get(path,follow_redirects=False)
            self.assertNotIn("unsafe-inline",response.headers["content-security-policy"])
        response=self.client.get("/observability")
        self.assertEqual(response.status_code,200)
        csp=response.headers["content-security-policy"]
        self.assertIn("style-src 'self' 'unsafe-inline'",csp)
        self.assertIn("script-src 'self'",csp)
        self.assertIn("connect-src 'self'",csp)
        self.assertNotIn("unsafe-eval",csp)
        self.assertNotIn("https:",csp)

    @unittest.skipUnless(importlib.util.find_spec("plotly") is not None, "Recurso científico Plotly")
    def test_plotly_asset_is_local_and_authenticated(self):
        from importlib.resources import files
        self.assertEqual(self.client.get("/ui/static/plotly.js").status_code,401)
        security.create_user(self.directory,"viewer","synthetic test phrase only","VIEWER")
        self.client.cookies.set("netlab360_session",sessions.issue(self.directory,"viewer")["token"])
        response=self.client.get("/ui/static/plotly.js")
        self.assertEqual(response.status_code,200)
        self.assertIn("text/javascript",response.headers["content-type"])
        self.assertEqual(response.content,files("plotly").joinpath("package_data","plotly.min.js").read_bytes())
        self.assertEqual(response.headers["cache-control"],"no-store")
        self.assertEqual(self.client.post("/ui/static/plotly.js").status_code,405)

    def test_no_directory_exposure(self):
        for path in ("/ui/", "/ui/static/", "/ui/static/main.py", "/ui/index.html",
                     "/ui/static/%2e%2e/%2e%2e/api/security.py", "/.git/config"):
            self.assertEqual(self.client.get(path).status_code, 404)

    def test_private_api_stays_protected(self):
        self.assertEqual(self.client.get("/api/v1/sources").status_code, 401)
        r = self.client.get("/healthz")
        self.assertEqual(r.headers["content-security-policy"],
                         "default-src 'none'; frame-ancestors 'none'")
        self.assertIs(self.client.get("/api/v1/capabilities").json()["frontend_enabled"], True)

    def test_login_logout_in_same_origin(self):
        security.create_user(self.directory, "viewer", "synthetic test phrase only", "VIEWER")
        origin = {"Origin": "http://127.0.0.1:9140"}
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 401)
        result = self.client.post("/api/v1/auth/login", headers=origin,
                                  json={"username": "viewer", "password": "synthetic test phrase only"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["role"], "VIEWER")
        self.assertIn("HttpOnly", result.headers["set-cookie"])
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 200)
        self.assertEqual(self.client.post("/api/v1/auth/logout", headers=origin).status_code, 403)
        self.assertEqual(self.client.post("/api/v1/auth/logout",
                         headers={**origin, "X-CSRF-Token": result.json()["csrf_token"]}).status_code, 200)
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 401)

    # Verificamos redirecciones sin sesión y acceso autenticado, incluido el cierre de sesión.
    def test_navigation_guards_and_logout(self):
        from netlab360_s08_ui.ui_http import PAGES
        self.assertEqual(len(PAGES), 16)
        for path in ("/", *PAGES):
            r = self.client.get(path, follow_redirects=False)
            self.assertEqual((r.status_code,r.headers["location"]),(303,"/login"))
        security.create_user(self.directory, "viewer", "synthetic test phrase only", "VIEWER")
        issued = sessions.issue(self.directory,"viewer")
        self.client.cookies.set("netlab360_session",issued["token"])
        for path in ("/","/login"):
            r = self.client.get(path,follow_redirects=False)
            self.assertEqual((r.status_code,r.headers["location"]),(303,"/home"))
        for path in PAGES:
            r = self.client.get(path,follow_redirects=False)
            if path == "/debug":
                self.assertEqual(r.status_code,403)
                continue
            self.assertEqual(r.status_code,200)
            self.assertIn('href="/home"',r.text)
            self.assertNotIn('id="login-form"',r.text)
            self.assertIn('id="logout"',r.text)
        self.assertEqual(self.client.get("/unknown-module").status_code,404)
        self.assertEqual(self.client.post("/api/v1/auth/logout",
            headers={"Origin":"http://127.0.0.1:9140","X-CSRF-Token":issued["csrf_token"]}).status_code,200)
        self.assertEqual(self.client.get("/home",follow_redirects=False).status_code,303)

    def test_debug_reserved_to_operator(self):
        security.create_user(self.directory, "operator", "synthetic test phrase only", "OPERATOR")
        issued = sessions.issue(self.directory, "operator")
        self.client.cookies.set("netlab360_session", issued["token"])
        for path in ("/debug", "/administration"):
            r = self.client.get(path, follow_redirects=False)
            self.assertEqual(r.status_code, 200)
            self.assertIn("Función no disponible", r.text)
            self.assertEqual(self.client.post(path).status_code, 405)

    def test_expired_session_redirects(self):
        security.create_user(self.directory,"viewer","synthetic test phrase only","VIEWER")
        issued = sessions.issue(self.directory,"viewer",now=100)
        self.client.cookies.set("netlab360_session",issued["token"])
        self.assertEqual(self.client.get("/topology",follow_redirects=False).headers["location"],"/login")

    def test_bootstrap_no_ui(self):
        with TestClient(create_app(), base_url="http://127.0.0.1:9140") as client:
            self.assertEqual(client.get("/").status_code, 404)
            self.assertEqual(client.get("/ui/static/app.js").status_code, 404)
            self.assertIs(client.get("/api/v1/capabilities").json()["frontend_enabled"], False)


if __name__ == "__main__":
    unittest.main()


# Contrastamos las vistas por dominio y sus controles de foco.
class NetworkViewStructureTests(unittest.TestCase):
    def test_domain_views_and_focus(self):
        html = (UI / "index.html").read_text(encoding="utf-8")
        css = (UI / "static/styles.css").read_text(encoding="utf-8")
        js = (UI / "static/app.js").read_text(encoding="utf-8")
        self.assertNotIn('class="skip"', html)
        self.assertNotIn("outline: 3px solid", css)
        self.assertNotIn("border-bottom-color: var(--accent)", css)
        self.assertNotIn("box-shadow: inset 0 -2px var(--accent)", css)
        self.assertNotIn("--keyboard-focus", css)
        self.assertNotIn("outline:2px dashed", css)
        self.assertIn(":focus,\n:focus-visible {", css)
        self.assertIn("outline:none !important", css)
        self.assertIn("box-shadow:none !important", css)
        login = (UI / "login.html").read_text(encoding="utf-8")
        self.assertIn('/ui/static/styles.css', login)
        self.assertIn('id="network-rows"', html)
        for route in ("/wan", "/lan", "/services", "/lacp", "/sdn"):
            self.assertIn(f'"{route}":{{title:', js)
        self.assertIn("dashboardBatch(key,data,started)", js)
        self.assertIn("clearNetwork();", js)
        self.assertIn("No acredita reenvío de tráfico ni cumplimiento de ACL", js)


class GlobalRefreshTests(unittest.TestCase):
    def test_single_control_and_dispatch(self):
        html = (UI / "index.html").read_text(encoding="utf-8")
        js = (UI / "static/app.js").read_text(encoding="utf-8")
        self.assertEqual(html.count('id="refresh"'), 1)
        for old in ("dashboard-auto", "network-refresh", "topology-run", "history-run", "debug-run"):
            self.assertNotIn(f'id="{old}"', html)
        self.assertIn('const refreshIntervals=Object.freeze([5,10,15,30,60,300])', js)
        self.assertIn('if(refreshBusy||!refreshAvailable()||document.hidden', js)
        self.assertNotIn('if(reason==="initial"&&manualHistory)return', js)
        self.assertIn("observationView.refreshNotifications(),queueHistory()", js)
        self.assertIn('else await observationView.refresh()', js)
        self.assertIn('localStorage.setItem(preferenceKey,value)', js)
        self.assertIn('topologyWorkspace.prepend(refreshControls)', js)


# Verificamos la presentación compacta y la disponibilidad de controles según la vista.
class CompactConsoleTests(unittest.TestCase):
    def test_manual_views_and_compact_navigation(self):
        html = (UI / "index.html").read_text(encoding="utf-8")
        js = (UI / "static/app.js").read_text(encoding="utf-8")
        css = (UI / "static/styles.css").read_text(encoding="utf-8")
        self.assertIn('class="content-tools"', html)
        self.assertEqual(html.count('id="refresh-controls"'), 1)
        self.assertEqual(html.count('id="refresh-auto"'), 1)
        self.assertNotIn("#main > .content-tools:has(#refresh-slot", css)
        self.assertIn('id="refresh-menu"', html.split("</header>")[0])
        self.assertIn("refresh.hidden=automatic", js)
        # Verificamos geometría compartida sin depender del orden CSS.
        import re
        panel = re.findall(
            r"\.appearance-menu \.header-popover-panel\s*\{([^}]+)\}",
            css
        )
        self.assertEqual(len(panel), 1)
        declarations = {
            key.strip(): value.strip()
            for key, value in (
                item.split(":", 1)
                for item in panel[0].split(";") if ":" in item
            )
        }
        self.assertEqual(
            declarations.get("width"),
            "min(168px,calc(100vw - 24px))"
        )
        self.assertEqual(declarations.get("box-sizing"), "border-box")
        self.assertEqual(declarations.get("padding"), "12px")
        selector = re.search(
            r"\.header-popover\.appearance-menu \.theme-control select"
            r"\s*\{([^}]+)\}", css
        )
        self.assertIsNotNone(selector)
        select_properties = {
            key.strip(): value.strip()
            for key, value in (
                item.split(":", 1)
                for item in selector.group(1).split(";") if ":" in item
            )
        }
        self.assertEqual(select_properties.get("height"), "34px")
        self.assertEqual(select_properties.get("min-height"), "34px")
        self.assertEqual(select_properties.get("box-sizing"), "border-box")
        self.assertEqual(select_properties.get("width"), "100%")
        self.assertIn("#refresh-menu #refresh-auto-label { gap:8px; }", css)
        self.assertIn('M20 11a8 8 0 0 0-14-5L3 9', html)
        self.assertIn(
            "#topology-workspace:fullscreen > #refresh-controls",
            css,
        )
        self.assertIn("function syncRefreshBarGeometry()", js)
        self.assertIn("new ResizeObserver(syncRefreshBarGeometry)", js)
        self.assertNotIn("--refresh-bar-height", css)
        self.assertIn("--refresh-fullscreen-height", css)
        self.assertIn('refreshMenu.hidden=!autoPage', js)
        self.assertIn(
            'reason==="manual"&&manualRefreshBlocked(autoPage,refreshPreference)',
            js,
        )
        self.assertIn('id="refresh-slot"', html.split("</header>")[0])
        self.assertNotIn('id="history-refresh-slot"', html)
        self.assertNotIn('id="obs-refresh"', html)
        self.assertNotIn('id="obs-notify"', html)
        self.assertIn("void queueHistory(epoch)", js)
        self.assertIn('const topologyMode="detailed";', js)
        self.assertNotIn('id="topology-expand"', html)
        self.assertNotIn('id="topology-return"', html)
        self.assertIn('getElementById("debug-refresh-slot").append(refreshControls)', js)
        self.assertIn('scrollbar-gutter:stable both-edges', css)
        self.assertIn('id="dashboard-site"', html)
        self.assertIn('id="network-site"', html)
        self.assertIn('id="site-overview"', html)
        self.assertIn('"/intelligence":{title:', js)
        self.assertNotIn('debugArmed', js)
