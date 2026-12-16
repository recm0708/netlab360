"""Contrastes de la proyección de salud, sus guardas HTTP y la caducidad visual."""
from pathlib import Path
import importlib.util
import os
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / 'servicios/consola-s08/ui'
sys.path.insert(0, str(ROOT / 'servicios/consola-s08'))


# Contrastamos la estructura visual, caducidad y rutas fijas de la consola con el modelo de salud, sin abrir sesiones reales.
class HealthPresentationTests(unittest.TestCase):
    # Contrastamos el contrato visual de salud y sus rutas fijas con el código de la consola; los cortes sintéticos no acreditan mediciones reales.
    def test_access_and_console(self):
        """El cuadro público está fuera de los formularios; Inicio usa un corte autenticado."""
        for name in ('login.html', 'identity-access.html'):
            self.assertIn('id="public-network-health"', (UI / name).read_text())
        html = (UI / 'index.html').read_text()
        for key in ('network-health-state', 'dash-ospf', 'health-probe-rows', 'health-service-rows', 'health-process-rows'):
            self.assertEqual(html.count('id="'+key+'"'), 1)
        self.assertIn('class="nl-context-help"', html)
        js = (UI / 'static/app.js').read_text()
        self.assertIn('debugRead("/api/v1/operational-health",524288)', js)
        self.assertIn('setInterval(()=>{void refreshDashboardHealth();},2000)', js)
        self.assertIn('get("aiops","/api/v1/aiops")', js)

    def test_compact_health_presentation(self):
        """Verificamos ubicación, pistas de rejilla y esquemas independientes de tabla."""
        for name, before in (('login.html', '<main class="login-layout">'),
                             ('identity-access.html', '</header>')):
            html = (UI / name).read_text()
            self.assertEqual(html.count('id="public-network-health"'), 1)
            self.assertLess(html.index('id="public-network-health"'), html.index(before))
        css = (UI / 'static/styles.css').read_text()
        self.assertIn('#home-view :is(.status-grid,.dashboard-grid,.site-grid) { grid-template-columns:repeat(5,minmax(0,1fr))', css)
        self.assertIn('#home-view .dashboard-grid { grid-template-columns:repeat(6,minmax(0,1fr))', css)
        self.assertIn('.nl-network-status > span { color:var(--text)', css)
        self.assertIn('.nl-status-chip { display:inline-flex', css)
        self.assertNotIn('#main #home-view .dashboard-table { table-layout:fixed; min-width:1200px', css)
        html = (UI / 'index.html').read_text()
        for name in ('nl-resource-table', 'nl-probe-table', 'nl-service-table'):
            self.assertEqual(html.count('dashboard-table ' + name), 1)
        self.assertIn('marker.className="nl-status-chip"', (UI / 'static/app.js').read_text())

    @unittest.skipUnless(shutil.which('node'), 'Node requerido')
    def test_model_and_expiry(self):
        """No se renderiza un corte ausente, vencido o con autoridad mutadora."""
        code = r'''
const fs=require('node:fs'),vm=require('node:vm'),a=require('node:assert/strict');
const s=fs.readFileSync(process.argv[1],'utf8');
const start=s.indexOf('const NetlabHealthUI ='),end=s.indexOf('document.addEventListener("DOMContentLoaded", () => {',start);
const H=vm.runInNewContext(s.slice(start,end)+'\nNetlabHealthUI;');
const stamp='2026-12-13T05:00:00+00:00';
const v={schema:'NETLAB360_OPERATIONAL_HEALTH_V1',state:'NORMAL',observed_at_utc:stamp,valid_for_ms:3000};
const snapshot={...v,network_mutations_authorized:false,checks:{},network:{started_at_utc:stamp,wan:{}},services:{},probes:[]};
a.equal(H.remaining(v),3000);a.equal(H.remaining({...v,valid_for_ms:0}),0);a.equal(H.remaining({...v,valid_for_ms:30000}),0);
a.equal(H.accept({status:v,snapshot,network_mutations_authorized:false},1000,4000),null);
a.equal(H.accept({status:v,snapshot,network_mutations_authorized:true},1000,2000),null);
a.equal(H.accept({status:v,snapshot,network_mutations_authorized:false},1000,2000).until,4000);
a.equal(H.model(null).global,'UNKNOWN');a.equal(H.model(null).wan.text,'— / 4');
a.equal(H.model(snapshot).coverage.text,'0 / 24');
a.equal(H.aggregate(['NORMAL','FAULT']),'FAULT');a.equal(H.aggregate(['NORMAL','UNKNOWN']),'UNKNOWN');
a.equal(H.aggregate(['NORMAL','INVALID']),'UNKNOWN');
a.equal(H.count(['INVALID']).text,'— / 1');
'''
        result = subprocess.run(['node','-e',code,str(UI/'static/app.js')],capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)


    @unittest.skipUnless(shutil.which('node'), 'Node requerido')
    def test_project_technology_catalog(self):
        """Filtramos por identificadores acreditados y conservamos fechas, ausencia y estados separados."""
        code = r"""
const fs=require('node:fs'),vm=require('node:vm'),a=require('node:assert/strict');
const s=fs.readFileSync(process.argv[1],'utf8');
const start=s.indexOf('const NetlabHealthUI ='),end=s.indexOf('document.addEventListener("DOMContentLoaded", () => {',start);
const H=vm.runInNewContext(s.slice(start,end)+'\nNetlabHealthUI;');
const cut={records:[{id:'snap:gnome-46-2404',version:'1'},{id:'mesa',version:'2'},{id:'nftables',version:'1'},{id:'ubuntu',version:'26.04.1'},{id:'netlab360',version:'0.9.0-beta.2'},{id:'fastapi',version:'0.168.1',installed_at_utc:'2026-12-16T02:35:28+00:00'},{id:'docker-ce',version:'29'},{id:'docker.io',version:'28'},{id:'python3.14',version:'3.14.1'},{id:'python3',version:'3.14'},{id:'science:numpy',version:'2.0'}]};
const before=JSON.stringify(cut),rows=H.technologyRows(cut);
a.equal(JSON.stringify(rows.map(r=>r.id)),JSON.stringify(['python3.14','fastapi','docker-ce','science:numpy']));
a.equal(rows[1].installed_at_utc,'2026-12-16T02:35:28+00:00');
a.equal(rows[0].installed_at_utc,null);a.equal(JSON.stringify(cut),before);
a.equal(H.technologyRows({records:[{id:'netlab360',version:'0.9.0-beta.2'}]}).length,0);
a.ok(cut.records.some(r=>r.id==='netlab360'));
a.equal(H.technologyRows(null).length,0);a.equal(H.technologyRows({records:[]}).length,0);
a.equal(H.technologyRows({records:[{id:'prometheus'}]})[0].version,'—');
a.equal(Object.keys(H.units).length,29);
"""
        result = subprocess.run(['node','-e',code,str(UI/'static/app.js')],capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)


    @unittest.skipUnless(shutil.which('node'), 'Node requerido')
    def test_advisory_current_and_historical(self):
        """No confundimos candidatos, cortes históricos ni vigencia asesora."""
        code = r"""
const fs=require('node:fs'),vm=require('node:vm'),a=require('node:assert/strict');
const s=fs.readFileSync(process.argv[1],'utf8');
const start=s.indexOf('const NetlabHealthUI =');
const end=s.indexOf('document.addEventListener("DOMContentLoaded", () => {',start);
const H=vm.runInNewContext(s.slice(start,end)+'\\nNetlabHealthUI;'.replace('\\n','\n'));
const data={
  schema:"NETLAB360_S08_AIOPS_RESPONSE_V1",
  network_mutations_authorized:false,
  authorization_evidence:false,
  approval_granted:false,
  confirmed_incidents:0,
  transport:"OK",status:"RECENT_WINDOW",valid_for_ms:5000,
  intent_transport:"OK",intent_status:"RECENT_WINDOW",intent_valid_for_ms:3000,
  cut:{network_mutations_authorized:false,candidates:[],coverage_gaps:[]},
  intent:{network_mutations_authorized:false}
};
const read=(value=data,status=200)=>H.acceptAdvisory(value,status,1000);
a.equal(H.advisoryView(read(),2000).state,"NORMAL");
a.equal(H.advisoryView(read(),4000).state,"DEGRADED");
a.equal(H.advisoryView(read(),6000).state,"UNKNOWN");
a.equal(H.advisoryView(read({...data,status:"HISTORICAL"}),2000).state,"UNKNOWN");
a.equal(H.advisoryView(read({...data,status:"ABSTAIN_WINDOW"}),2000).state,"UNKNOWN");
a.equal(H.advisoryView(read({...data,cut:{...data.cut,candidates:[{}]}}),2000).state,"DEGRADED");
a.equal(H.advisoryView(read({...data,cut:{...data.cut,coverage_gaps:[{}]}}),2000).state,"DEGRADED");
a.equal(read({...data,confirmed_incidents:1}),null);
a.equal(read({...data,approval_granted:true}),null);
a.equal(read(data,403),null);
a.equal(H.advisoryView(null,2000).state,"UNKNOWN");
"""
        result = subprocess.run(
            ['node', '-e', code, str(UI / 'static/app.js')],
            capture_output=True, text=True, timeout=15
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


    def test_product_version_projection(self):
        """Contrastamos una fuente común de versión y la conservación del contrato HTTP."""
        import ast
        api = UI.parent / 'api'
        source = (api / 'ui_http.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        names = {'PRODUCT_VERSION', 'PRODUCT_VERSION_MARKER'}
        nodes = [n for n in tree.body if isinstance(n, ast.Assign) and
                 any(isinstance(t, ast.Name) and t.id in names for t in n.targets)
                 or isinstance(n, ast.FunctionDef) and n.name == 'render_product_version']
        namespace = {}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), '<version>', 'exec'), namespace)
        version = namespace['PRODUCT_VERSION']
        self.assertRegex(version, r'^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-(?:alpha|beta|rc)\.[1-9][0-9]*)?$')
        render = namespace['render_product_version']
        marker = namespace['PRODUCT_VERSION_MARKER']
        for name in ('login.html', 'index.html', 'identity-access.html'):
            page = (UI / name).read_text(encoding='utf-8')
            self.assertEqual(page.count(marker), 1)
            self.assertEqual(render(page).count('Versión '+version+'</span>'), 1)
        for invalid in ('', marker+marker):
            with self.assertRaises(ValueError):
                render(invalid)
        for name in ('identity_ui.py','identity_navigation.py'):
            self.assertIn('render_product_version(source)', (api/name).read_text())
        self.assertIn('version="0.1.0"', (api/'main.py').read_text())
        self.assertIn('data["info"]["x-netlab360-product-version"] = PRODUCT_VERSION', (api/'docs_http.py').read_text())
        self.assertIn("'id':'netlab360'", (api/'technology_http.py').read_text())
        self.assertIn("'installed_at_utc':None", (api/'technology_http.py').read_text())

    @unittest.skipUnless(shutil.which('node'), 'Node requerido')
    def test_technology_cut_units_and_expiry(self):
        """Contrastamos segundos, milisegundos, caducidad y ausencia de inventario."""
        code = r'''
const fs=require('node:fs'),vm=require('node:vm'),a=require('node:assert/strict');
const s=fs.readFileSync(process.argv[1],'utf8');
const start=s.indexOf('const NetlabHealthUI ='),end=s.indexOf('document.addEventListener("DOMContentLoaded", () => {',start);
a.ok(start>=0&&end>start);
const H=vm.runInNewContext(s.slice(start,end)+'\nNetlabHealthUI;');
const stamp='2026-12-16T09:09:42.978+00:00',epoch=Date.parse(stamp)/1000;
const schema='NETLAB360_TECHNOLOGY_V1';
const cut={schema,observed_at_utc:stamp,network_mutations_authorized:false,records:[{id:'prometheus',version:'3.17.0'}]};
const data={schema,snapshot:cut,network_mutations_authorized:false};
const read=(d=data,status=200,t=epoch+6.533,now=1001)=>H.acceptTechnology(d,status,t,1000,now);
a.equal(read().snapshot.records[0].version,'3.17.0');
a.equal(read().until,61000);
a.equal(read(data,200,epoch+179).until,2000);
a.equal(read(data,200,epoch+179,2000),null);
a.equal(read(data,200,epoch+180),null);
a.equal(read(data,200,epoch-6),null);
a.equal(read(data,200,epoch-4).until,61000);
a.equal(read(data,200,epoch*1000),null);
a.equal(read(data,403),null);
a.equal(read({...data,snapshot:null}),null);
a.equal(read({...data,snapshot:{...cut,observed_at_utc:'invalido'}}),null);
a.equal(read({...data,snapshot:{...cut,records:null}}),null);
a.equal(read({...data,network_mutations_authorized:true}),null);
a.equal(read({...data,snapshot:{...cut,network_mutations_authorized:true}}),null);
'''
        result = subprocess.run(['node','-e',code,str(UI/'static/app.js')],
                                capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)


    @unittest.skipUnless(shutil.which('node'), 'Node requerido')
    def test_domain_read_routes_after_dashboard_replacement(self):
        """Las subpáginas conservan el catálogo compartido, guardas y destinos fijos."""
        code = r"""
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const s=fs.readFileSync(process.argv[1],'utf8');
function extract(start,end){
  const a=s.indexOf(start), b=s.indexOf(end,a);
  assert(a>=0&&b>a);return s.slice(a,b);
}
const catalog=extract('  const dashboardPaths = Object.freeze({','  const qualityLabels =');
const config=extract('  const networkConfig=Object.freeze({','  const networkCurrent=');
const updater=extract('  async function updateNetwork(){','  setInterval(()=>{');
const expected={
  '/wan':'/api/v1/metrics','/lan':'/api/v1/metrics',
  '/services':'/api/v1/sources','/lacp':'/api/v1/sources',
  '/sdn':'/api/v1/sources','/intelligence':'/api/v1/diagnostics'
};
(async()=>{
  for(const [page,path] of Object.entries(expected)){
    const calls=[];
    const ctx=vm.createContext({page,calls,performance:{now:()=>10},
      session:{warningAt:100},serverNow:()=>1,networkAllowed:()=>true,
      networkStatus:{textContent:''},formatPanama:()=> 'fecha',
      debugRead:async target=>{calls.push(target);return {status:200,data:{}};},
      dashboardBatch:key=>[{key}],clearNetwork:()=>{},recover:()=>{},renderNetwork:()=>{}});
    await vm.runInContext(catalog+config+'\nconst networkCurrent=networkConfig[page];let networkEpoch=0,networkBusy=false,networkBatches={};\n'+updater+'\nupdateNetwork();',ctx);
    assert.deepEqual(calls,[path]);
    const result=vm.runInContext('({busy:networkBusy, count:Object.keys(networkBatches).length, error:networkBatches[networkCurrent.key]?.error})',ctx);
    assert.equal(result.busy,false);assert.equal(result.count,1);assert.equal(result.error,undefined);
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
"""
        result = subprocess.run(['node', '-e', code, str(UI / 'static/app.js')],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


# Las pruebas de presentación siguen activas offline; HTTP requiere el entorno API.
API_AVAILABLE = all(importlib.util.find_spec(name) is not None
                    for name in ('fastapi', 'httpx', 'pydantic', 'uvicorn'))


# Verificamos la separación entre estado público y detalle autenticado, incluida la revocación de permisos durante la consulta.
@unittest.skipUnless(API_AVAILABLE and os.geteuid() != 0, 'API S08 con dependencias y sin root')
class HealthHttpTests(unittest.TestCase):
    # Comprobamos la separación de la proyección pública y el detalle autorizado mediante un cliente HTTP aislado; no modificamos identidades ni servicios reales.
    def test_public_minimum_and_protected_detail(self):
        """La consulta pública no entrega el detalle; las denegaciones se resuelven en servidor."""
        from fastapi import FastAPI, HTTPException
        from fastapi.testclient import TestClient
        from api import health_http as H
        app = FastAPI()
        H.register_health(app, ROOT)
        status = {'schema':'NETLAB360_OPERATIONAL_HEALTH_V1','state':'NORMAL',
                  'observed_at_utc':'2026-12-13T05:00:00+00:00','valid_for_ms':1000}
        snapshot = {'private_test_marker': True}
        with TestClient(app) as client, patch.object(H,'collect',return_value=(status,snapshot)):
            with patch.object(H.identity_access,'authorize',side_effect=HTTPException(401)):
                self.assertEqual(client.get('/api/v1/network-status').json(),status)
                self.assertEqual(client.get('/api/v1/operational-health').status_code,401)
            with patch.object(H.identity_access,'authorize',return_value={'role':'VIEWER'}):
                self.assertEqual(client.get('/api/v1/operational-health').json()['snapshot'],snapshot)
                self.assertEqual(client.get('/api/v1/operational-health?dest=x').status_code,400)
            with patch.object(H.identity_access,'authorize',side_effect=[{'role':'VIEWER'},{'role':'MASTER'}]):
                self.assertEqual(client.get('/api/v1/operational-health').status_code,403)
            self.assertEqual(client.get('/api/v1/network-status?dest=x').status_code,400)
            self.assertEqual(client.post('/api/v1/network-status').status_code,405)
