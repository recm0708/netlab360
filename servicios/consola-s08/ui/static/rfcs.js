/* Solicitamos y aprobamos intervenciones mediante contratos protegidos del servidor. */
function createRfcView(identity, request, onTransition=()=>{}) {
  const select = document.getElementById("rfc-action");
  const propose = document.getElementById("rfc-propose");
  const notice = document.getElementById("rfc-notice");
  const detail = document.getElementById("rfc-selection");
  const rows = document.getElementById("rfc-rows");
  let catalog = [], current = [], queue = [], busy = false, epoch = 0, enabled = false, pending = null, lastRead = -Infinity;
  let resilience = null, catalogSignature = null, contextSignature = null, catalogCurrent = false;
  let reading=false, tablesCurrent=false, mutationEpoch=0;
  const context = document.getElementById("rfc-context"), ordinary = document.getElementById("rfc-ordinary-tests"), extensions = document.getElementById("rfc-extension-list");
  const auditPanel=document.getElementById('rfc-audit-panel'),auditRows=document.getElementById('rfc-audit-rows'),auditHead=document.getElementById('rfc-audit-head'),auditStatus=document.getElementById('rfc-audit-status'),auditPrev=document.getElementById('rfc-audit-prev'),auditNext=document.getElementById('rfc-audit-next');
  let auditOffset=0,auditMore=null,auditBusy=false;
  let approvalEnabled=false, executableActions=new Set();
  let approvalDialog=null;
  const labels = {PENDING:"Pendiente de autorización", CLAIMED:"Autorización consumida", LINKED:"Vinculada al ejecutor", VERIFIED:"Restauración verificada", CANCELLED:"Cancelada", EXPIRED:"Expirada", FAILED_NO_STIMULUS:"Fallida sin estímulo", FAILED_BASELINE_VERIFIED:"Fallida; línea base verificada", REVIEW_REQUIRED:"Revisión requerida"};
  // Traducimos exclusivamente la presentación; la acción y los identificadores originales siguen en el contrato.
  const scenarioNames={WAN_PRIMARY:"Interrupción del enlace principal HQ–S1",WAN_PRIMARY_S2:"Interrupción del enlace principal HQ–S2",OSPF_COST:"Modificación controlada del costo OSPF",HTTP_HA:"Conmutación por alta disponibilidad HTTP",HTTP_FRONTEND_DOWN:"Interrupción temporal del frontal HTTP HQ",LACP_MEMBER:"Interrupción de un miembro LACP",SDN_PORT:"Interrupción de un puerto SDN",HQ_LATENCY:"Incremento temporal de latencia en HQ",WAN_ISOLATE_ALL:"Aislamiento de enlaces WAN",MULTISITE_ISOLATE:"Aislamiento lógico multisede"};
  const reasons={REQUESTED:"Solicitud registrada",ADMIN_CONSUMED:"Autorización consumida",ADMIN_BOUND:"Intervención vinculada",ADMIN_BASELINE_RESTORED:"Condición inicial restablecida",ADMIN_TERMINAL_RECONCILED:"Resultado administrativo conciliado",TTL_OR_BOOT:"Solicitud vencida o invalidada por reinicio",OWNER_CANCELLED:"Cancelada por el solicitante"};
  function scenarioName(action){
    if(Object.hasOwn(scenarioNames,action))return scenarioNames[action];
    const match=/^(WAN_BACKUP|LAN_PORT|LAN_SWITCH|ROUTER_ISOLATE|SITE_ISOLATE|VLAN_GATEWAY|VLAN_SEGMENT)_(HQ|S1|S2|[0-9]{3})$/.exec(action);
    const families={WAN_BACKUP:"Interrupción del enlace de respaldo HQ–",LAN_PORT:"Interrupción de puerto LAN de ",LAN_SWITCH:"Interrupción del switch lógico de ",ROUTER_ISOLATE:"Aislamiento lógico del router ",SITE_ISOLATE:"Aislamiento lógico de la sede ",VLAN_GATEWAY:"Interrupción de la puerta de enlace VLAN ",VLAN_SEGMENT:"Aislamiento del segmento VLAN "};
    return match?families[match[1]]+match[2]:(catalog.find(s=>s.action===action)?.stimulus||String(action??"—"));
  }
  // La referencia abreviada es visual, no una clave: dejamos visible el valor completo al enfocar o seleccionar.
  function referenceCell(row,value,prefix,sequence){
    const td=cell(row,"");
    if(typeof value!=="string"||!/^[a-f0-9]{32}$/.test(value)){td.textContent="—";return td;}
    const code=document.createElement("code");
    code.className="rfc-reference";code.tabIndex=0;code.title=value;
    code.setAttribute("role","button");code.setAttribute("aria-label","Mostrar identificador completo: "+prefix+" "+value);
    const short=prefix+"-"+(Number.isSafeInteger(sequence)&&sequence>0?String(sequence).padStart(6,"0"):value.slice(0,6).toUpperCase())+"-"+value.slice(-6).toUpperCase();
    code.textContent=short;
    code.addEventListener("click",()=>{code.textContent=code.textContent===value?short:value;});
    code.addEventListener("keydown",event=>{if(event.key==="Enter"||event.key===" "){event.preventDefault();code.textContent=code.textContent===value?short:value;}});
    td.append(code);return td;
  }
  // Solo presentamos horas civiles acreditadas por el servidor; la duración sigue siendo monotónica.
  function dateText(value){
    if(typeof value!=="string"||!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(value))return "Sin registro";
    const date=new Date(value);
    if(!Number.isFinite(date.getTime()))return "Sin registro";
    const parts=Object.fromEntries(new Intl.DateTimeFormat("en-US",{timeZone:"America/Panama",day:"2-digit",month:"2-digit",year:"numeric",hour:"2-digit",minute:"2-digit",second:"2-digit",hour12:true}).formatToParts(date).map(p=>[p.type,p.value]));
    return `${parts.day}/${parts.month}/${parts.year} ${parts.hour}:${parts.minute}:${parts.second} ${parts.dayPeriod}`;
  }
  const canRead = () => location.pathname === "/rfcs" && identity() !== null;
  const mayRequest = () => canRead() && ["OPERATOR", "MASTER"].includes(identity().role);
  const canWrite = () => mayRequest() && identity().active;
  // Los controles reflejan el rol, la vigencia y el estado de la solicitud; no conceden autoridad.
  function controls() {
    // La consulta puede recorrer todo el catálogo sin conceder permiso de solicitud.
    const disabled = !canRead() || !catalog.length;
    if(select.disabled!==disabled)select.disabled=disabled;
    propose.hidden = !mayRequest();
    document.getElementById("rfc-own-panel").hidden = !mayRequest();
    document.getElementById("rfc-own-heading").textContent=approvalEnabled?"Solicitudes e intervenciones":"Solicitudes de la sesión";
    document.getElementById("rfc-catalog-heading").textContent = mayRequest() ? "Intervención supervisada" : "Catálogo de intervenciones";
    propose.textContent=approvalEnabled?"Iniciar intervención":"Solicitar intervención";
    propose.disabled = busy || !canWrite() || !enabled || !catalogCurrent || !tablesCurrent || !select.value || current.some(r=>r.state === "PENDING") || (approvalEnabled&&!executableActions.has(select.value));
    rows.querySelectorAll("button").forEach(b=>b.disabled=busy||!canWrite()||!enabled);
  }
  // Mostramos el alcance fijo y la restauración definidos por el catálogo.
  function describe() {
    const s = catalog.find(r=>r.action===select.value);
    detail.textContent = s ? `${scenarioName(s.action)}. Recurso afectado: ${s.resource}.` : "Seleccione un escenario del catálogo.";
    context.replaceChildren();
    const info = s && resilience?.scenarios?.[s.action];
    if (!info || info.execution_enabled !== false) return;
    for (const [title,value] of [["Objetivo",info.goal],["Impacto",info.impact],["Tiempo de protección de referencia",`${info.watchdog_seconds_reference} s (no garantiza la duración del ensayo)`],["Precondiciones",info.preconditions],["Comprobaciones requeridas",info.evidence_required],["Restauración",info.restoration],["Antecedentes",info.result]]) {
      const dt=document.createElement("dt"),dd=document.createElement("dd");dt.textContent=title;dd.textContent=String(value);context.append(dt,dd);
    }
  }
  // Invalidamos respuestas en vuelo y eliminamos la información de la sesión anterior.
  function reset() {
    approvalEnabled=false;executableActions.clear();
    if(approvalDialog){
      approvalDialog.close();
      approvalDialog.replaceChildren();
    }
    epoch++; mutationEpoch++; reading=false; tablesCurrent=false; busy=false; catalog=[]; current=[]; queue=[]; pending=null; enabled=false;lastRead=-Infinity;
    select.replaceChildren(); rows.replaceChildren(); detail.textContent=""; notice.textContent="Sin solicitudes cargadas.";
    resilience=null;catalogSignature=null;contextSignature=null;catalogCurrent=false;context.replaceChildren();ordinary.replaceChildren();extensions.replaceChildren();
    auditOffset=0;auditMore=null;auditBusy=false;auditPanel.hidden=true;auditRows.replaceChildren();auditHead.replaceChildren();auditStatus.textContent='';auditPrev.disabled=true;auditNext.disabled=true;controls();
  }
  function cell(row, value) { const c=document.createElement("td"); c.textContent=value; row.append(c); return c; }
  // El tiempo proviene del diario protegido; no extrapolamos cuando falta una medición.
  function executionText(row){
    return Number.isSafeInteger(row.execution_ms)&&row.execution_ms>=0&&typeof row.execution_live==='boolean'
      ? `${(row.execution_ms/1000).toFixed(1)} s${row.execution_live?' · En ejecución':''}` : '—';
  }
  // Proyectamos únicamente identificadores y estados reconocidos; usamos texto, no HTML recibido.
  function render() {
    rows.replaceChildren();
    for (const r of [...current,...queue.filter(q=>!current.some(r=>r.id===q.id))]) {
      if(!/^[a-f0-9]{32}$/.test(r.id)||! /^[a-f0-9]{64}$/.test(r.digest)||!Object.hasOwn(labels,r.state))continue;
      const tr=document.createElement("tr");
      cell(tr,scenarioName(r.action)+(current.some(x=>x.id===r.id)?"":" · "+r.actor));
      // El color corresponde al ciclo de la solicitud, no a salud de red ni autorización.
      const statusCell=cell(tr,labels[r.state]);
      statusCell.dataset.state=({PENDING:"warn",CLAIMED:"unknown",LINKED:"unknown",VERIFIED:"ok",CANCELLED:"unknown",EXPIRED:"unknown",FAILED_NO_STIMULUS:"fault",FAILED_BASELINE_VERIFIED:"fault",REVIEW_REQUIRED:"warn"})[r.state];
      if(typeof presentStateCell==="function")presentStateCell(statusCell);
      cell(tr,r.state==="PENDING"&&Number.isFinite(r.remaining_seconds)?`${r.remaining_seconds} s`:"—");
      referenceCell(tr,r.id,"INT",r.display_seq);
      if(r.state==="PENDING") {
        const action=cell(tr,"");
        const actions=document.createElement("div");actions.className="rfc-row-actions";action.append(actions);
        if(current.some(x=>x.id===r.id)){const b=document.createElement("button");b.type="button";b.className="secondary";b.textContent="Cancelar";b.addEventListener("click",()=>void mutate("cancel",{id:r.id}));actions.append(b);}
        if(approvalEnabled&&executableActions.has(r.action)){
          const approve=document.createElement("button");
          approve.type="button";
          approve.textContent="Autorizar";
          approve.addEventListener("click",()=>openApproval(r));
          actions.append(approve);
        }
      } else { referenceCell(tr,r.admin_id,"RFC",r.display_seq); }
      cell(tr,executionText(r));
      cell(tr,dateText(r.started_utc));
      rows.append(tr);
    }
    if(!current.length&&!queue.length){const tr=document.createElement("tr");const td=cell(tr,"No hay solicitudes de esta sesión.");td.colSpan=7;rows.append(tr);}
    controls();
  }
  // La tabla de auditoría se vuelve a validar al recibir datos y nunca habilita acciones.
  async function readAudit(offset=auditOffset){
    const owner=identity(), token=epoch, version=mutationEpoch;
    const allowed=document.documentElement.dataset.identityMode==='v4'&&owner&&['MASTER','AUDITOR','SUPPORT'].includes(owner.role)&&canRead();
    auditPanel.hidden=!allowed;
    if(!allowed||auditBusy)return;
    auditBusy=true;auditPrev.disabled=true;auditNext.disabled=true;
    try{
      const response=await request('/api/v1/rfcs/audit?offset='+offset);
      if(!response.ok)throw Error('TRACE_UNAVAILABLE');
      const data=await response.json();
      if(token!==epoch||version!==mutationEpoch||!canRead()||identity()?.csrf!==owner.csrf)return;
      const summary=owner.role==='SUPPORT';
      if(data.scope!==(summary?'summary':'full')||!Array.isArray(data.records)||data.network_mutations_authorized!==false)throw Error('TRACE_INVALID');
      const columns=summary?[['action','Escenario'],['state','Estado'],['count','Cantidad']]:[['id','Identificador'],['actor','Usuario'],['action','Escenario'],['state','Estado'],['admin_id','Referencia'],['reason','Resultado'],['execution_ms','Tiempo de ejecución'],['finished_utc','Fecha y hora de finalización']];
      auditHead.replaceChildren();auditRows.replaceChildren();
      for(const [key,title] of columns){const th=document.createElement('th');th.textContent=title;auditHead.append(th);}
      for(const record of data.records){const tr=document.createElement('tr');for(const [key] of columns){if(key==="id"||key==="admin_id")referenceCell(tr,record[key],key==="id"?"INT":"RFC",record.display_seq);else cell(tr,key==="state"?(labels[record[key]]||record[key]):key==="execution_ms"?executionText(record):key==="finished_utc"?dateText(record[key]):key==="action"?scenarioName(record[key]):key==="reason"?(reasons[record[key]]||String(record[key]??"—").replaceAll("_"," ").toLowerCase()):String(record[key]??"—"));}auditRows.append(tr);}
      auditOffset=data.offset;auditMore=data.next_offset;auditStatus.textContent=data.records.length?'Consulta de solo lectura · Página '+(auditOffset/20+1):'No hay registros disponibles.';
    }catch{if(token===epoch&&version===mutationEpoch){auditRows.replaceChildren();auditHead.replaceChildren();auditMore=null;auditStatus.textContent='No se pudo confirmar la trazabilidad.';}}
    finally{if(token===epoch){auditBusy=false;auditPrev.disabled=auditOffset===0;auditNext.disabled=auditMore===null;}}
  }
  auditPrev.addEventListener('click',()=>void readAudit(Math.max(0,auditOffset-20)));
  auditNext.addEventListener('click',()=>{if(auditMore!==null)void readAudit(auditMore);});
  // Contrastamos la sesión después de cada consulta para descartar respuestas de otra identidad.
  async function read(refreshCatalog=false) {
    if(!canRead())return;
    const owner=identity(), token=epoch, version=mutationEpoch;
    const still=()=>token===epoch && version===mutationEpoch && canRead() && identity().csrf===owner.csrf;
    // El catálogo se consulta al entrar o por renovación explícita, no al sondear tablas.
    if(refreshCatalog||!catalogCurrent||!catalog.length){
    const res=await request("/api/v1/rfcs/catalog");if(!res.ok)throw Error("CATALOG_UNAVAILABLE");
    const data=await res.json();if(!still())return;
    if(!Array.isArray(data.scenarios)||data.network_mutations_authorized!==false)throw Error("CATALOG_INVALID");
    enabled=data.supervised_requests_enabled===true;
    approvalEnabled=data.web_approval_enabled===true && owner.role==='MASTER';
    executableActions=new Set(Array.isArray(data.web_executable_actions)?data.web_executable_actions:[]);
    const signature=JSON.stringify(data.scenarios), extra=data.resilience;
    const nextContext=JSON.stringify(extra??null);
    // Una lista nativa enfocada puede seguir abierta. No cambiamos sus nodos ni la selección durante el sondeo.
    const changed=signature!==catalogSignature||nextContext!==contextSignature;
    catalogCurrent=!changed;
    if(changed&&(!catalog.length||document.activeElement!==select)){
      const prior=select.value;
      if(signature!==catalogSignature){
        catalog=data.scenarios;select.replaceChildren();
        // Agrupamos únicamente las acciones entregadas por el catálogo autorizado.
        const groups=new Map();
        for(const s of catalog){
          if(!groups.has(s.family)){const group=document.createElement("optgroup");group.label=s.family;groups.set(s.family,group);select.append(group);}
          const op=document.createElement("option");op.value=s.action;op.textContent=scenarioName(s.action);groups.get(s.family).append(op);
        }
        if(catalog.some(s=>s.action===prior))select.value=prior;
      }
      if(nextContext!==contextSignature){
        resilience=null;ordinary.replaceChildren();extensions.replaceChildren();
        if(extra?.schema==="NETLAB360_RESILIENCE_CONTEXT_V1"&&extra.network_mutations_authorized===false&&Array.isArray(extra.ordinary_tests)&&Array.isArray(extra.extensions)&&extra.ordinary_tests.length<=7&&extra.extensions.length<=12){
          resilience=extra;
          for(const row of extra.ordinary_tests){const li=document.createElement("li");li.textContent=`${row.title} · ${row.selections} ${row.selections===1?"selección":"selecciones"} del catálogo`;ordinary.append(li);}
          for(const row of extra.extensions){if(row.status!=="DESIGN_ONLY"||row.execution_enabled!==false)continue;const li=document.createElement("li"),title=document.createElement("strong");title.textContent=`${row.title}:`;li.append(title," "+row.limit);extensions.append(li);}
        }
      }
      catalogSignature=signature;contextSignature=nextContext;catalogCurrent=true;describe();
    }
    }
    if(!still())return;
    void readAudit();
    if(!["OPERATOR","MASTER"].includes(owner.role)||!enabled){current=[];render();notice.textContent=!["OPERATOR","MASTER"].includes(owner.role)?"Consulta de solo lectura. Puede revisar los escenarios sin registrar solicitudes.":"Solicitudes persistentes no habilitadas en esta instancia.";return;}
    const rr=await request("/api/v1/rfcs/requests");if(!rr.ok)throw Error("REQUESTS_UNAVAILABLE");
    const body=await rr.json();if(!still())return;
    if(body.ok!==true||!Array.isArray(body.requests)||body.network_mutations_authorized!==false)throw Error("REQUESTS_INVALID");
    const nextQueue=[];
    if(approvalEnabled){
      let offset=0;
      // Recorremos todas las páginas vigentes, sin convertir esta lectura en autorización.
      for(let page=0;page<52;page++){
        const response=await request("/api/v1/rfcs/audit?scope=approval&offset="+offset);
        if(!response.ok)throw Error("APPROVAL_QUEUE_UNAVAILABLE");
        const data=await response.json();
        if(!still())return;
        if(data.scope!=="approval"||!Array.isArray(data.records)||data.network_mutations_authorized!==false)throw Error("APPROVAL_QUEUE_INVALID");
        nextQueue.push(...data.records);
        if(data.next_offset===null)break;
        if(data.next_offset!==offset+20)throw Error("APPROVAL_QUEUE_INVALID");
        offset=data.next_offset;
      }
    }
    if(!still())return;
    const recovering=!tablesCurrent;
    queue=nextQueue; current=body.requests; tablesCurrent=true;
    if(pending && current.some(r=>r.id===pending.id))pending=null; render();
    if(refreshCatalog||recovering||!notice.textContent)notice.textContent=!catalogCurrent?"Catálogo actualizado en origen; termine de seleccionar para renovar las opciones.":(approvalEnabled?"Seleccione Iniciar intervención o autorice una solicitud pendiente con MFA.":"La preparación no ejecuta cambios; requiere autorización protegida.");
  }
  // Acotamos el sondeo y evitamos consultas simultáneas; el fallo no implica actuación.
  async function sync(force=false) {
    if(!canRead()||reading||busy||document.hidden||(!force&&performance.now()-lastRead<5000))return;
    lastRead=performance.now();reading=true;const token=epoch, version=mutationEpoch;
    try {await read(force&&!approvalDialog?.open);}catch{if(token===epoch&&version===mutationEpoch){if(force)catalogCurrent=false;tablesCurrent=false;controls();notice.textContent="No se pudo consultar el broker. Reintentaremos automáticamente; no se ha confirmado ninguna actuación.";}}
    finally{if(token===epoch){reading=false;controls();}}
  }
  // Las escrituras se limitan a solicitar o cancelar; un resultado incierto no se interpreta como éxito.
  async function mutate(op, body) {
    if(!canWrite()||!enabled||busy)return;
    const owner=identity(),token=epoch;mutationEpoch++;busy=true;controls();
    try {
      const url=op==="request"?"/api/v1/rfcs/requests":"/api/v1/rfcs/requests/"+body.id+"/cancel";
      const res=await request(url,{method:"POST",headers:{"Content-Type":"application/json","X-CSRF-Token":owner.csrf},body:JSON.stringify(op==="request"?body:{})});
      if(token!==epoch||!canRead()||identity().csrf!==owner.csrf)return;
      if(!res.ok)throw Error("REQUEST_UNCONFIRMED");
      const data=await res.json();if(data.ok!==true||data.network_mutations_authorized!==false)throw Error("REQUEST_DENIED");
      if(op==="request")pending=null;await read();onTransition();
    }catch{if(token===epoch)notice.textContent="Resultado no confirmado. Consultaremos el historial automáticamente antes de reintentar.";}
    finally{if(token===epoch){busy=false;controls();}}
  }

  // Solicitamos factores nuevos sin conservarlos en el estado de la vista.
  function openApproval(row,direct=false){
    if(!approvalEnabled||!executableActions.has(row.action)||!canWrite()||busy||approvalDialog?.open||row.state!=="PENDING")return;
    const owner=identity(),token=epoch;

    // Creamos el diálogo únicamente al solicitar una autorización.
    if(!approvalDialog){
      approvalDialog=document.createElement("dialog");
      approvalDialog.className="nl-rfc-approval-dialog";
      approvalDialog.setAttribute("aria-labelledby","rfc-approval-title");
      approvalDialog.setAttribute("aria-describedby","rfc-approval-description");
      document.body.append(approvalDialog);
    }

    approvalDialog.replaceChildren();

    const form=document.createElement("form");
    const header=document.createElement("div");
    header.className="nl-dialog-heading";
    const heading=document.createElement("h2");
    heading.id="rfc-approval-title";
    heading.textContent="Autorizar intervención";
    header.append(heading);
    const content=document.createElement("div");
    content.className="nl-dialog-content";

    const description=document.createElement("p");
    description.id="rfc-approval-description";
    description.className="rfc-approval-description";
    const selected=catalog.find(s=>s.action===row.action);
    description.textContent=scenarioName(row.action)+". Recurso afectado: "+(selected?.resource||"—")+". "
      +(row.action==="OSPF_COST"?"El costo se modificará temporalmente de 100 a 150. ":"")
      +"Al confirmar, NETLAB360 verificará los requisitos de autorización y el retorno a la condición inicial."+(direct?" La solicitud se registrará al confirmar.":" La solicitud debe seguir vigente.");

    const password=document.createElement("input");
    password.type="password";
    password.required=true;
    password.maxLength=128;
    password.autocomplete="current-password";
    password.placeholder="Ingrese su contraseña actual";

    const code=document.createElement("input");
    code.type="text";
    code.inputMode="numeric";
    code.pattern="[0-9]{6}";
    code.maxLength=6;
    code.required=true;
    code.autocomplete="one-time-code";
    code.placeholder="Ingrese los 6 dígitos";

    const passwordLabel=document.createElement("label");
    passwordLabel.className="rfc-approval-field";
    const passwordTitle=document.createElement("span");
    passwordTitle.textContent="Contraseña actual";
    passwordLabel.append(passwordTitle,password);

    const codeLabel=document.createElement("label");
    codeLabel.className="rfc-approval-field";
    const codeTitle=document.createElement("span");
    codeTitle.textContent="Código MFA";
    codeLabel.append(codeTitle,code);

    const confirm=document.createElement("button");
    confirm.type="submit";
    confirm.textContent="Autorizar y ejecutar";

    const cancel=document.createElement("button");
    cancel.type="button";
    cancel.className="secondary";
    cancel.textContent="Cancelar";
    cancel.addEventListener("click",()=>approvalDialog.close());

    const actions=document.createElement("div");
    actions.className="dialog-actions";
    actions.append(cancel,confirm);
    content.append(description,passwordLabel,codeLabel,actions);
    form.append(header,content);
    approvalDialog.append(form);

    approvalDialog.onclose=()=>{
      password.value="";
      code.value="";
      approvalDialog.replaceChildren();
    };

    form.addEventListener("submit",async event=>{
      event.preventDefault();
      if(!approvalDialog.open||busy||!approvalEnabled||!canWrite()||token!==epoch
        ||identity()?.csrf!==owner.csrf)return;

      // Vinculamos los factores al escenario confirmado sin conservarlos en el estado de la vista.
      const proof={password:password.value,code:code.value};
      password.value="";
      code.value="";
      mutationEpoch++;busy=true;
      approvalDialog.close();
      controls();

      const still=()=>token===epoch&&canWrite()&&approvalEnabled&&identity()?.role==="MASTER"&&identity()?.csrf===owner.csrf;
      const headers={"Content-Type":"application/json","X-CSRF-Token":owner.csrf};
      notice.textContent="Autorización en trámite. Esperando resultado del controlador.";

      let monitoring=false, timer=null;
      // Durante la aprobación consultamos la ejecución, sin volver a enviar ninguna mutación.
      async function monitor(target, own){
        if(!monitoring||!still())return;
        try{
          let item=null;
          if(own){
            const response=await request('/api/v1/rfcs/requests/'+target.id);
            if(response.ok){
              const data=await response.json();
              if(data.network_mutations_authorized===false)item=data.request;
            }
          }else{
            // La solicitud de OPERATOR puede aparecer en una página histórica distinta.
            for(let offset=0,page=0;page<52&&monitoring&&still();page++){
              const response=await request('/api/v1/rfcs/audit?offset='+offset);
              if(!response.ok)break;
              const data=await response.json();
              if(data.scope!=='full'||data.network_mutations_authorized!==false||!Array.isArray(data.records))break;
              item=data.records.find(r=>r.id===target.id);
              if(item||data.next_offset!==offset+20)break;
              offset=data.next_offset;
            }
          }
          if(monitoring&&still()&&item?.id===target.id&&item.action===target.action&&Object.hasOwn(labels,item.state)){
            // Conservamos el vínculo interno y actualizamos solo la fila confirmada.
            const update=r=>r.id===target.id?{...r,...item}:r;
            const changed=[...current,...queue].some(r=>r.id===target.id&&r.state!==item.state);
            current=current.map(update);queue=queue.map(update);render();void readAudit();
            if(changed)onTransition();
          }
          if(monitoring&&still())
            notice.textContent=item?.id===target.id&&item.execution_live===true&&Number.isSafeInteger(item.execution_ms)&&item.execution_ms>=0
              ? 'Intervención en ejecución · '+executionText(item)
              : 'Autorización en trámite. Medición de ejecución no disponible.';
        }catch{
          // La falta de medición no demuestra un fallo ni una restauración.
          if(monitoring&&still())notice.textContent='Autorización en trámite. Medición de ejecución no disponible.';
        }
        if(monitoring&&still())timer=window.setTimeout(()=>void monitor(target,own),2000);
      }
      try{
        let target=row;
        if(direct){
          // Iniciamos el TTL solo tras la confirmación explícita; nunca recreamos una petición incierta.
          if(!still()||pending||current.some(r=>r.state==="PENDING"))throw Error("REQUEST_BUSY");
          const id=Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,"0")).join("");
          const proposal={id,action:row.action};
          pending=proposal;
          const created=await request("/api/v1/rfcs/requests",{method:"POST",headers,body:JSON.stringify(proposal)});
          if(!still())return;
          if(!created.ok)throw Error("REQUEST_UNCONFIRMED");
          const data=await created.json();
          if(!still())return;
          target=data.request;
          if(data.ok!==true||data.network_mutations_authorized!==false||target?.id!==id||target.action!==row.action||target.state!=="PENDING"||!/^[a-f0-9]{64}$/.test(target.digest))throw Error("REQUEST_UNCONFIRMED");
          pending=null;
          // La fila aparece únicamente cuando el servidor confirma su creación.
          current=[target,...current.filter(r=>r.id!==target.id)];render();
          void readAudit();onTransition();
        }
        if(!still())return;
        const payload=JSON.stringify({digest:target.digest,...proof});
        proof.password="";proof.code="";
        if(typeof window.setTimeout==='function'){
          monitoring=true;
          timer=window.setTimeout(()=>void monitor(target,direct||current.some(r=>r.id===target.id)),1000);
        }
        const response=await request(
          "/api/v1/rfcs/requests/"+target.id+"/approve",
          {method:"POST",headers,body:payload}
        );

        if(token!==epoch||!canRead()||identity()?.csrf!==owner.csrf)return;

        if(!response.ok)throw Error("APPROVAL_UNCONFIRMED");

        const result=await response.json();

        if(result.id!==target.id||![
          "VERIFIED","FAILED_NO_STIMULUS","REVIEW_REQUIRED"
        ].includes(result.state))throw Error("INVALID_RESULT");

        monitoring=false;
        if(timer!==null)window.clearTimeout(timer);
        await read();onTransition();

        notice.textContent=result.state==="VERIFIED"
          &&result.restoration_verified===true
          ?"Restauración verificada por el controlador."
          :"Intervención no confirmada como satisfactoria. Consulte su estado.";

      }catch{
        if(token===epoch)notice.textContent=
          "Autorización rechazada o resultado no confirmado. Consulte el historial; no se repetirá automáticamente.";
      }finally{
        monitoring=false;
        if(timer!==null)window.clearTimeout(timer);
        proof.password="";proof.code="";
        if(token===epoch){
          busy=false;
          controls();
          lastRead=-Infinity;
        }
      }
    });

    approvalDialog.showModal();
    password.focus();
  }

  select.addEventListener("change",()=>{describe();controls();});
  select.addEventListener("blur",()=>{if(!catalogCurrent){lastRead=-Infinity;void sync(true);}});
  propose.addEventListener("click",()=>{
    if(!canWrite()||busy||!enabled||!catalogCurrent||!tablesCurrent||!catalog.some(s=>s.action===select.value))return;
    // MASTER confirma el escenario antes de crear una solicitud; OPERATOR conserva la preparación separada.
    if(approvalEnabled){
      if(pending||current.some(r=>r.state==="PENDING")){notice.textContent="Consulte la solicitud pendiente antes de iniciar otra intervención.";return;}
      if(executableActions.has(select.value))openApproval({action:select.value,state:"PENDING"},true);
      return;
    }
    // Mantener el ID si se perdió la respuesta; un nuevo ID no es un reintento.
    if(pending && pending.action!==select.value){notice.textContent="Seleccione la intervención no confirmada o espere la conciliación automática.";return;}
    if(!pending){const id=Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,"0")).join("");pending={id,action:select.value};}
    void mutate("request",pending);
  });
  window.addEventListener("pagehide",reset);
  return {sync, reset, controls};
}

