/* Ejercitamos el sondeo real de rfcs.js con DOM aislado y transporte sintético de solo lectura. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
class Element {
  constructor(tag='div'){this.tag=tag;this.children=[];this.dataset={};this.listeners={};this.disabled=false;this.hidden=false;this.textContent='';this._value='';this.replacements=0;}
  get value(){if(this.tag==='select')return this._value||this.options[0]?.value||'';return this._value;}
  set value(value){this._value=value;}
  get options(){return this.children.flatMap(c=>c.tag==='optgroup'?c.children:c.tag==='option'?[c]:[]);}
  replaceChildren(...children){this.children=children;this.replacements++;if(this.tag==='select')this._value='';}
  append(...children){this.children.push(...children);}
  querySelectorAll(){return [];}
  addEventListener(name,fn){this.listeners[name]=fn;}
  setAttribute(name,value){this[name]=value;}
  showModal(){this.open=true;}
  close(){if(this.open){this.open=false;this.onclose?.();}}
  focus(){this.focused=true;}
}
(async()=>{
  const ids=new Map(),select=new Element('select');ids.set('rfc-action',select);
  const node=id=>{if(!ids.has(id))ids.set(id,new Element());return ids.get(id);};
  const document={getElementById:node,createElement:t=>new Element(t),documentElement:{dataset:{identityMode:'v4'}},hidden:false,activeElement:null};
  document.body=new Element('body');
  let now=0, actor={role:'OPERATOR',active:true,csrf:'synthetic'}, calls=[],pause=null;
  const row=(action,family='WAN')=>({action,family,resource:'fixture',stimulus:'Prueba '+action,restoration:'Retorno comprobado',execution_enabled:false});
  let catalog=[row('WAN_PRIMARY'),row('WAN_BACKUP_S1')];
  let approval=false, own=[];
  const payload=()=>({web_approval_enabled:approval,web_executable_actions:['WAN_PRIMARY'],scenarios:catalog,network_mutations_authorized:false,supervised_requests_enabled:true,resilience:{schema:'NETLAB360_RESILIENCE_CONTEXT_V1',network_mutations_authorized:false,ordinary_tests:[],extensions:[{title:"Router virtual",limit:"Límite de ensayo",status:"DESIGN_ONLY",execution_enabled:false}],scenarios:{}}});
  const request=async(url,options)=>{
    assert(!options?.method||options.method==='GET','El sondeo no puede escribir');calls.push(url);
    if(url.endsWith('/catalog')){if(pause)await pause;return {ok:true,json:async()=>payload()};}
    if(url.includes('/audit?'))return {ok:true,json:async()=>({scope:url.includes('scope=approval')?'approval':'full',records:[],next_offset:null,offset:0,network_mutations_authorized:false})};
    assert(url.endsWith('/requests'));return {ok:true,json:async()=>({ok:true,requests:own,network_mutations_authorized:false})};
  };
  const ctx=vm.createContext({document,location:{pathname:'/rfcs'},window:{addEventListener(){}},performance:{now:()=>now},console});
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../servicios/consola-s08/ui/static/rfcs.js'),'utf8'),ctx);
  const view=ctx.createRfcView(()=>actor,request);
  await view.sync(true);assert.equal(select.disabled,false);assert.equal(select.options.length,2);
  const scope=node('rfc-extension-list').children[0];assert.equal(scope.children[0].tag,'strong');assert.equal(scope.children[0].textContent,'Router virtual:');assert.equal(scope.children[1],' Límite de ensayo');
  select.value='WAN_BACKUP_S1';document.activeElement=select;const selected=select.options[1],before=select.replacements;
  let resume;pause=new Promise(r=>resume=r);now+=6000;const polling=view.sync();view.controls();assert.equal(select.disabled,false);assert.equal(select.replacements,before);resume();await polling;pause=null;
  assert.equal(select.options[1],selected);assert.equal(select.value,'WAN_BACKUP_S1');assert.equal(select.replacements,before);
  // Una modificación real se difiere hasta abandonar el control; no permite preparar contra catálogo obsoleto.
  catalog=[...catalog,row('LAN_PORT_HQ','LAN')];now+=6000;await view.sync();assert.equal(select.options.length,2);assert.equal(select.disabled,false);assert.equal(node('rfc-propose').disabled,true);
  document.activeElement=null;now+=6000;await view.sync();assert.equal(select.options.length,3);assert.equal(select.value,'WAN_BACKUP_S1');assert.equal(select.replacements,before+1);assert.equal(node('rfc-propose').disabled,false);
  // La pérdida de autorización y la limpieza de sesión prevalecen sobre la estabilidad visual.
  actor=null;view.reset();assert.equal(select.options.length,0);assert.equal(select.disabled,true);assert.equal(node('rfc-propose').disabled,true);
  // La aprobación se presenta como diálogo temático, con factores separados y acciones agrupadas.
  actor={role:'MASTER',active:true,csrf:'synthetic'};approval=true;
  own=[{id:'a'.repeat(32),digest:'b'.repeat(64),action:'WAN_PRIMARY',state:'PENDING',actor:'fixture',remaining_seconds:60}];
  await view.sync(true);
  const group=node('rfc-rows').children[0].children[4].children[0];
  assert.equal(group.className,'rfc-row-actions');assert.equal(group.children.length,2);
  group.children[1].listeners.click();
  const dialog=document.body.children[0],form=dialog.children[0],header=form.children[0],content=form.children[1];
  assert.equal(dialog.className,'nl-rfc-approval-dialog');assert.equal(dialog['aria-labelledby'],header.children[0].id);
  assert.equal(dialog['aria-describedby'],content.children[0].id);assert.equal(dialog.open,true);
  const pwd=content.children[1].children[1],mfa=content.children[2].children[1],actions=content.children[3];
  assert.equal(pwd.type,'password');assert.equal(pwd.focused,true);assert.equal(mfa.pattern,'[0-9]{6}');
  assert.equal(actions.className,'dialog-actions');assert.equal(actions.children[1].type,'submit');
  pwd.value='synthetic';mfa.value='123456';actions.children[0].listeners.click();
  assert.equal(dialog.open,false);assert.equal(pwd.value,'');assert.equal(mfa.value,'');assert.equal(dialog.children.length,0);
  console.log('RFC_SELECTOR=OK | SONDEO_ESTABLE | DIFERIMIENTO | SELECCION_CONSERVADA | SIN_ESCRITURAS');
})().catch(e=>{console.error(e);process.exitCode=1;});
