"""Pruebas del lector RCA y su exposición HTTP autenticada."""

from copy import deepcopy
from datetime import timedelta
import importlib.util
import os
from pathlib import Path
import stat
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(ROOT / "scripts/s07"))
sys.path.insert(0, str(ROOT / "scripts/s08"))

from test_s08_rca_contract import fixture

import contrato_rca as original_contract

PACKAGE = "netlab360_s08_rca_api_test"

directory = ROOT / "servicios/consola-s08/api"

spec = importlib.util.spec_from_file_location(
    PACKAGE,
    directory / "__init__.py",
    submodule_search_locations=[str(directory)]
)

module = importlib.util.module_from_spec(spec)

sys.modules[PACKAGE] = module

spec.loader.exec_module(module)

before_path = list(sys.path)

from netlab360_s08_rca_api_test import rca_reader as reader

after_path = list(sys.path)

AVAILABLE = all(
    importlib.util.find_spec(name) is not None
    for name in (
        "fastapi", "pydantic", "httpx", "uvicorn"
    )
)

if AVAILABLE:

    from fastapi.testclient import TestClient

    from netlab360_s08_rca_api_test.main import create_app

    from netlab360_s08_rca_api_test import (
        storage, security
    )


def snapshot():

    return original_contract.build(fixture())


# Contrastamos importación aislada, calidad temporal y procedencia de snapshots.
class RcaReaderTests(unittest.TestCase):

    def test_isolated_contract_import(self):

        self.assertEqual(before_path, after_path)

        self.assertIsNot(
            reader.contract, original_contract
        )

        self.assertEqual(
            reader.contract.MAX_BYTES,
            original_contract.MAX_BYTES
        )

        value = snapshot()

        self.assertEqual(
            reader.contract.validate(
                original_contract.canonical(value)
            ),
            value
        )

    def test_clean_isolated_subprocess(self):
        """Validar el lector sin rutas heredadas de los fixtures."""
        import subprocess

        from adaptadores_noc import METHODS
        from test_s07_adaptadores_noc import ia

        baseline = snapshot()

        missing = original_contract.build(
            fixture(transport="UNAVAILABLE")
        )

        payload = ia()
        payload["source"] = original_contract.INFERENCE_SOURCE

        payload["routes"]["HQ_A_S1"].update(
            methods={method: "DEGRADED" for method in METHODS},
            state="UNKNOWN",
            consensus="DEGRADED",
            reason="DEGRADATION_INDICATION_UNCONFIRMED"
        )

        degraded = original_contract.build(fixture(payload))

        cases = {
            "baseline": baseline,
            "missing": missing,
            "degraded": degraded,
        }

        self.assertEqual(
            len(degraded["candidate_incidents"]), 1
        )

        child = """
import importlib.util
import json
from pathlib import Path
import sys

root = Path(sys.argv[1])
directory = root / "servicios/consola-s08/api"
package = "netlab360_clean_rca_test"

names = {
    "adquisicion_integrada", "adaptador_frr",
    "adaptadores_noc", "adaptador_prometheus",
    "contrato_eventos", "contrato_incidentes",
    "almacen_eventos", "contexto_rca",
    "correlacion_evidencias", "diagnostico_rca",
    "contrato_rca",
}

before = list(sys.path)

assert str(root / "scripts/s07") not in sys.path
assert str(root / "scripts/s08") not in sys.path
assert not names.intersection(sys.modules)

spec = importlib.util.spec_from_file_location(
    package,
    directory / "__init__.py",
    submodule_search_locations=[str(directory)],
)

module = importlib.util.module_from_spec(spec)
sys.modules[package] = module
spec.loader.exec_module(module)

reader = __import__(
    package + ".rca_reader",
    fromlist=["rca_reader"]
)

cases = json.load(sys.stdin)

for name, original in cases.items():
    result = reader.contract.validate(
        reader.contract.canonical(original)
    )

    assert result == original, name

    response = reader.response(
        result, "OK", result["evaluated_at_utc"]
    )

    assert response["network_mutations_authorized"] is False
    assert response["root_cause"] is None
    assert response["confirmed_incidents"] == 0

assert cases["baseline"]["candidate_incidents"] == []
assert cases["missing"]["diagnosis"]["coverage_gaps"]
assert len(cases["degraded"]["candidate_incidents"]) == 1
assert cases["degraded"]["candidate_incidents"][0]["confirmed"] is False

assert sys.path == before
assert not names.intersection(sys.modules)

print("CLEAN_ISOLATED_CASES=3/3")
"""

        with tempfile.TemporaryDirectory() as working:
            result = subprocess.run(
                [
                    sys.executable, "-I", "-B",
                    "-c", child, str(ROOT)
                ],
                input=original_contract.canonical(cases),
                capture_output=True,
                cwd=working,
                timeout=30,
                check=False
            )

        self.assertEqual(
            result.returncode, 0,
            result.stderr.decode("utf-8", errors="replace")
        )

        self.assertIn(
            b"CLEAN_ISOLATED_CASES=3/3",
            result.stdout
        )

    # Contrastamos el resultado reciente y sus límites de autoridad sin atribuir causa raíz no confirmada.
    def test_recent_response(self):

        value = snapshot()

        result = reader.response(
            value, "OK",
            value["evaluated_at_utc"]
        )

        self.assertEqual(
            result["status"], "RECENT_WINDOW"
        )

        self.assertTrue(
            result["usable_as_current"]
        )

        self.assertEqual(
            result["current_diagnosis"],
            value["diagnosis"]
        )

        self.assertEqual(
            result["snapshot"], value
        )

        self.assertEqual(
            result["confirmed_incidents"], 0
        )

        self.assertIsNone(result["root_cause"])

        self.assertFalse(
            result["network_mutations_authorized"]
        )

    # Una observación histórica conserva su procedencia pero no se utiliza como diagnóstico actual.
    def test_historical_result_not_current(self):

        value = snapshot()

        checked = (
            reader.events.utc(value["evaluated_at_utc"])
            + timedelta(seconds=61)
        ).isoformat()

        result = reader.response(
            value, "OK", checked
        )

        self.assertEqual(
            result["status"], "HISTORICAL"
        )

        self.assertFalse(
            result["usable_as_current"]
        )

        self.assertIsNone(
            result["current_diagnosis"]
        )

        self.assertEqual(
            result["snapshot"], value
        )

    # Impedimos que un resultado futuro aparezca como diagnóstico vigente.
    def test_future_result_not_exposed(self):

        value = snapshot()

        checked = (
            reader.events.utc(value["evaluated_at_utc"])
            - timedelta(seconds=1)
        ).isoformat()

        result = reader.response(
            value, "OK", checked
        )

        self.assertEqual(
            result["status"], "FUTURE"
        )

        self.assertIsNone(result["snapshot"])
        self.assertIsNone(result["current_diagnosis"])
        self.assertFalse(result["usable_as_current"])

    # Comprobamos que fuentes ausentes o inválidas no generan un diagnóstico ficticio.
    def test_missing_and_invalid_sources(self):

        for status in (
            "NOT_STARTED", "UNAVAILABLE", "INVALID"
        ):

            # Contrastamos las respuestas del lector ante estados no
            # disponibles sin convertirlos en observaciones válidas.
            with self.subTest(status=status):

                result = reader.response(
                    None, status,
                    "2026-01-01T00:00:00Z"
                )

                self.assertEqual(
                    result["status"], status
                )

                self.assertEqual(
                    result["infrastructure_state"],
                    "UNKNOWN"
                )

                self.assertIsNone(result["snapshot"])
                self.assertIsNone(result["current_diagnosis"])

    # Comprobamos permisos, propietario, tipo de archivo y rechazo de enlaces.
    def test_directory_metadata(self):

        info = {
            "st_mode": stat.S_IFDIR | 0o750,
            "st_uid": 0,
            "st_gid": 42,
        }

        reader.check_directory(
            SimpleNamespace(**info), 42
        )

        # Rechazamos directorios con propietario, grupo o tipo incompatibles
        # con la custodia protegida.
        for key, value in (
            ("st_uid", 1000),
            ("st_gid", 43),
            ("st_mode", stat.S_IFDIR | 0o770),
            ("st_mode", stat.S_IFLNK | 0o750),
        ):

            with self.assertRaises(ValueError):

                reader.check_directory(
                    SimpleNamespace(
                        **{**info, key: value}
                    ),
                    42
                )

    # Rechazamos archivos cuyos metadatos no cumplen los requisitos del lector protegido.
    def test_file_metadata(self):

        info = {
            "st_mode": stat.S_IFREG | 0o640,
            "st_uid": 0,
            "st_gid": 42,
            "st_nlink": 1,
            "st_size": 1024,
        }

        reader.check_file(
            SimpleNamespace(**info), 42
        )

        # Contrastamos archivos con enlaces, tamaños, propietarios y modos
        # incompatibles con el contrato del lector.
        for key, value in (
            ("st_uid", 1000),
            ("st_gid", 43),
            ("st_nlink", 2),
            ("st_size", 0),
            ("st_size", reader.MAX_BYTES + 1),
            ("st_mode", stat.S_IFREG | 0o660),
            ("st_mode", stat.S_IFIFO | 0o640),
        ):

            with self.assertRaises(ValueError):

                reader.check_file(
                    SimpleNamespace(
                        **{**info, key: value}
                    ),
                    42
                )

    # Verificamos la lectura del archivo esperado y el rechazo de enlaces simbólicos.
    def test_file_read_and_symlink_rejection(self):

        value = snapshot()

        # Preparamos un directorio temporal para comprobar la adquisición del
        # corte RCA fuera de las rutas operacionales.
        with tempfile.TemporaryDirectory() as tmp:

            directory = Path(tmp)

            file = directory / reader.FILENAME

            # Aislamos las comprobaciones de custodia para evaluar el
            # comportamiento del lector ante archivos controlados.
            with patch.object(
                reader, "DIRECTORY", directory
            ), patch.object(
                reader, "check_directory"
            ), patch.object(
                reader, "check_file"
            ):

                file.write_bytes(
                    original_contract.canonical(value)
                )

                self.assertEqual(
                    reader.read_snapshot(), value
                )

                file.unlink()

                self.assertEqual(
                    reader.fetch_snapshot(),
                    (None, "NOT_STARTED")
                )

                target = directory / "target.json"

                target.write_bytes(
                    original_contract.canonical(value)
                )

                file.symlink_to(target)

                self.assertEqual(
                    reader.fetch_snapshot(),
                    (None, "INVALID")
                )

    # Rechazamos datos manipulados o ambiguos sin exponer resultados anteriores.
    def test_tampered_snapshot_rejected(self):

        value = deepcopy(snapshot())

        value["network_mutations_authorized"] = True

        # Serializamos un corte RCA canónico para contrastar su lectura
        # mediante un archivo temporal.
        with tempfile.TemporaryDirectory() as tmp:

            directory = Path(tmp)

            (directory / reader.FILENAME).write_bytes(
                original_contract.canonical(value)
            )

            with patch.object(
                reader, "DIRECTORY", directory
            ), patch.object(
                reader, "check_directory"
            ), patch.object(
                reader, "check_file"
            ):

                self.assertEqual(
                    reader.fetch_snapshot(),
                    (None, "INVALID")
                )

    # Rechazamos claves duplicadas para evitar interpretaciones ambiguas de la publicación.
    def test_duplicate_json_rejected(self):

        with tempfile.TemporaryDirectory() as tmp:

            directory = Path(tmp)

            (directory / reader.FILENAME).write_bytes(
                b'{"schema":"a","schema":"b"}'
            )

            with patch.object(
                reader, "DIRECTORY", directory
            ), patch.object(
                reader, "check_directory"
            ), patch.object(
                reader, "check_file"
            ):

                self.assertEqual(
                    reader.fetch_snapshot(),
                    (None, "INVALID")
                )

    def test_permission_denied(self):

        with patch.object(
            reader, "read_snapshot",
            side_effect=PermissionError
        ):

            self.assertEqual(
                reader.fetch_snapshot(),
                (None, "UNAVAILABLE")
            )


# Verificamos el acceso HTTP al RCA y sus resultados de solo lectura con credenciales sintéticas y fuentes sustituidas.
@unittest.skipUnless(
    AVAILABLE and os.geteuid() != 0,
    "API S08 con dependencias y usuario sin root"
)
# Ejercitamos las rutas autenticadas con fuentes de prueba y sin acciones de red.
class RcaHttpTests(unittest.TestCase):

    ORIGIN = "http://127.0.0.1:9140"
    ROUTE = "/api/v1/rca"
    PASSWORD = "synthetic test phrase only"

    # Preparamos recursos temporales compartidos para las pruebas de la API RCA.
    @classmethod
    def setUpClass(cls):

        temp = tempfile.TemporaryDirectory()

        cls.addClassCleanup(temp.cleanup)

        cls.directory = Path(temp.name) / "estado"

        storage.initialize(cls.directory)
        storage.migrate(cls.directory)

        security.create_user(
            cls.directory, "viewer",
            cls.PASSWORD, "VIEWER"
        )

        security.create_user(
            cls.directory, "operator",
            cls.PASSWORD, "OPERATOR"
        )

    def setUp(self):

        self.client = TestClient(
            create_app(self.directory),
            base_url=self.ORIGIN
        )

        self.addCleanup(self.client.close)

    def login(self, username):

        result = self.client.post(
            "/api/v1/auth/login",
            json={
                "username": username,
                "password": self.PASSWORD,
            },
            headers={"Origin": self.ORIGIN}
        )

        self.assertEqual(result.status_code, 200)

    def result(self):

        value = snapshot()

        return reader.response(
            value, "OK", value["evaluated_at_utc"]
        )

    def test_anonymous_denied_before_read(self):

        with patch.object(reader, "collect") as collect:

            result = self.client.get(self.ROUTE)

            self.assertEqual(result.status_code, 401)

            collect.assert_not_called()

    # Comprobamos la lectura del diagnóstico por un visor autenticado sin modificar su contenido.
    def test_viewer_read(self):

        self.login("viewer")

        with patch.object(
            reader, "collect", return_value=self.result()
        ) as collect:

            result = self.client.get(self.ROUTE)

            collect.assert_called_once_with()

        self.assertEqual(result.status_code, 200)

        self.assertEqual(result.json(), self.result())

        self.assertEqual(
            result.headers["cache-control"], "no-store"
        )

    # Comprobamos que el operador autenticado pueda consultar un resultado RCA reciente, sin ejecutar acciones de red.
    def test_operator_read(self):

        self.login("operator")

        with patch.object(
            reader, "collect", return_value=self.result()
        ):

            result = self.client.get(self.ROUTE)

        self.assertEqual(result.status_code, 200)

        self.assertEqual(
            result.json()["status"], "RECENT_WINDOW"
        )

    # Impedimos que parámetros arbitrarios provoquen una consulta del proveedor.
    def test_query_rejected_before_read(self):

        self.login("viewer")

        # Rechazamos parámetros de consulta arbitrarios antes de acceder al
        # proveedor RCA.
        with patch.object(reader, "collect") as collect:

            for query in (
                "?source=FRR",
                "?path=/etc/passwd",
                "?command=denied",
                "?refresh=true",
            ):

                result = self.client.get(
                    self.ROUTE + query
                )

                self.assertEqual(
                    result.status_code, 400
                )

            collect.assert_not_called()

    # Verificamos la frontera de solo lectura y la sanitización de errores.
    def test_mutating_methods_rejected(self):

        self.login("operator")

        # Comprobamos que los métodos HTTP mutadores no puedan activar la
        # adquisición de diagnóstico.
        with patch.object(reader, "collect") as collect:

            for method in (
                "POST", "PUT", "PATCH", "DELETE"
            ):

                result = self.client.request(
                    method, self.ROUTE
                )

                self.assertEqual(
                    result.status_code, 405
                )

            collect.assert_not_called()

    # Un error interno se comunica como indisponibilidad sin divulgar detalles privados.
    def test_internal_error_redacted(self):

        self.login("viewer")

        with patch.object(
            reader, "collect",
            side_effect=RuntimeError("PRIVATE_MARKER")
        ):

            result = self.client.get(self.ROUTE)

        self.assertEqual(result.status_code, 503)

        self.assertNotIn(
            "PRIVATE_MARKER", result.text
        )

    # La ausencia de publicación RCA no constituye evidencia de un fallo de red.
    def test_missing_snapshot_is_not_fault(self):

        self.login("viewer")

        result = reader.response(
            None, "NOT_STARTED",
            "2026-01-01T00:00:00Z"
        )

        with patch.object(
            reader, "collect", return_value=result
        ):

            observed = self.client.get(self.ROUTE)

        self.assertEqual(observed.status_code, 200)

        self.assertEqual(
            observed.json()["status"], "NOT_STARTED"
        )

        self.assertEqual(
            observed.json()["infrastructure_state"],
            "UNKNOWN"
        )

    # Verificamos que la ruta documentada es GET y exige autenticación.
    def test_openapi_authenticated_get(self):

        self.login("operator")

        result = self.client.get("/openapi.json")

        self.assertEqual(result.status_code, 200)

        operations = result.json()["paths"][self.ROUTE]

        self.assertEqual(set(operations), {"get"})

        self.assertEqual(
            operations["get"]["security"],
            [{"SessionCookie": []}]
        )

        self.assertEqual(
            operations["get"]["tags"],
            ["Diagnóstico y consulta asesora"]
        )

    def test_bootstrap_route_absent(self):

        with TestClient(
            create_app(), base_url=self.ORIGIN
        ) as client:

            self.assertEqual(
                client.get(self.ROUTE).status_code, 404
            )


if __name__ == "__main__":

    unittest.main()
