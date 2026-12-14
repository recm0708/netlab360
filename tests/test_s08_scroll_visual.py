"""Validamos la conservación de posición durante el repintado operacional."""

from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "servicios/consola-s08/ui/static"

SCRIPT = r"""
const fs=require("node:fs");
const vm=require("node:vm");
const assert=require("node:assert/strict");

const source=fs.readFileSync(process.argv[1],"utf8");

const start=source.indexOf(
  "/* Inicio de conservación del desplazamiento operacional. */"
);

const end=source.indexOf(
  "/* Fin de conservación del desplazamiento operacional. */"
);

assert(start>=0&&end>start);

const ctx=vm.createContext({});

vm.runInContext(source.slice(start,end),ctx);

function scroller(left,top){
  return {
    scrollLeft:left,
    scrollTop:top,
    clientWidth:800,
    clientHeight:500
  };
}

function table(key,left,top){
  return {
    ...scroller(left,top),
    id:"",
    closest:()=>({dataset:{rcaKey:key}}),
    querySelector:()=>null
  };
}

const main=scroller(12,950);
const page=scroller(0,75);

let nodes=[
  table("context-1",100,450),
  table("context-2",250,620)
];

main.querySelectorAll=()=>nodes;

const shell={hidden:false};

const doc={
  getElementById:id=>id==="main"?main:shell,
  scrollingElement:page,
  activeElement:null
};

// Simulamos el reajuste provocado al reconstruir el DOM.
const result=ctx.preserveConsoleScroll(()=>{
  main.scrollTop=0;
  main.scrollLeft=0;
  page.scrollTop=0;

  // Cambia el orden de las tablas; sus claves se conservan.
  nodes=[
    table("context-2",0,0),
    table("context-1",0,0)
  ];

  return "resultado";
},doc);

assert.equal(result,"resultado");
assert.equal(main.scrollTop,950);
assert.equal(main.scrollLeft,12);
assert.equal(page.scrollTop,75);

assert.equal(nodes[0].scrollTop,620);
assert.equal(nodes[0].scrollLeft,250);
assert.equal(nodes[1].scrollTop,450);
assert.equal(nodes[1].scrollLeft,100);

// Las operaciones anidadas conservan la posición exterior.
ctx.preserveConsoleScroll(()=>{
  main.scrollTop=100;

  ctx.preserveConsoleScroll(()=>{
    main.scrollTop=0;
  },doc);
},doc);

assert.equal(main.scrollTop,950);

// Restaurar también ante una excepción del renderizador.
assert.throws(()=>ctx.preserveConsoleScroll(()=>{
  main.scrollTop=0;
  throw Error("TEST");
},doc));

assert.equal(main.scrollTop,950);

// No restauramos posiciones privadas al ocultar la consola.
shell.hidden=true;

ctx.preserveConsoleScroll(()=>{
  main.scrollTop=0;
},doc);

assert.equal(main.scrollTop,0);

shell.hidden=false;
main.scrollTop=500;

// No restaurar tardíamente una posición tras una espera asíncrona.
const pending=ctx.preserveConsoleScroll(
  ()=>Promise.resolve("OK"),doc
);

main.scrollTop=750;

pending.then(()=>{
  assert.equal(main.scrollTop,750);
  console.log("SCROLL_PRESERVATION=OK");
}).catch(error=>{
  console.error(error);
  process.exitCode=1;
});
"""


class ScrollVisualTests(unittest.TestCase):
    """Comprobaciones estructurales y de conservación de coordenadas."""

    # Ejecutamos el fixture de desplazamiento sobre app.js y exigimos su marca de conservación del scroll antes de aceptar la prueba.
    @unittest.skipUnless(shutil.which("node"), "Node requerido")
    def test_scroll_preservation(self):
        result = subprocess.run(
            ["node", "-e", SCRIPT, str(STATIC / "app.js")],
            capture_output=True,
            text=True,
            timeout=30
        )

        self.assertEqual(
            result.returncode, 0,
            result.stdout + result.stderr
        )

        self.assertIn(
            "SCROLL_PRESERVATION=OK",
            result.stdout
        )

    # Verificamos el uso de los renderizadores comunes y las reglas de desplazamiento de las vistas.
    def test_shared_renderers(self):
        app = (STATIC / "app.js").read_text()
        jobs = (STATIC / "jobs.js").read_text()
        obs = (STATIC / "observation.js").read_text()
        css = (STATIC / "styles.css").read_text()
        rca = (STATIC / "rca.js").read_text()

        for name in (
            "showCapabilities",
            "renderDashboard",
            "renderRca",
            "renderNetwork",
            "renderTopology",
            "renderAlerts"
        ):
            self.assertIn(
                f"preserveConsoleScroll(()=>{name}Content(",
                app
            )

        self.assertIn(
            "preserve(()=>renderContent(job))", jobs
        )

        self.assertIn(
            "preserve(()=>mountHistoricalContent())", jobs
        )

        self.assertIn(
            "preserve(()=>renderContent(result))", obs
        )

        self.assertIn(
            "preserve(()=>renderIntervalContent(result))", obs
        )

        self.assertIn("overflow-anchor:none", css)
        self.assertIn("pair.gap_seconds.toFixed(6)", rca)
        self.assertIn("title: String(pair.gap_seconds)", rca)


if __name__ == "__main__":
    unittest.main()
