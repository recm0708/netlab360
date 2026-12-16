"""Validación del contrato asesor, transporte y seguridad HTTP."""

from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
import json
import os
import shutil
import subprocess
import unittest

import test_s08_rca_api as base
from test_s08_intent_contract import observations
from test_s08_rca_contract import fixture

import contrato_aiops as contract
import contrato_intent as intent
import contrato_rca as rca

from netlab360_s08_rca_api_test import aiops_reader as reader

ROOT = Path(__file__).resolve().parents[1]


def normal():
    snapshot, costs = observations()
    value = intent.build(snapshot, costs)
    return snapshot, value


def projection():
    snapshot, value = normal()
    return contract.compose(
        snapshot, "OK", value, "OK",
        value["evaluated_at_utc"]
    )


# Contrastamos las proyecciones RCA e intención con fuentes sintéticas, ausentes o incoherentes.
class AiopsContractTests(unittest.TestCase):

    def test_baseline(self):
        value = projection()

        self.assertEqual(value["status"], "RECENT_WINDOW")
        self.assertEqual(value["intent_status"], "RECENT_WINDOW")
        self.assertEqual(len(value["cut"]["evidence"]), 58)
        self.assertEqual(value["cut"]["candidates"], [])
        self.assertEqual(value["cut"]["hypotheses"], [])

        self.assertEqual(
            value["cut"]["recommendations"]["decision"],
            "NO_INTERVENTION"
        )

        self.assertEqual(
            value["intent"]["evaluation"]["cost_counts"],
            {"COMPLIANT": 8}
        )

        self.assertEqual(value["catalog"]["read_only"], 10)
        self.assertEqual(value["catalog"]["blocked_changes"], 1)

        self.assertFalse(value["network_mutations_authorized"])
        self.assertFalse(value["approval_granted"])
        self.assertGreater(value["valid_for_ms"], 0)
        self.assertGreater(value["intent_valid_for_ms"], 0)

    def test_intent_absent_preserves_rca(self):

        snapshot, value = normal()

        result = contract.compose(
            snapshot,"OK",None,"NOT_STARTED",
            value["evaluated_at_utc"]
        )

        self.assertEqual(result["status"], "RECENT_WINDOW")
        self.assertEqual(result["intent_status"], "NOT_STARTED")
        self.assertIsNotNone(result["cut"])
        self.assertIsNone(result["intent"])

    # Comprobamos que un corte histórico tiene vigencia cero tanto en RCA como en intención.
    def test_historical(self):

        snapshot, value = normal()

        stamp = (
            reader.rca.events.utc(value["evaluated_at_utc"])
            + timedelta(seconds=120)
        ).isoformat()

        result = contract.compose(
            snapshot,"OK",value,"OK",stamp
        )

        self.assertEqual(result["status"], "HISTORICAL")
        self.assertEqual(result["intent_status"], "HISTORICAL")
        self.assertEqual(result["valid_for_ms"], 0)
        self.assertEqual(result["intent_valid_for_ms"], 0)

    # Contrastamos cortes RCA e Intent distintos; impedimos exponer una evaluación que no corresponde al mismo conjunto de evidencia.
    def test_cut_mismatch(self):

        snapshot, value = normal()

        missing = rca.build(
            fixture(transport="UNAVAILABLE")
        )

        result = contract.compose(
            missing,"OK",value,"OK",
            value["evaluated_at_utc"]
        )

        self.assertEqual(result["intent_status"], "CUT_MISMATCH")
        self.assertIsNone(result["intent"])

    def test_missing_rca(self):

        _, value = normal()

        result = contract.compose(
            None,"NOT_STARTED",value,"OK",
            value["evaluated_at_utc"]
        )

        self.assertIsNone(result["cut"])
        self.assertIsNone(result["intent"])
        self.assertEqual(result["intent_status"], "NO_RCA")

    # Impedimos que una observación fechada en el futuro se publique como diagnóstico actual.
    def test_future_not_exposed(self):

        snapshot,value = normal()

        stamp = (
            reader.rca.events.utc(snapshot["evaluated_at_utc"])
            - timedelta(seconds=1)
        ).isoformat()

        result = contract.compose(
            snapshot,"OK",value,"OK",stamp
        )

        self.assertEqual(result["status"], "FUTURE")
        self.assertIsNone(result["cut"])
        self.assertIsNone(result["intent"])

    def test_forged_intent_rejected(self):

        snapshot,value = normal()
        value["approval_granted"] = True

        with self.assertRaises(ValueError):
            contract.compose(
                snapshot,"OK",value,"OK",
                value["evaluated_at_utc"]
            )

    # Una inferencia degradada puede aportar hipótesis, pero no confirma incidentes ni causa raíz.
    def test_degraded_inference_is_unconfirmed(self):

        from adaptadores_noc import METHODS
        from test_s07_adaptadores_noc import ia

        payload = ia()
        payload["source"] = rca.INFERENCE_SOURCE

        payload["routes"]["HQ_A_S1"].update(
            methods={method:"DEGRADED" for method in METHODS},
            state="UNKNOWN",
            consensus="DEGRADED",
            reason="DEGRADATION_INDICATION_UNCONFIRMED"
        )

        snapshot = rca.build(fixture(payload))

        result = contract.compose(
            snapshot,"OK",None,"NOT_STARTED",
            snapshot["evaluated_at_utc"]
        )

        self.assertTrue(result["cut"]["candidates"])
        self.assertTrue(result["cut"]["hypotheses"])

        for row in result["cut"]["candidates"]:
            self.assertFalse(row["confirmed"])

        self.assertEqual(result["confirmed_incidents"], 0)
        self.assertIsNone(result["root_cause"])

        self.assertTrue(
            result["cut"]["recommendations"]["recommendations"]
        )

    # Verificamos lectura aislada, errores de transporte y permisos.
    def test_isolated_reader(self):

        snapshot,value = normal()

        before = reader.contract.compose(
            snapshot,"OK",value,"OK",
            value["evaluated_at_utc"]
        )

        self.assertEqual(before, projection())

        self.assertIsNot(reader.contract, contract)

    def test_invalid_transport(self):

        with self.assertRaises(ValueError):
            contract.compose(
                None,"UNKNOWN",None,"NOT_STARTED",
                "2026-11-24T03:00:02Z"
            )

    # Diferenciamos ausencia de publicación, denegación de acceso y contenido inválido al consultar Intent.
    def test_file_absence_and_permission(self):

        for error, status in (
            (FileNotFoundError,"NOT_STARTED"),
            (PermissionError,"UNAVAILABLE"),
            (ValueError,"INVALID"),
        ):

            with patch.object(
                reader,"read_intent",side_effect=error
            ):

                self.assertEqual(
                    reader.fetch_intent(),(None,status)
                )


# Verificamos autenticación, consultas permitidas, errores redactados y ausencia de autoridad en el contrato HTTP.
@unittest.skipUnless(
    base.AVAILABLE and os.geteuid() != 0,
    "API S08 con dependencias y usuario sin root"
)
# Comprobamos autenticación, roles, restricciones HTTP y sanitización de errores.
class AiopsHttpTests(unittest.TestCase):

    ORIGIN = base.RcaHttpTests.ORIGIN
    PASSWORD = base.RcaHttpTests.PASSWORD
    ROUTE = "/api/v1/aiops"

    @classmethod
    def setUpClass(cls):
        base.RcaHttpTests.setUpClass.__func__(cls)

    def setUp(self):
        base.RcaHttpTests.setUp(self)

    def login(self,username):
        base.RcaHttpTests.login(self,username)

    def test_anonymous(self):

        with patch.object(reader,"collect") as collect:

            self.assertEqual(
                self.client.get(self.ROUTE).status_code,401
            )

            collect.assert_not_called()

    # Comprobamos la consulta autorizada por perfil sin habilitar mutaciones de red.
    def test_roles(self):

        for role in ("viewer","operator"):

            self.login(role)

            with patch.object(
                reader,"collect",return_value=projection()
            ):

                response = self.client.get(self.ROUTE)

            self.assertEqual(response.status_code,200)
            self.assertFalse(
                response.json()["network_mutations_authorized"]
            )
            self.assertEqual(
                response.headers["cache-control"],"no-store"
            )

    # Rechazamos parámetros y métodos no registrados antes de invocar la adquisición.
    def test_parameters_and_methods(self):

        self.login("operator")

        # Verificamos el rechazo de parámetros y métodos no autorizados antes
        # de consultar el proveedor AIOps.
        with patch.object(reader,"collect") as collect:

            for query in ("?path=x","?command=x","?refresh=true"):

                self.assertEqual(
                    self.client.get(self.ROUTE+query).status_code,
                    400
                )

            for method in ("POST","PUT","PATCH","DELETE"):

                self.assertEqual(
                    self.client.request(method,self.ROUTE).status_code,
                    405
                )

            collect.assert_not_called()

    def test_internal_error_redacted(self):

        self.login("viewer")

        with patch.object(
            reader,"collect",
            side_effect=RuntimeError("PRIVATE_TEST_MARKER")
        ):

            result = self.client.get(self.ROUTE)

        self.assertEqual(result.status_code,503)
        self.assertNotIn("PRIVATE_TEST_MARKER",result.text)

    # Verificamos la descripción de la ruta y su ausencia en el modo de arranque sin sesión.
    def test_openapi_and_bootstrap(self):

        self.login("operator")

        result = self.client.get("/openapi.json")

        self.assertEqual(result.status_code,200)

        schema = result.json()

        self.assertEqual(
            set(schema["paths"][self.ROUTE]),{"get"}
        )

        self.assertEqual(
            schema["paths"][self.ROUTE]["get"]["security"],
            [{"SessionCookie":[]}]
        )

        app = base.create_app()

        self.assertNotIn(
            self.ROUTE,{route.path for route in app.routes}
        )


# Contrastamos la proyección, la invalidación de cortes y el ciclo de presentación en el navegador.
@unittest.skipUnless(shutil.which("node"),"Node requerido")
# Contrastamos la presentación y la caducidad sin conceder operaciones activas.
class AiopsVisualTests(unittest.TestCase):

    def test_browser_projection_and_expiration(self):

        script = r"""
const fs=require("node:fs");
const vm=require("node:vm");
const assert=require("node:assert/strict");

const context=vm.createContext({});

vm.runInContext(
  fs.readFileSync(process.argv[1],"utf8"),
  context
);

const model=context.NetlabAiops;
const data=JSON.parse(fs.readFileSync(0,"utf8"));

assert.equal(model.project(data,0).status,"RECENT_WINDOW");

assert.equal(
  model.project(data,120000).status,
  "HISTORICAL"
);

assert.equal(
  model.project(data,120000).intent_status,
  "HISTORICAL"
);

const forged=JSON.parse(JSON.stringify(data));
forged.approval_granted=true;

assert.throws(()=>model.project(forged,0));

let allowed=true;
let rendered=0;
let erased=0;
let now=0;

const controller=model.createController({
  read:async()=>({status:200,data}),
  allowed:()=>allowed,
  clock:()=>now,
  present:()=>rendered++,
  notice:()=>{},
  erase:()=>erased++,
  unauthorized:()=>{}
});

(async()=>{
  await controller.refresh();

  assert.equal(rendered,1);

  controller.tick();

  assert.equal(rendered,1);

  now=120000;

  controller.tick();

  assert.equal(rendered,2);

  allowed=false;

  controller.tick();

  assert.equal(erased,1);

  console.log("AIOPS_CONTROLLER=OK");

})().catch(error=>{
  console.error(error);
  process.exitCode=1;
});
"""

        result = subprocess.run(
            [
                "node","-e",script,
                str(ROOT / "servicios/consola-s08/ui/static/aiops.js")
            ],
            input=json.dumps(projection()),
            text=True,
            capture_output=True,
            timeout=30
        )

        self.assertEqual(
            result.returncode,0,
            result.stdout+result.stderr
        )

        self.assertIn(
            "AIOPS_CONTROLLER=OK",result.stdout
        )

    # Verificamos la integración del módulo y la ausencia de operaciones de actuación en su código cliente.
    def test_integration_and_no_active_operations(self):

        ui = ROOT / "servicios/consola-s08/ui"

        html = (ui / "index.html").read_text()
        app = (ui / "static/app.js").read_text()
        js = (ui / "static/aiops.js").read_text()

        self.assertIn('id="aiops-view"',html)
        self.assertIn('/ui/static/aiops.js',html)
        self.assertIn('debugRead("/api/v1/aiops",2097152)',app)
        self.assertIn("aiopsView.refresh()",app)
        self.assertIn("aiopsView.clear()",app)
        self.assertIn("aiopsView.tick()",app)

        for token in (
            "fetch(", "innerHTML", "localStorage",
            "sessionStorage", "setInterval(", "eval("
        ):

            self.assertNotIn(token,js)


if __name__ == "__main__":
    unittest.main()
