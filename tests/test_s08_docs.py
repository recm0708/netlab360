"""Validamos documentación real, autorización y recursos locales."""
import base64
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "servicios/consola-s08/api"
SPEC = importlib.util.spec_from_file_location(
    "netlab360_s08_docs", PACKAGE / "__init__.py",
    submodule_search_locations=[str(PACKAGE)])
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)
from netlab360_s08_docs import swagger_assets


# Verificamos recursos locales, contraste, controles de copia y restricciones de destino de Swagger.
class AssetTests(unittest.TestCase):
    def test_verified_members_only(self):
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as archive:
            for name in swagger_assets.ASSETS:
                content = name.encode()
                member = tarfile.TarInfo("package/" + name)
                member.size = len(content)
                archive.addfile(member, io.BytesIO(content))
        raw = out.getvalue()
        digest = "sha512-" + base64.b64encode(hashlib.sha512(raw).digest()).decode()
        self.assertEqual(set(swagger_assets.extract(raw, digest)), set(swagger_assets.ASSETS))
        with self.assertRaises(ValueError):
            swagger_assets.extract(raw, "sha512-invalid")

    # Contrastamos las reglas de tema y contraste del explorador sin extender sus estilos a otras vistas.
    def test_theme_scoped_and_contrast(self):
        import re

        static = ROOT / "servicios/consola-s08/ui/static"
        css = (static / "swagger-theme.css").read_text()
        shared = (static / "styles.css").read_text()
        for selector in (".opblock-summary-path", ".opblock-summary-description",
                         ".json-schema-2020-12__title", ".model-box-control",
                         ".microlight span", ".opblock-control-arrow"):
            self.assertIn(selector, css)
        self.assertIn("#swagger-ui .swagger-ui button:not(.btn)", css)
        self.assertIn("color:var(--text) !important", css)
        self.assertIn("fill:var(--text) !important", css)
        self.assertIn("color:var(--muted) !important", css)
        self.assertIn(".btn.execute", css)
        self.assertIn(".opblock .opblock-summary .copy-to-clipboard {\n  display:none !important;", css)
        self.assertIn(".info .title > span {\n  display:inline-flex; align-items:center", css)
        self.assertIn("position:static; top:auto;", css)
        self.assertIn("small pre.version", css)

        def luminance(value):
            value = value.lstrip("#")
            if len(value) == 3:
                value = "".join(c * 2 for c in value)
            channels = [int(value[i:i+2], 16) / 255 for i in (0, 2, 4)]
            linear = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4
                      for c in channels]
            return sum(c * w for c, w in zip(linear, (.2126, .7152, .0722)))

        def contrast(a, b):
            low, high = sorted((luminance(a), luminance(b)))
            return (high + .05) / (low + .05)

        def variables(source, selector):
            block = re.search(re.escape(selector) + r"\s*\{([^}]+)\}", source)[1]
            return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]+)", block))

        for selector in (":root", ':root[data-theme="light"]', ":root:not([data-theme])"):
            palette = variables(shared, selector)
            methods = variables(css, selector)
            self.assertEqual(len(methods), 6)
            for fg in ("text", "muted", "accent", "fault"):
                for bg in ("bg", "surface"):
                    self.assertGreaterEqual(contrast(palette[fg], palette[bg]), 7)
            for badge in ("muted", "ok"):
                self.assertGreaterEqual(contrast(palette[badge], palette["bg"]), 7)
            for color in methods.values():
                self.assertGreaterEqual(contrast(color, palette["button-text"]), 7)
                self.assertGreaterEqual(contrast(color, palette["bg"]), 7)
        self.assertEqual(variables(css, ':root[data-theme="light"]'),
                         variables(css, ":root:not([data-theme])"))

    # Comprobamos el icono de copia de Swagger, controles select nativos y foco visible sin ocultar la acción original.
    def test_copy_icon_and_native_select(self):
        css = (ROOT / "servicios/consola-s08/ui/static/swagger-theme.css").read_text()
        self.assertIn(".copy-to-clipboard button::before", css)
        self.assertIn(".copy-to-clipboard button::after", css)
        self.assertIn("border:1.5px solid currentColor", css)
        self.assertIn("pointer-events:none", css)
        self.assertIn("background:var(--copy-fill)", css)
        self.assertIn("--copy-fill:var(--accent); color:var(--button-text)", css)
        self.assertIn(".swagger-ui select {\n  appearance:auto;", css)
        self.assertIn("#swagger-ui .swagger-ui :focus-visible", css)
        self.assertIn("outline:none !important", css)
        self.assertNotIn("--keyboard-focus", css)
        self.assertNotIn("outline:2px dashed", css)
        self.assertIn("box-shadow:none !important", css)
        self.assertNotIn(".swagger-ui .copy-to-clipboard {\n  display:none", css)

    def test_ui_reports_missing_local_resources(self):
        js = (ROOT / "servicios/consola-s08/ui/static/app.js").read_text()
        self.assertIn('await authRequest("/docs?embedded=1")', js)
        self.assertIn("response.status===503", js)
        self.assertIn('epoch!==swaggerEpoch', js)
        self.assertIn('doc?.getElementById("swagger-ui")', js)
        self.assertIn('frame.src = "/docs?embedded=1"', js)

    # Verificamos los contratos de presentación compacta de Inicio y Swagger.
    def test_compact_home_and_swagger_presentation(self):
        static = ROOT / "servicios/consola-s08/ui/static"
        shared = (static / "styles.css").read_text()
        css = (static / "swagger-theme.css").read_text()
        js = (static / "app.js").read_text()
        self.assertIn("#main #home-view .dashboard-table { table-layout:fixed", shared)
        # Comprobamos las reglas efectivas de cada esquema, sin depender de comentarios CSS.
        import re
        rule = r"#main #home-view \.dashboard-table \{([^}]+)\}"
        common = re.findall(rule, shared)
        self.assertEqual(len(common), 1)
        self.assertIn("min-width:0", common[0])
        self.assertIn("max-width:100%", common[0])
        self.assertNotIn("min-width:1200px", common[0])
        for name, expected in (("nl-resource-table", (29, 18, 53)),
                               ("nl-probe-table", (26, 18, 17, 22, 17)),
                               ("nl-service-table", (40, 30, 30))):
            selector = re.escape(f"#main #home-view .{name} :is(th,td):nth-child(")
            matches = re.findall(selector + r"(\d+)\)\s*\{\s*width:(\d+)%;\s*\}", shared)
            widths = [(int(index), int(width)) for index, width in matches]
            self.assertEqual(widths, list(enumerate(expected, 1)))
            self.assertEqual(sum(width for _, width in widths), 100)
        # Contrastamos el esquema CSS con los encabezados reales.
        html = (static.parent / "index.html").read_text()
        table = re.search(
            r'<table class="dashboard-table nl-service-table">(.*?)</table>',
            html, re.S
        )
        self.assertIsNotNone(table)
        headers = re.findall(
            r'<th scope="col">([^<]+)</th>', table.group(1)
        )
        self.assertEqual(headers, [
            "Componente", "Versión", "Última actualización"
        ])
        self.assertNotIn(
            "box-shadow:inset 2px 0 0 currentColor", shared
        )
        self.assertIn(
            "#main #home-view .nl-service-table { width:100%; min-width:0;",
            shared
        )
        self.assertIn(".nl-status-chip { display:inline-flex", shared)
        self.assertIn("#main #home-view .dashboard-table td[data-state] { box-shadow:none; }", shared)
        self.assertIn('marker.className="nl-status-chip"', js)
        self.assertIn(".netlab-docs-grid > .netlab-docs-servers", css)
        self.assertIn(".opblock .opblock-section-header { min-height:0", css)
        self.assertIn('"Try it out":"Probar consulta"', js)
        self.assertIn('"Servers":"Servidores"', js)
        self.assertIn('element.closest("pre,code,input,textarea,select', js)
        self.assertIn("swaggerObserver?.disconnect()", js)
        self.assertIn('Object.hasOwn(swaggerLabels,label)', js)
        self.assertIn("doc.createTreeWalker(element,4)", js)
        self.assertIn(".responses-inner thead td", js)
        self.assertIn(".opblock-section-header .tab-header", js)
        self.assertIn("node.parentElement?.closest(excluded)", js)
        self.assertIn('"Submit":"Enviar prueba"', js)
        self.assertIn('"Read Job":"Consultar prueba"', js)
        for label in ('"Me":"Identidad actual"', '"Resume":"Reanudar sesión"',
                      '"Record Activity":"Registrar actividad"', '"Continue Session":"Continuar sesión"',
                      '"Operator Check":"Verificar rol de operador"', '"History":"Históricos"',
                      '"List Catalog":"Consultar catálogo"', '"Probe":"Consultar recurso"'):
            self.assertIn(label, js)
        self.assertIn('section.models button', js)
        self.assertIn('"Expand all":"Expandir todo"', js)
        self.assertIn('.model-box,.model-title', js)

    def test_no_arbitrary_destination(self):
        with self.assertRaises(ValueError):
            swagger_assets.download("https://example.invalid/file", 10)


# Contrastamos el acceso del operador al explorador con las rutas realmente publicadas.
@unittest.skipUnless(all(importlib.util.find_spec(x) for x in ("fastapi", "httpx", "pydantic"))
                     and os.geteuid() != 0, "API autenticada sin root")
# Comprobamos acceso exclusivo del operador y documentación de rutas realmente registradas.
class DocsTests(unittest.TestCase):
    def test_catalog_covers_all_registered_modes(self):
        # Instanciamos las dos generaciones sobre bases temporales, sin sockets ni ejecutores reales.
        from netlab360_s08_docs import storage, identity_storage, docs_http
        from netlab360_s08_docs.main import create_app
        methods = {"get", "post", "put", "patch", "delete", "head", "options"}
        # Aislamos el almacenamiento y los transportes de la aplicación para
        # contrastar los esquemas API sin ejecutar intervenciones.
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "estado"
            storage.initialize(directory)
            storage.migrate(directory)
            def forbidden_transport(*args, **kwargs):
                raise AssertionError("No se permiten ejecuciones en esta prueba")
            # Aislamos la configuración ambiental y habilitamos los transportes
            # exclusivamente mediante sustitutos que prohíben cualquier ejecución.
            with patch.dict(os.environ, {"NETLAB360_S08_SUPERVISED_RFC": "0"}):
                legacy = create_app(directory, job_transport=forbidden_transport)
                legacy_rfc = create_app(
                    directory, job_transport=forbidden_transport,
                    rfc_transport=forbidden_transport
                )
                storage.migrate_v3(directory)
                identity_storage.migrate_v4(directory)
                key = os.urandom(32)
                modern = create_app(
                    directory, identity_key=key,
                    job_transport=forbidden_transport
                )
                modern_rfc = create_app(
                    directory, identity_key=key,
                    job_transport=forbidden_transport,
                    rfc_transport=forbidden_transport
                )

            def operations(app):
                return {
                    (method, path)
                    for path, entries in app.openapi()["paths"].items()
                    for method in entries if method in methods
                }

            # El catálogo debe cubrir las rutas opcionales sin simular su ejecución.
            optional = {
                ("get", "/api/v1/rfcs/audit"),
                ("get", "/api/v1/rfcs/requests"),
                ("post", "/api/v1/rfcs/requests"),
                ("get", "/api/v1/rfcs/requests/{rid}"),
                ("post", "/api/v1/rfcs/requests/{rid}/cancel")
            }

            for base_app, supervised_app in (
                (legacy, legacy_rfc), (modern, modern_rfc)
            ):
                base_routes = operations(base_app)
                supervised_routes = operations(supervised_app)
                self.assertTrue(optional.isdisjoint(base_routes))
                self.assertEqual(supervised_routes - base_routes, optional)
                self.assertFalse(base_routes - supervised_routes)

            observed = set().union(
                *(operations(app) for app in (
                    legacy, legacy_rfc, modern, modern_rfc
                ))
            )
            self.assertEqual(observed, set(docs_http.OPERATION_SUMMARIES))
            self.assertEqual(len(observed), 79)
            self.assertIn(('get', '/api/v1/technology'), observed)
            for summary in docs_http.OPERATION_SUMMARIES.values():
                self.assertTrue(summary.strip())
                self.assertNotIn(summary, ("Detail", "Center", "Security Center", "Context"))

    def test_operator_only_and_actual_routes(self):
        # Verificamos el esquema HTTP autorizado y las restricciones del explorador de consultas.
        from fastapi.testclient import TestClient
        from netlab360_s08_docs import storage, security, sessions
        from netlab360_s08_docs.main import create_app
        # Preparamos identidades sintéticas y rutas documentales para
        # comprobar el acceso al explorador según permisos.
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "estado"
            storage.initialize(directory)
            storage.migrate(directory)
            security.create_user(directory, "viewer", "synthetic test phrase only", "VIEWER")
            security.create_user(directory, "operator", "synthetic test phrase only", "OPERATOR")
            app = create_app(directory)
            routes = ("/docs", "/docs?embedded=1", "/openapi.json", "/docs/init.js",
                      "/docs/theme.css", "/docs/assets/swagger-ui.css")
            # Contrastamos las respuestas sin sesión, con VIEWER y con
            # OPERATOR, incluida la disponibilidad de los recursos Swagger.
            with TestClient(app, base_url="http://127.0.0.1:9140") as client:
                for route in routes:
                    self.assertEqual(client.get(route).status_code, 401)
                client.cookies.set("netlab360_session", sessions.issue(directory, "viewer")["token"])
                for route in routes:
                    self.assertEqual(client.get(route).status_code, 403)
                client.cookies.set("netlab360_session", sessions.issue(directory, "operator")["token"])
                entry = client.get("/docs", follow_redirects=False)
                self.assertEqual((entry.status_code, entry.headers["location"]), (303, "/debug?tab=docs"))
                self.assertEqual(client.get("/docs?embedded=1").status_code, 503)
                self.assertEqual(client.get("/docs?embedded=other").status_code, 400)
                shell = client.get("/debug?tab=docs")
                self.assertEqual(shell.status_code, 200)
                self.assertIn('id="swagger-host"', shell.text)
                self.assertIn("frame-src 'self'", shell.headers["content-security-policy"])
                self.assertNotIn("frame-src", client.get("/home").headers["content-security-policy"])
                schema = client.get("/openapi.json").json()
                from netlab360_s08_docs.docs_http import OPERATION_SUMMARIES
                for path, operations in schema["paths"].items():
                    for method, operation in operations.items():
                        if method in ("get", "post", "put", "patch", "delete", "head", "options"):
                            self.assertEqual(operation["summary"], OPERATION_SUMMARIES[(method, path)])
                            for response in operation.get("responses", {}).values():
                                self.assertNotIn(response.get("description"), ("Successful Response", "Validation Error"))
                self.assertIn("get", schema["paths"]["/api/v1/alerts"])
                self.assertIn("post", schema["paths"]["/api/v1/auth/login"])
                self.assertNotIn("delete", schema["paths"]["/api/v1/alerts"])
                self.assertNotIn("/docs", schema["paths"])
                self.assertNotIn("/debug", schema["paths"])
                self.assertEqual(schema["servers"], [{"url": "/"}])
                self.assertEqual(schema["paths"]["/api/v1/alerts"]["get"]["security"], [{"SessionCookie": []}])
                self.assertNotIn("security", schema["paths"]["/healthz"]["get"])
                self.assertIn("no ejecutable", schema["paths"]["/api/v1/auth/login"]["post"]["description"])
                params = schema["paths"]["/api/v1/history/{group}/{window}"]["get"]["parameters"]
                options = {item["name"]: item["schema"]["enum"] for item in params}
                self.assertEqual(set(options["group"]), {"collection", "routers", "wan", "vlan"})
                self.assertEqual(set(options["window"]), {"5m", "15m", "1h"})
                self.assertEqual(schema["paths"]["/api/v1/alerts"]["get"]["tags"], ["Observabilidad"])
                init = client.get("/docs/init.js").text
                self.assertIn('supportedSubmitMethods: ["get"]', init)
                self.assertIn("validatorUrl: null", init)
                self.assertIn("url.origin !== location.origin", init)
                self.assertEqual(client.get("/docs/assets/unknown").status_code, 404)
                with patch.object(swagger_assets, "asset", return_value=b"local"):
                    response = client.get("/docs?embedded=1")
                    self.assertEqual(response.status_code, 200)
                    self.assertIn("swagger-ui-bundle.js", response.text)
                    self.assertNotIn("https://", response.text)
                    self.assertIn("connect-src 'self'", response.headers["content-security-policy"])
                    self.assertIn("frame-ancestors 'self'", response.headers["content-security-policy"])
                    theme = client.get("/docs/theme.css")
                    self.assertEqual(theme.status_code, 200)
                    self.assertIn(".authorization__btn", theme.text)
                    self.assertIn("var(--text)", theme.text)
                    self.assertEqual(client.get("/docs/assets/swagger-ui.css").content, b"local")
                self.assertEqual(client.post("/api/v1/alerts").status_code, 405)
                self.assertEqual(client.get("/api/v1/auth/me").json()["role"], "OPERATOR")
                self.assertEqual(client.get("/healthz").status_code, 200)
                self.assertEqual(client.get("/api/v1/history/not-allowed/5m").status_code, 400)
