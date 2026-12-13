/* Auditamos acceso real sin sesión y una muestra sintética de componentes de la UI.
 * No navegamos rutas administrativas, no enviamos formularios ni exportamos secretos. */
'use strict';
const fs=require('node:fs');
const path=require('node:path');
const assert=require('node:assert/strict');
const [toolRoot,uiRoot,out,engine]=process.argv.slice(2);
if(!toolRoot||!uiRoot||!out)throw Error('ARGUMENTS_REQUIRED');
const engines=require(path.join(toolRoot,'node_modules/playwright'));
if(!['chromium','firefox','webkit'].includes(engine))throw Error('ENGINE_REQUIRED');
const browserType=engines[engine];
const axe=path.join(toolRoot,'node_modules/axe-core/axe.min.js');
const css=fs.readFileSync(path.join(uiRoot,'static/styles.css'),'utf8');
const rows=[]; // Cada motor dispone de un registro separado.
// Limitamos la evaluación a categorías WCAG; reportamos también los casos incompletos.
async function audit(page,scope,theme,width){
  if(!await page.evaluate(()=>typeof window.axe!=="undefined"))await page.addScriptTag({path:axe});
  const result=await page.evaluate(async()=>{
    const r=await axe.run({runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa']}});
    const compact=x=>({id:x.id,impact:x.impact,nodes:x.nodes.map(n=>({target:n.target}))});
    return {violations:r.violations.map(compact),incomplete:r.incomplete.map(compact),passes:r.passes.length};
  });
  rows.push({engine,scope,theme,width,...result});
}
// Comparamos los estilos calculados del chip y las pistas, sin usar datos de producción en el fixture.
async function fixture(page,theme,width,expected){
  await page.goto('about:blank');
  const states=['normal','degraded','fault','recovery','maintenance','unknown'];
  const labels=['En línea','Degradada','En fallo','En recuperación','En mantenimiento','Sin información'];
  await page.setContent(`<!doctype html><html lang="es" data-theme="${theme}"><head><title>Validación sintética NETLAB360</title></head><body><main id="main"><section id="home-view"><h1>Validación sintética</h1><div class="dashboard-grid">${Array.from({length:7},(_,i)=>`<section class="panel"><h2>Indicador ${i+1}</h2><p class="metric" data-state="normal">1/1</p></section>`).join('')}</div><section class="panel"><h2>Estados de prueba</h2><div class="dashboard-table-wrap" tabindex="0" role="region" aria-label="Recursos operacionales"><table class="dashboard-table nl-resource-table"><thead><tr><th scope="col">Recurso</th><th scope="col">Estado</th><th scope="col">Comprobación</th></tr></thead><tbody>${states.map((s,i)=>`<tr><td>Recurso ${i+1}</td><td data-state="${s}"><span class="nl-status-chip">${labels[i]}</span></td><td>Dato sintético</td></tr>`).join('')}</tbody></table></div></section></section></main></body></html>`);
  await page.addStyleTag({content:css});
  const measured=await page.evaluate(()=>{
    const lum=c=>{const n=c.match(/[\d.]+/g).slice(0,3).map(x=>Number(x)/255).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4);return n[0]*.2126+n[1]*.7152+n[2]*.0722;};
    return {columns:getComputedStyle(document.querySelector('.dashboard-grid')).gridTemplateColumns.trim().split(/\s+/).length,
      chips:[...document.querySelectorAll('.nl-status-chip')].map(x=>{const s=getComputedStyle(x);const a=lum(s.color),b=lum(s.backgroundColor);return {state:x.parentElement.dataset.state,ratio:(Math.max(a,b)+.05)/(Math.min(a,b)+.05),fg:s.color,bg:s.backgroundColor};})};
  });
  rows.push({engine,scope:'fixture-layout',theme,width,expected,...measured,passed:measured.columns===expected&&measured.chips.every(x=>x.ratio>=7)});
  await audit(page,'fixture-axe',theme,width);
}
(async()=>{
  let browser;
  try{
    // Ejecutamos como operador; conservamos la protección de Chromium y los modos normales de Firefox y WebKit.
    browser=await browserType.launch(engine==="chromium"?{headless:true,chromiumSandbox:true}:{headless:true});
    for(const theme of ['light','dark']){
      const context=await browser.newContext({colorScheme:theme,viewport:{width:1440,height:900},bypassCSP:true});
      // bypassCSP solo facilita inyectar axe en este contexto de auditoría; no cambiamos cabeceras del portal.
      await context.route('**/*',route=>{const req=route.request();return req.method()==='GET'&&req.url().startsWith('http://127.0.0.1:9140/')?route.continue():route.abort();});
      await context.addInitScript(t=>{if(location.origin==='http://127.0.0.1:9140')localStorage.setItem('netlab360.theme.v1',t);},theme);
      const page=await context.newPage();
      await page.goto('http://127.0.0.1:9140/login',{waitUntil:'domcontentloaded',timeout:15000});
      await page.locator('#public-network-health').waitFor({state:'visible',timeout:10000});
      for(const width of [1440,390]){
        await page.setViewportSize({width,height:900});
        await audit(page,'login-real',theme,width);
        await page.screenshot({path:path.join(out,`login-${theme}-${width}.png`)});
      }
      for(const [width,expected] of [[1920,5],[1440,4],[1100,3],[800,2],[390,1]]){
        await page.setViewportSize({width,height:900});
        await fixture(page,theme,width,expected);
      }
      await context.close();
    }
  }catch(e){rows.push({engine,scope:'execution-error',error:String(e.message).slice(0,1500)});}
  finally{if(browser)await browser.close();fs.writeFileSync(path.join(out,'auditoria.json'),JSON.stringify(rows,null,2)+'\n',{mode:0o600});}
  const errors=rows.filter(x=>x.scope==='execution-error').length;
  const layout=rows.filter(x=>x.scope==='fixture-layout');
  const audits=rows.filter(x=>Array.isArray(x.violations));
  const violations=audits.reduce((n,x)=>n+x.violations.length,0);
  const incomplete=audits.reduce((n,x)=>n+x.incomplete.length,0);
  console.log(JSON.stringify({engine,errors,layout:layout.length,layoutPassed:layout.filter(x=>x.passed).length,audits:audits.length,violations,incomplete,scope:'login real sin sesión y fixture sintético; no acredita vistas autenticadas'}));
  process.exitCode=errors||layout.length!==10||layout.some(x=>!x.passed)||audits.length!==14||violations?2:0;
})();
