"""Validamos la actualización incremental de la presentación."""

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
  "/* Inicio de reconciliación incremental operacional. */"
);
const end=source.indexOf(
  "/* Fin de reconciliación incremental operacional. */"
);

assert(start>=0&&end>start);

const context=vm.createContext({});

vm.runInContext(source.slice(start,end),context);

let writes=0;

class Node {
  constructor(name,value=null,attrs={}) {
    this.nodeName=name;
    this.localName=name.toLowerCase();
    this.nodeType=name==="#text"?3:1;
    this.namespaceURI=this.nodeType===1?"html":null;
    this.value=value;
    this.attrs=new Map(Object.entries(attrs));
    this.childNodes=[];
    this.parentNode=null;
  }

  get nodeValue(){return this.value;}
  set nodeValue(value){writes++;this.value=value;}

  get attributes(){
    return [...this.attrs].map(([name,value])=>({name,value}));
  }

  get firstChild(){return this.childNodes[0]||null;}

  get nextSibling(){
    if(!this.parentNode)return null;
    const siblings=this.parentNode.childNodes;
    return siblings[siblings.indexOf(this)+1]||null;
  }

  getAttribute(name){return this.attrs.get(name)??null;}
  hasAttribute(name){return this.attrs.has(name);}

  setAttribute(name,value){
    writes++;
    this.attrs.set(name,value);
  }

  removeAttribute(name){
    writes++;
    this.attrs.delete(name);
  }

  insertBefore(node,before){
    if(node===before)return node;
    if(node.parentNode)node.parentNode.removeChild(node);
    const index=before===null?this.childNodes.length:
      this.childNodes.indexOf(before);
    assert(index>=0);
    this.childNodes.splice(index,0,node);
    node.parentNode=this;
    writes++;
    return node;
  }

  removeChild(node){
    const index=this.childNodes.indexOf(node);
    assert(index>=0);
    this.childNodes.splice(index,1);
    node.parentNode=null;
    writes++;
    return node;
  }

  isEqualNode(other){
    return this.nodeName===other.nodeName&&
      this.value===other.value&&
      JSON.stringify([...this.attrs])===
        JSON.stringify([...other.attrs])&&
      this.childNodes.length===other.childNodes.length&&
      this.childNodes.every(
        (child,i)=>child.isEqualNode(other.childNodes[i])
      );
  }
}

function element(name,children=[],attrs={}){
  const node=new Node(name,null,attrs);
  for(const child of children)node.insertBefore(child,null);
  return node;
}

const text=value=>new Node("#text",value);

const cell=value=>element("TD",[text(value)]);

const row=(id,value)=>element("TR",[cell(value)],{
  "data-refresh-key":id
});

const table=element("TABLE");
const first=row("hq","10");
const second=row("s1","100");

table.insertBefore(first,null);
table.insertBefore(second,null);

const firstCell=first.firstChild;
const secondCell=second.firstChild;
const firstText=firstCell.firstChild;

context.reconcileConsole(
  table,row("hq","20"),row("s1","100")
);

assert.equal(table.childNodes[0],first);
assert.equal(table.childNodes[1],second);
assert.equal(first.firstChild,firstCell);
assert.equal(second.firstChild,secondCell);
assert.equal(firstCell.firstChild,firstText);
assert.equal(firstText.nodeValue,"20");

const desired=[row("hq","20"),row("s1","100")];

writes=0;

context.reconcileConsole(table,...desired);

assert.equal(writes,0);

// Conservamos las filas que mantienen identidad al reordenar.

context.reconcileConsole(
  table,row("s1","90"),row("hq","20")
);

assert.equal(table.childNodes[0],second);
assert.equal(table.childNodes[1],first);

// Los nodos eliminados no permanecen ocultos como datos antiguos.

context.reconcileConsole(table,row("hq","20"));

assert.equal(table.childNodes.length,1);
assert.equal(table.firstChild,first);
assert.equal(second.parentNode,null);

// Mantener un desplegable abierto sin reconstruir su contenido.

const root=element("DIV");
const detail=element("DETAILS",[element("P",[text("Antes")])],{
  "data-rca-key":"evidence","open":""
});

root.insertBefore(detail,null);

context.reconcileConsole(root,
  element("DETAILS",[element("P",[text("Después")])],{
    "data-rca-key":"evidence"
  })
);

assert.equal(root.firstChild,detail);
assert(detail.hasAttribute("open"));
assert.equal(detail.firstChild.firstChild.nodeValue,"Después");

context.reconcileConsole(root);

assert.equal(root.childNodes.length,0);

console.log("CONTINUIDAD_DOM=OK");
"""


class RefreshContinuityTests(unittest.TestCase):

    # Ejecutamos el fixture Node sobre app.js para verificar conservación de identidad DOM durante actualizaciones incrementales.
    @unittest.skipUnless(shutil.which("node"), "Node requerido")
    def test_incremental_dom_identity(self):

        result = subprocess.run(
            ["node", "-e", SCRIPT, str(STATIC / "app.js")],
            capture_output=True,
            text=True,
            timeout=30,
        )

        self.assertEqual(
            result.returncode, 0,
            result.stdout + result.stderr,
        )

        self.assertIn("CONTINUIDAD_DOM=OK", result.stdout)

    # Contrastamos que los consumidores operacionales utilicen la
    # reconciliación de contenido para preservar la continuidad de la
    # interfaz.
    def test_operational_integration(self):

        app = (STATIC / "app.js").read_text()

        for target in (
            "siteOverview",
            "dashboardTable",
            "networkBody",
            "inferenceGrid",
            "topologyDetails",
        ):

            self.assertIn(
                f"reconcileConsole({target},",
                app,
            )

        for name in ("rca.js", "aiops.js"):

            source = (STATIC / name).read_text()

            self.assertIn("commit(root,content);", source)

        for name in ("observation.js", "jobs.js"):

            source = (STATIC / name).read_text()

            self.assertIn("reconcileConsole(", source)

        # La limpieza de identidad continúa siendo explícita.

        self.assertIn("session = null;", app)
        self.assertIn("rcaView.clear();", app)
        self.assertIn("aiopsView.clear();", app)
        self.assertIn("observationView.clear();", app)

    # Contrastamos el controlador AIOps y sus estilos con el contrato de presentación.
    def test_aiops_presentation_contract(self):

        source = (STATIC / "aiops.js").read_text()
        css = (STATIC / "styles.css").read_text()

        for token in (
            'const interfaces=[',
            'evaluation?.cost_rows||[]',
            'Extracto original y procedencia',
            'No ejecutable desde esta consola',
            'row?.observed??"—"',
        ):

            self.assertIn(token, source)

        self.assertNotIn("innerHTML", source)

        self.assertIn(
            "#main #aiops-table-costs :is(th,td):nth-child(3)",
            css,
        )

        self.assertIn(
            "#main #aiops-table-costs :is(th,td):nth-child(4)",
            css,
        )


if __name__ == "__main__":
    unittest.main()
