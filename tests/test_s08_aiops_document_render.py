"""Validamos la presentación segura de los extractos documentales."""

from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]

SCRIPT = r"""
const fs=require("node:fs");
const vm=require("node:vm");
const assert=require("node:assert/strict");

class Element {
  constructor(tag) {
    this.tag=tag;
    this.children=[];
    this.textContent="";
  }

  append(...children) {
    this.children.push(...children);
  }
}

const document={
  createElement:tag=>new Element(tag),
  createTextNode:text=>{
    const result=new Element("#text");
    result.textContent=text;
    return result;
  }
};

const context=vm.createContext({document});

let source=fs.readFileSync(process.argv[1],"utf8");

// Exponemos los renderizadores internos solo en la prueba.
source=source.replace(
  "project,render,createController",
  "project,render,createController,excerpt,inlineDocument"
);

vm.runInContext(source,context);

const renderer=context.NetlabAiops;

const corpus=JSON.parse(
  fs.readFileSync(process.argv[2],"utf8")
);

function find(root,tag) {
  return [
    ...(root.tag===tag?[root]:[]),
    ...root.children.flatMap(child=>find(child,tag))
  ];
}

function content(root) {
  return root.textContent+
    root.children.map(content).join("");
}

const ha=corpus.entries.find(row=>row.id==="HA");
const result=renderer.excerpt(ha);

assert.equal(find(result,"table").length,1);
assert.equal(find(result,"th").length,3);

const body=find(result,"tbody")[0];

assert.equal(find(body,"tr").length,4);
assert.equal(find(body,"td").length,12);

assert.equal(
  content(find(body,"tr")[0]),
  "Backend principalHQ, VLAN 12010.70.20.21/24"
);

assert.equal(find(result,"code").length,4);

const inline=renderer.inlineDocument(
  "Texto **importante** y `OSPF`"
);

assert.equal(content(find(inline,"strong")[0]),"importante");
assert.equal(content(find(inline,"code")[0]),"OSPF");

// Un extracto sigue siendo contenido y no código ejecutable.
const unsafe=renderer.inlineDocument(
  "<script>alert(1)</script>"
);

assert.equal(find(unsafe,"script").length,0);
assert.equal(content(unsafe),"<script>alert(1)</script>");

const inventory=corpus.entries.find(
  row=>row.id==="INVENTORY"
);

const yaml=renderer.excerpt(inventory);

assert.equal(find(yaml,"pre").length,1);
assert.equal(content(find(yaml,"pre")[0]),inventory.excerpt);

console.log("RENDER_DOCUMENTAL=OK");
"""


# Verificamos que la representación conserve la estructura original del documento de AIOps.
class AiopsDocumentRenderTests(unittest.TestCase):

    @unittest.skipUnless(shutil.which("node"), "Node requerido")
    def test_original_document_structure(self):

        result = subprocess.run(
            [
                "node", "-e", SCRIPT,
                str(ROOT / "servicios/consola-s08/ui/static/aiops.js"),
                str(ROOT / "scripts/s07/indice_documental.json"),
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )

        self.assertEqual(
            result.returncode, 0,
            result.stdout + result.stderr,
        )

        self.assertIn("RENDER_DOCUMENTAL=OK", result.stdout)


if __name__ == "__main__":
    unittest.main()
