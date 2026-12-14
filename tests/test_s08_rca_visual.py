"""Validación del modelo visual RCA mediante contratos reales y sintéticos."""

from copy import deepcopy
from datetime import timedelta
import json
from pathlib import Path
import shutil
import subprocess
import unittest

from test_s08_rca_api import reader, snapshot
from test_s08_rca_contract import fixture
import contrato_rca as contract
from adaptadores_noc import METHODS
from test_s07_adaptadores_noc import ia


ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "servicios/consola-s08/ui"

SCRIPT = r"""
const fs=require("node:fs");
const vm=require("node:vm");
const assert=require("node:assert/strict");

class Element {
  constructor(tag) {
    this.tag=tag;
    this.textContent="";
    this.children=[];
    this.dataset={};
    this.attrs={};
  }

  append(...items) { this.children.push(...items); }
  replaceChildren(...items) { this.children=items; }
  setAttribute(key,value) { this.attrs[key]=value; }
}

const ctx=vm.createContext({
  document:{createElement:tag=>new Element(tag)}
});

vm.runInContext(
  fs.readFileSync(process.argv[1],"utf8"),ctx
);

const m=ctx.NetlabRca;
const data=JSON.parse(fs.readFileSync(0,"utf8"));

const normal=m.project(data.normal);

assert.equal(normal.status,"RECENT_WINDOW");
assert.equal(normal.current,true);
assert.equal(normal.evidence.length,58);
assert.equal(normal.groups.length,18);
assert.equal(normal.hypotheses.length,0);
assert.equal(normal.candidates.length,0);
assert.equal(normal.sourceRows.length,4);
assert.equal(normal.sourceRows.reduce((n,r)=>n+r.total,0),58);

const expired=m.project(data.normal,61000);

assert.equal(expired.status,"HISTORICAL");
assert.equal(expired.current,false);
assert.equal(expired.evidence.length,58);

assert.equal(m.project(data.historical).current,false);
assert.equal(m.project(data.future).snapshot,null);

const missing=m.project(data.missing);

assert.equal(missing.current,true);
assert(missing.gaps.length>0);
assert.equal(missing.candidates.length,0);

const degraded=m.project(data.degraded);

assert.equal(degraded.hypotheses.length,1);
assert.equal(degraded.candidates.length,1);
assert.equal(degraded.candidates[0].confirmed,false);

const disagreement=m.project(data.disagreement);

assert.equal(disagreement.hypotheses.length,0);
assert.equal(disagreement.candidates.length,0);
assert(disagreement.gaps.length>0);

const abstaining=m.project(data.abstaining);

assert.equal(abstaining.status,"ABSTAIN_WINDOW");
assert.equal(abstaining.current,false);

for(const name of ["NOT_STARTED","INVALID","UNAVAILABLE"]){
  const view=m.project(data[name]);
  assert.equal(view.status,name);
  assert.equal(view.snapshot,null);
}

const copy=v=>JSON.parse(JSON.stringify(v));

for(const mutation of [
  q=>q.network_mutations_authorized=true,
  q=>q.confirmed_incidents=1,
  q=>q.root_cause="invented",
  q=>q.snapshot.batch.events.pop(),
  q=>q.freshness.rows.pop(),
  q=>q.snapshot.correlation.evidence[0].source="OTHER",
  q=>q.snapshot.correlation.pairs[0].event_ids[0]="unknown",
  q=>q.snapshot.candidate_incidents[0].confirmed=true
]){
  const q=copy(data.degraded);
  mutation(q);
  assert.throws(()=>m.project(q));
}

const root=new Element("section");
const flatten=e=>[e.textContent,...e.children.map(flatten)].join(" ");

m.render(root,normal,x=>x);

assert(flatten(root).includes("Sin hipótesis identificadas"));
assert(flatten(root).includes("58 / 58"));
assert(flatten(root).includes("La correlación no demuestra causalidad"));


// Contrastar estructura, referencias y trazabilidad de las tablas.
const walk=(element,tag)=>[
  ...(element.tag===tag?[element]:[]),
  ...element.children.flatMap(child=>walk(child,tag))
];

const tables=walk(root,"table");

assert(tables.length>=3);

assert(tables.every(
  table=>table.className==="rca-table"
));

const kinds=new Set(tables.map(
  table=>table.dataset.rcaTable
));

assert.equal(kinds.size,3);
assert(kinds.has("sources"));
assert(kinds.has("evidence"));
assert(kinds.has("pairs"));

const evidenceTable=tables.find(
  table=>table.dataset.rcaTable==="evidence"
);

assert.equal(walk(evidenceTable,"th").length,9);

const evidenceRows=walk(
  walk(evidenceTable,"tbody")[0],"tr"
);

assert.equal(evidenceRows.length,58);

const idMap=new Map();

for(const row of evidenceRows){
  const cells=walk(row,"td");

  assert.equal(cells.length,9);
  assert(/^E\d{2}$/.test(cells[0].textContent));

  idMap.set(cells[0].textContent,cells[1].textContent);
}

assert.equal(idMap.size,58);
assert.equal(new Set(idMap.values()).size,58);

for(const event of normal.evidence){
  assert([...idMap.values()].includes(event.event_id));
}

let renderedPairs=0;

for(const table of tables.filter(
  table=>table.dataset.rcaTable==="pairs"
)){
  assert.equal(walk(table,"th").length,4);

  for(const row of walk(walk(table,"tbody")[0],"tr")){
    const cells=walk(row,"td");

    assert.equal(cells.length,4);

    for(const cell of cells.slice(0,2)){
      const ref=cell.textContent.split(" · ")[0];

      assert(idMap.has(ref));
      assert.equal(cell.attrs.title,idMap.get(ref));
    }

    assert(Number.isFinite(Number(cells[2].textContent)));

    renderedPairs++;
  }
}

assert.equal(
  renderedPairs,
  normal.groups.reduce((n,g)=>n+g.pair_ids.length,0)
);

assert(flatten(root).includes(
  "corresponden al corte mostrado"
));


m.render(root,degraded,x=>x);

assert(flatten(root).includes("Candidato no confirmado"));
assert(flatten(root).includes("Evidencias favorables"));
assert(flatten(root).includes("Evidencias contrarias"));

m.render(root,expired,x=>x);

assert(flatten(root).includes("Resultado histórico"));
assert(flatten(root).includes("No representan un diagnóstico actual"));

m.render(root,m.project(data.INVALID),x=>x);

assert(!flatten(root).includes("Evidencias — 58"));
assert(flatten(root).includes("Sin resultado RCA utilizable"));

assert.deepEqual(
  data.normal.snapshot.candidate_incidents,[]
);

console.log("RCA_VISUAL_CONTRACT=OK");
"""


# Generamos escenarios normales y de ausencia de fuentes para comprobar la presentación RCA.
def scenarios():
    normal = snapshot()

    missing = contract.build(
        fixture(transport="UNAVAILABLE")
    )

    payload = ia()
    payload["source"] = contract.INFERENCE_SOURCE

    degraded_payload = deepcopy(payload)

    degraded_payload["routes"]["HQ_A_S1"].update(
        methods={key: "DEGRADED" for key in METHODS},
        state="UNKNOWN",
        consensus="DEGRADED",
        reason="DEGRADATION_INDICATION_UNCONFIRMED"
    )

    disagreement_payload = deepcopy(payload)

    disagreement_payload["routes"]["HQ_A_S1"]["methods"][
        "P95_RTT"
    ] = "DEGRADED"

    disagreement_payload["routes"]["HQ_A_S1"].update(
        state="UNKNOWN",
        consensus="UNKNOWN",
        reason="MODEL_DISAGREEMENT"
    )

    degraded = contract.build(fixture(degraded_payload))
    disagreement = contract.build(fixture(disagreement_payload))

    from adquisicion_integrada import evaluate_window

    ended = reader.events.utc(normal["evaluated_at_utc"])

    window = evaluate_window(
        normal["batch"],
        (ended - timedelta(seconds=31)).isoformat(),
        ended.isoformat(),
        31
    )

    abstaining = contract.derive(normal["batch"], window)

    data = {}

    for name, value in (
        ("normal", normal),
        ("missing", missing),
        ("degraded", degraded),
        ("disagreement", disagreement),
        ("abstaining", abstaining),
    ):
        data[name] = reader.response(
            value, "OK", value["evaluated_at_utc"]
        )

    data["historical"] = reader.response(
        normal, "OK",
        (ended + timedelta(seconds=61)).isoformat()
    )

    data["future"] = reader.response(
        normal, "OK",
        (ended - timedelta(seconds=1)).isoformat()
    )

    for name in ("NOT_STARTED", "INVALID", "UNAVAILABLE"):
        data[name] = reader.response(
            None, name, ended.isoformat()
        )

    return data


class RcaVisualTests(unittest.TestCase):

    # Ejecutamos el código JavaScript en un entorno de prueba para contrastar la proyección y representación de los escenarios.
    @unittest.skipUnless(
        shutil.which("node"), "Node requerido"
    )
    def test_projection_and_rendering(self):

        result = subprocess.run(
            ["node", "-e", SCRIPT, str(UI / "static/rca.js")],
            input=json.dumps(scenarios()),
            capture_output=True,
            text=True,
            timeout=30
        )

        self.assertEqual(
            result.returncode, 0,
            result.stdout + result.stderr
        )

        self.assertIn(
            "RCA_VISUAL_CONTRACT=OK",
            result.stdout
        )

    def test_table_styles_are_isolated(self):
        """Las tablas RCA no heredan los anchos de las vistas WAN/LAN."""
        js = (UI / "static/rca.js").read_text()
        css = (UI / "static/styles.css").read_text()

        self.assertNotIn('"dashboard-table rca-table"', js)
        self.assertIn('"rca-table"', js)
        self.assertIn("element.dataset.rcaTable = kind", js)

        for kind in ("sources", "evidence", "pairs"):
            self.assertIn(
                f'#main #rca-panel .rca-table[data-rca-table="{kind}"]',
                css
            )

        self.assertIn(
            "#main #rca-panel .rca-table :is(th,td)",
            css
        )
        self.assertIn("white-space:normal", css)
        self.assertIn("overflow-wrap:anywhere", css)

    def test_table_style_consistency(self):
        """Conservamos el formato común sin divisores verticales."""
        css = (UI / "static/styles.css").read_text()

        common = (
            "#main table :is(th,td) { text-align:left; "
            "vertical-align:middle; padding:8px 14px;"
        )

        self.assertIn(common, css)

        rca = css.split(
            "/* Tablas RCA:", 1
        )[1].split(
            "/* Evitamos reajustes", 1
        )[0]

        self.assertNotIn("text-align:center", rca)
        self.assertNotIn("border-inline-end:", rca)
        self.assertNotIn("padding:9px 12px", rca)

        self.assertIn(
            '[data-rca-table="pairs"] td:nth-child(3)',
            rca
        )

        self.assertIn("white-space:normal", rca)
        self.assertIn("overflow-wrap:anywhere", rca)

    # Comprobamos que el cliente RCA no contiene APIs de ejecución dinámica, almacenamiento de sesión ni mecanismos de escritura no previstos.
    def test_no_active_operations(self):

        js = (UI / "static/rca.js").read_text()

        for forbidden in (
            "innerHTML",
            "document.cookie",
            "localStorage",
            "sessionStorage",
            "fetch(",
            "eval(",
            "new Function(",
            "XMLHttpRequest"
        ):
            self.assertNotIn(forbidden, js)

    def test_theme_variables_and_responsive_layout(self):

        css = (UI / "static/styles.css").read_text()

        self.assertIn(".rca-metrics", css)
        self.assertIn(".rca-disclosure", css)
        self.assertIn("var(--surface)", css)
        self.assertIn("var(--muted)", css)
        self.assertIn("var(--line)", css)



CONTROLLER_SCRIPT = r"""
const fs=require("node:fs"),vm=require("node:vm");
const assert=require("node:assert/strict");

const ctx=vm.createContext({});
vm.runInContext(fs.readFileSync(process.argv[1],"utf8"),ctx);

const data=JSON.parse(fs.readFileSync(0,"utf8"));

async function main(){
  let now=1000,allowed=true,calls=0,denied=0,erases=0;
  let shown=null,message="",pending=null;
  let response={status:200,data:data.normal};

  const controller=ctx.NetlabRca.createController({
    read:()=>{
      calls++;
      return pending||Promise.resolve(response);
    },
    allowed:()=>allowed,
    clock:()=>now,
    present:view=>{shown=view;},
    notice:value=>{message=value;},
    erase:()=>{shown=null;erases++;},
    unauthorized:()=>{denied++;}
  });

  await controller.refresh();

  assert.equal(calls,1);
  assert.equal(shown.current,true);

  // La caducidad visual no realiza consultas adicionales.
  now+=61000;
  controller.tick();

  assert.equal(calls,1);
  assert.equal(shown.status,"HISTORICAL");
  assert.equal(shown.current,false);

  response={status:429,data:null};
  await controller.refresh();

  assert.equal(shown.status,"HISTORICAL");
  assert(message.includes("ocupada"));

  response={status:200,data:data.normal};
  await controller.refresh();

  assert.equal(shown.current,true);

  // Una consulta en curso no puede duplicarse.
  let resolve;
  pending=new Promise(r=>{resolve=r;});

  const first=controller.refresh();
  const count=calls;

  await controller.refresh();
  assert.equal(calls,count);

  // El resultado tardío no debe reaparecer después de limpiar.
  controller.clear();
  assert.equal(shown,null);

  resolve({status:200,data:data.normal});
  await first;
  pending=null;

  assert.equal(shown,null);

  await controller.refresh();
  assert.equal(shown.current,true);

  // Expiración local.
  allowed=false;
  controller.tick();

  assert.equal(shown,null);

  const previousCalls=calls;
  await controller.refresh();

  assert.equal(calls,previousCalls);

  allowed=true;
  response={status:401,data:null};
  await controller.refresh();

  assert.equal(shown,null);
  assert.equal(denied,1);

  response={status:403,data:null};
  await controller.refresh();

  assert.equal(shown,null);
  assert.equal(denied,2);

  response={status:200,data:data.normal};
  await controller.refresh();

  response={status:503,data:null};
  await controller.refresh();

  assert.equal(shown,null);

  const invalid=JSON.parse(JSON.stringify(data.normal));
  invalid.network_mutations_authorized=true;
  response={status:200,data:invalid};

  await controller.refresh();

  assert.equal(shown,null);
  assert(message.includes("validar"));
  assert(erases>0);

  console.log("RCA_CONTROLLER_SESSION=OK");
}

main().catch(error=>{
  process.stderr.write(String(error.stack||error));
  process.exitCode=1;
});
"""


# Verificamos el ciclo del controlador visual y la integración del panel en la consola.
class RcaIntegrationTests(unittest.TestCase):

    @unittest.skipUnless(shutil.which("node"), "Node requerido")
    def test_controller_lifecycle(self):
        result = subprocess.run(
            ["node", "-e", CONTROLLER_SCRIPT,
             str(UI / "static/rca.js")],
            input=json.dumps(scenarios()),
            capture_output=True,
            text=True,
            timeout=30
        )

        self.assertEqual(
            result.returncode, 0,
            result.stdout + result.stderr
        )

        self.assertIn(
            "RCA_CONTROLLER_SESSION=OK",
            result.stdout
        )

    # Contrastamos el HTML y el controlador del portal para verificar la integración de la vista RCA.
    def test_portal_integration(self):
        html = (UI / "index.html").read_text(encoding="utf-8")
        js = (UI / "static/app.js").read_text(encoding="utf-8")

        for element in ("rca-panel", "rca-title",
                        "rca-notice", "rca-content"):
            self.assertEqual(
                html.count(f'id="{element}"'), 1
            )

        self.assertIn(
            '<script src="/ui/static/rca.js"></script>',
            html
        )

        self.assertIn(
            'debugRead("/api/v1/rca",4194304)', js
        )

        self.assertIn(
            "updateNetwork(),rcaView.refresh()", js
        )

        self.assertIn("rcaView.clear();", js)
        self.assertIn("rcaView.tick();", js)
        self.assertIn("details[open]", js)
        self.assertIn("preventScroll:true", js)
        self.assertIn("identityChanged", js)



if __name__ == "__main__":
    unittest.main()
