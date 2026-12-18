/* Preferencia visual compartida entre acceso y consola. No contiene datos de sesión. */
"use strict";


// Presentamos solo el titular autenticado; la abreviatura no participa en la autorización.
function paintHeaderIdentity(element, owner, displayName = "") {
  if (!element) return;
  if (!owner || !owner.username || !owner.role) {
    element.textContent=""; element.removeAttribute("title");
    element.removeAttribute("aria-label"); element.hidden=true; return;
  }
  const full=typeof displayName==="string"?displayName.trim().replace(/\s+/g," "):"";
  const words=full.split(" ");
  // Dos componentes son suficientes; no adivinamos apellidos compuestos ambiguos.
  let shown=owner.username;
  if(words.length===2&&words.every(word=>/^\p{L}[\p{L}\p{M}'’\-]*$/u.test(word))) {
    shown=words[1]+", "+Array.from(words[0])[0].toLocaleUpperCase("es")+".";
  }
  element.textContent=shown+" — "+owner.role;
  element.title=(full||owner.username)+" · "+owner.username+" · "+owner.role;
  element.setAttribute("aria-label",element.title); element.hidden=false;
}
globalThis.NetlabHeaderIdentity=Object.freeze({paint:paintHeaderIdentity});


/* Avisos de transiciones autorizadas. No modificamos lectura, atención ni estado de red. */
(() => {
  "use strict";
  const SOUND_KEY="netlab360.toast.sound.v1";
  const routes=new Set(["/wan","/lan","/observability","/administration","/topology","/services"]);
  const important=new Set(["warning","critical"]);
  const recent=(value,now,limit)=>{const age=now-Date.parse(value);return Number.isFinite(age)&&age>=-5000&&age<=limit;};
  const transition=(row,kind)=>JSON.stringify([row.rule,row.resource,row.started_at_utc,kind,kind==="security"?row.id??row.key??null:null]);
  function select(data,now,previous=new Set()){
    const rows=new Map(),observed=new Set();
    const valid=(row)=>row&&typeof row.rule==="string"&&typeof row.resource==="string"&&
      typeof row.title==="string"&&Number.isFinite(Date.parse(row.started_at_utc))&&important.has(row.severity);
    const put=(row,kind,stamp)=>{const key=transition(row,kind);if(!rows.has(key))rows.set(key,{key,row,kind,stamp});};
    const current=data?.current,history=data?.history,security=data?.security;
    const fresh=current?.transport==="OK"&&recent(current.queried_at_utc,now,45000)&&Array.isArray(current.records);
    if(fresh){
      for(const row of current.records){
        if(!valid(row))continue;
        if(row.state==="pending")observed.add(transition(row,"pending"));
        if(row.state==="firing"&&(recent(row.started_at_utc,now,120000)||previous.has(transition(row,"pending"))))put(row,"firing",row.started_at_utc);
      }
    }
    if(history?.transport==="OK"&&Array.isArray(history.records)){
      for(const row of history.records){
        if(!valid(row)||!recent(row.received_at_utc,now,120000))continue;
        if(row.event==="firing")put(row,"firing",row.received_at_utc);
        // La resolución recibida no equivale a retorno funcional. Exigimos un corte vigente completo sin alerta del mismo recurso.
        if(row.event==="resolved"&&Number.isFinite(Date.parse(row.ended_at_utc))&&Date.parse(row.ended_at_utc)>=Date.parse(row.started_at_utc)&&fresh&&!current.truncated&&
          !current.records.some(a=>a.rule===row.rule&&a.resource===row.resource))put(row,"resolved",row.received_at_utc);
      }
    }
    if(security?.transport==="OK"&&Array.isArray(security.records)){
      for(const row of security.records)if(valid(row)&&row.event==="security"&&recent(row.started_at_utc,now,120000))put(row,"security",row.started_at_utc);
    }
    // Conservamos activación y resolución en el orden cronológico sin duplicar Prometheus y Alertmanager.
    return {events:[...rows.values()].sort((a,b)=>Date.parse(a.stamp)-Date.parse(b.stamp)),observed:fresh&&!current.truncated?observed:previous};
  }
  function ledgerClaim(raw,scope,key,now){
    const entries=Array.isArray(raw)?raw.filter(x=>x&&/^[a-f0-9]{64}$/.test(x.key)&&/^[a-f0-9]{64}$/.test(x.scope)&&Number.isFinite(x.at)&&x.at<=now&&now-x.at<=300000).slice(-511):[];
    if(entries.some(x=>x.key===key&&x.scope===scope))return {entries,show:false};
    const allowed=entries.filter(x=>x.scope===scope&&x.shown===true&&now-x.at<30000).length<3;
    entries.push({key,scope,at:now,shown:allowed});return {entries,show:allowed};
  }
  const hash=async value=>Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(value))),x=>x.toString(16).padStart(2,"0")).join("");
  let generation=0, previous=new Set(), localSeen=new Set(), localTimes=[], region=null, panel=null, settingsButton=null, audio=null;
  const timers=new Set(), heldLocks=new Set();
  let pref=false, memoryLedger=[], gesture=null;
  // Conservamos exclusión temporal entre pestañas sin persistir huellas de sesión ni eventos.
  function holdLock(name,ms,still,locks=navigator.locks){
    return new Promise((resolve,reject)=>{
      let settled=false;
      const done=value=>{if(!settled){settled=true;resolve(value);}};
      const failed=error=>{if(!settled){settled=true;reject(error);}};
      try{
        Promise.resolve(locks.request(name,{ifAvailable:true},lock=>{
          if(!lock||!still()){done(false);return;}
          return new Promise(release=>{
            let id;
            const finish=()=>{clearTimeout(id);heldLocks.delete(finish);release();};
            heldLocks.add(finish);id=setTimeout(finish,ms);done(true);
          });
        })).then(()=>done(false),failed);
      }catch(error){failed(error);}
    });
  }
  // Recuperamos únicamente la preferencia enumerada de sonido y toleramos su indisponibilidad.
  function loadPref(){try{return localStorage.getItem(SOUND_KEY)==="on";}catch{return pref;}}
  // Actualizamos el estado accesible del control de audio cuando existe.
  function status(message){const node=panel?.querySelector(".toast-audio-status");if(node)node.textContent=message;}
  // Liberamos temporizadores, bloqueos, referencias y recursos de audio al cambiar de contexto.
  function reset(){
    generation++;previous=new Set();localSeen.clear();localTimes=[];memoryLedger=[];for(const release of [...heldLocks])release();for(const id of timers)clearTimeout(id);timers.clear();
    if(region)region.remove();if(panel)panel.remove();if(settingsButton)settingsButton.remove();region=null;panel=null;settingsButton=null;
    if(gesture){document.removeEventListener("pointerdown",gesture,true);document.removeEventListener("keydown",gesture,true);gesture=null;}
    if(audio){const old=audio;audio=null;void old.close().catch(()=>{});}
  }
  // A: resolución, C: aviso importante, D: crítico. Frecuencias y tiempos de las muestras aprobadas.
  const soundPatterns=Object.freeze({A:[[0,.24,880,880],[.34,.28,1100,1100]],C:[[0,.20,950,950],[.26,.20,660,660],[.52,.20,950,950],[.78,.20,660,660]],D:[[0,.36,600,1250],[.46,.36,600,1250]]});
  const audioEnd=new WeakMap();
  function patternFor(event){return event.kind==="resolved"?"A":event.row.severity==="critical"?"D":"C";}
  function tone(ctx,pattern="C"){
    if(!Object.hasOwn(soundPatterns,pattern))return false;
    const start=Math.max(ctx.currentTime,audioEnd.get(ctx)||0),pulses=soundPatterns[pattern];
    // No superponemos señales ni acumulamos una cola larga de audio.
    if(start-ctx.currentTime>1.4)return false;
    for(const [offset,length,from,to] of pulses){
      const t=start+offset,oscillator=ctx.createOscillator(),gain=ctx.createGain();
      oscillator.frequency.setValueAtTime(from,t);
      if(from!==to)oscillator.frequency.linearRampToValueAtTime(to,t+length);
      gain.gain.setValueAtTime(.001,t);
      gain.gain.linearRampToValueAtTime(.35,t+.018);
      gain.gain.setValueAtTime(.35,t+length-.045);
      gain.gain.exponentialRampToValueAtTime(.001,t+length);
      oscillator.connect(gain);gain.connect(ctx.destination);oscillator.start(t);oscillator.stop(t+length);
      oscillator.onended=()=>{oscillator.disconnect();gain.disconnect();};
    }
    const last=pulses.at(-1);audioEnd.set(ctx,start+last[0]+last[1]+.16);return true;
  }
  // Activamos el contexto de audio desde gestos reales, sin emitir una alerta artificial.
  async function armAudio(allowed,enabled=loadPref()){
    if(!allowed()||!enabled)return false;
    const g=generation;
    try{
      const Audio=globalThis.AudioContext||globalThis.webkitAudioContext;
      if(!Audio)throw Error("NO_AUDIO");
      if(!audio||audio.state==="closed")audio=new Audio();
      const ctx=audio;
      if(ctx.state!=="running")await ctx.resume();
      if(g!==generation||!allowed()||ctx.state!=="running")return false;
      status("Audio disponible para avisos.");return true;
    }catch{if(g===generation&&allowed())status("Audio no disponible; aviso visual conservado.");return false;}
  }
  // Construimos las preferencias de avisos sin duplicar el diálogo existente.
  function setup(menu,allowed){
    if(panel&&panel.isConnected)return;
    pref=loadPref();panel=document.createElement("dialog");panel.className="toast-settings";
    panel.setAttribute("aria-label","Preferencias de avisos");
    const heading=document.createElement("h2"),contents=document.createElement("div"),close=document.createElement("button");
    heading.textContent="Preferencias de avisos";contents.className="toast-preferences";
    settingsButton=document.createElement("button");settingsButton.type="button";settingsButton.className="secondary notification-icon";
    settingsButton.textContent="⚙";settingsButton.setAttribute("aria-label","Preferencias de avisos");settingsButton.title="Preferencias de avisos";
    close.type="button";close.className="secondary";close.textContent="Cerrar";
    settingsButton.addEventListener("click",()=>{if(allowed()&&!panel.open&&!document.querySelector("dialog[open]"))panel.showModal();});
    close.addEventListener("click",()=>{if(panel.open)panel.close();});
    panel.addEventListener("close",()=>{if(allowed()&&settingsButton?.isConnected)settingsButton.focus();});
    const label=document.createElement("label"),toggle=document.createElement("input"),test=document.createElement("button"),msg=document.createElement("span");
    toggle.type="checkbox";toggle.checked=pref;label.append(toggle,document.createTextNode(" Sonido de avisos"));
    test.type="button";test.className="secondary";test.textContent="Probar sonido";msg.className="toast-audio-status muted";msg.setAttribute("role","status");
    const sample=document.createElement("select");sample.setAttribute("aria-label","Señal de prueba");
    for(const [value,text] of [["C","Importante (C)"],["D","Crítica (D)"],["A","Resolución (A)"]]){const option=document.createElement("option");option.value=value;option.textContent=text;sample.append(option);}
    contents.append(label,sample,test,msg);panel.append(heading,contents,close);document.body.append(panel);menu.querySelector(".notification-controls")?.append(settingsButton);
    status(pref?"El audio se habilita con una interacción en esta página.":"Silencio activado.");
    gesture=event=>{if(event.isTrusted&&loadPref()&&audio?.state!=="running")void armAudio(allowed);};
    document.addEventListener("pointerdown",gesture,true);
    document.addEventListener("keydown",gesture,true);
    toggle.addEventListener("change",()=>{if(!allowed())return;pref=toggle.checked;try{localStorage.setItem(SOUND_KEY,pref?"on":"off");}catch{}status(pref?"Sonido habilitado.":"Silencio activado.");if(pref)void armAudio(allowed,true);});
    test.addEventListener("click",async()=>{
      if(!allowed())return;const g=generation;
      try{const Audio=globalThis.AudioContext||globalThis.webkitAudioContext;if(!Audio)throw Error("NO_AUDIO");
        if(!audio||audio.state==="closed")audio=new Audio();const ctx=audio;
        await ctx.resume();if(g!==generation||!allowed()||ctx.state!=="running")return;
        if(tone(ctx,sample.value))status("Prueba de audio reproducida; confirme que la escucha.");else status("Hay otra señal en reproducción.");
      }catch{if(g===generation&&allowed())status("Audio no disponible; se conservan los avisos visuales.");}
    });
  }
  // Presentamos avisos autorizados y distinguimos criticidad de resolución recibida.
  function display(event,menu,allowed,audioAllowed){
    if(!allowed())return;
    if(!region){region=document.createElement("section");region.className="netlab-toast-region";region.setAttribute("aria-label","Avisos recientes");document.body.append(region);}
    const article=document.createElement("article"),message=document.createElement("div"),title=document.createElement("strong"),detail=document.createElement("p"),actions=document.createElement("div"),close=document.createElement("button");
    article.className="netlab-toast";article.dataset.kind=event.kind==="resolved"?"recovery":event.row.severity;
    message.setAttribute("role",event.row.severity==="critical"&&event.kind!=="resolved"?"alert":"status");message.setAttribute("aria-atomic","true");
    title.textContent=event.kind==="resolved"?"Resolución recibida":event.row.severity==="critical"?"Alerta crítica":"Aviso importante";
    detail.textContent=event.row.title+" · "+event.row.resource+(event.kind==="resolved"?" · Sin alerta vigente en el corte; retorno funcional no confirmado.":event.kind==="firing"?" · Activación observada.":" · Evento de seguridad.");
    message.append(title,detail);actions.className="notification-actions";
    const allowedRoutes=new Set((document.documentElement.dataset.allowedPages||"").split(" "));
    if(routes.has(event.row.route)&&allowedRoutes.has(event.row.route)){const link=document.createElement("a");link.href=event.row.route;link.textContent="Ver recurso";actions.append(link);}
    const bell=document.createElement("button");bell.type="button";bell.className="secondary";bell.textContent="Ver campana";
    bell.addEventListener("click",()=>{if(allowed()){menu.open=true;menu.querySelector("summary")?.focus();}});actions.append(bell);
    close.type="button";close.className="secondary";close.textContent="Cerrar aviso";
    let timer;const dismiss=()=>{if(timer){clearTimeout(timer);timers.delete(timer);}article.remove();};
    close.addEventListener("click",dismiss);actions.append(close);article.append(message,actions);region.append(article);
    while(region.children.length>3)region.firstElementChild.remove();
    // El cierre solo afecta la presentación; la campana y el historial siguen siendo las fuentes persistentes.
    timer=setTimeout(()=>{timers.delete(timer);if(!article.matches(":focus-within")&&!article.matches(":hover"))article.remove();},15000);timers.add(timer);
    if(audioAllowed&&loadPref()){
      if(audio?.state==="running"){try{tone(audio,patternFor(event));}catch{status("Audio no disponible; aviso visual conservado.");}}
      else status("Audio bloqueado o no activado en esta página; utilice Probar sonido.");
    }
  }
  async function ingest(data,token,now,menu,allowed){
    if(!allowed()||typeof token!=="string"||!token||!Number.isFinite(now))return;
    const g=generation,still=()=>g===generation&&allowed();setup(menu,()=>g===generation&&allowed());
    const result=select(data,now,previous);previous=result.observed;
    if(document.hidden)return;
    for(const event of result.events){
      if(!still()||document.hidden)return;
      // Las huellas solo viven en memoria y en nombres de locks efímeros; localStorage conserva exclusivamente preferencias enumeradas.
      try{
        if(!navigator.locks||!crypto.subtle)throw Error("LOCAL_ONLY");
        const scope=await hash("NETLAB360-TOAST-SCOPE|"+token),key=await hash(scope+"|"+event.key);
        const visible=()=>still()&&!document.hidden;
        if(!visible())return;
        const claim=ledgerClaim(memoryLedger,scope,key,Date.now());memoryLedger=claim.entries;
        if(!claim.show)continue;
        if(!await holdLock("netlab360-toast-event-v2-"+key,300000,visible))continue;
        // Tres plazas compartidas por sesión durante treinta segundos; el lock de evento evita duplicados aunque no haya plaza.
        let slot=false;
        for(let i=0;i<3&&visible()&&!slot;i++)slot=await holdLock("netlab360-toast-rate-v2-"+scope+"-"+i,30000,visible);
        if(slot&&visible())display(event,menu,still,true);
      }catch{
        if(!still()||document.hidden||localSeen.has(event.key))continue;
        localSeen.add(event.key);if(localSeen.size>512)localSeen.delete(localSeen.values().next().value);
        const stamp=Date.now();localTimes=localTimes.filter(t=>stamp-t<30000);
        if(localTimes.length<3){localTimes.push(stamp);display(event,menu,still,document.hasFocus());}
        status("Coordinación entre pestañas no disponible; audio limitado a la pestaña enfocada y activada.");
      }
    }
  }
  globalThis.NetlabToast=Object.freeze({select,ledgerClaim,holdLock,ingest,reset,patternFor,tone,armAudio});
})();

/* Alerta visual de inactividad compartida por consola y administración. */
globalThis.NetlabIdleWarning=Object.freeze({paint(dialog,remaining,warning){
  const urgent=warning===true&&Number.isFinite(remaining)&&remaining>=0&&remaining<=10;
  const next=urgent?"urgent":"normal";
  if(dialog.dataset.countdown!==next)dialog.dataset.countdown=next;
  return urgent;
}});

const themeKey = "netlab360.theme.v1";
const themes = ["auto", "light", "dark"];
const systemTheme = matchMedia("(prefers-color-scheme: dark)");

function validTheme(value) {
  return themes.includes(value) ? value : "auto";
}

let explicitThemePreference = false;
// Validamos la preferencia persistente de apariencia antes de aplicarla.
function readTheme() {
  try {
    const stored = localStorage.getItem(themeKey);
    explicitThemePreference = themes.includes(stored);
    return validTheme(stored);
  } catch {
    explicitThemePreference = false;
    return "auto";
  }
}

let themePreference = readTheme();

// Aplicamos la preferencia visual al documento y sincronizamos los controles del tema.
function applyTheme() {
  const effective = themePreference === "auto"
    ? (systemTheme.matches ? "dark" : "light")
    : themePreference;
  document.documentElement.dataset.theme = effective;
  const frame = document.getElementById("swagger-frame");
  if (frame?.contentDocument?.documentElement) {
    frame.contentDocument.documentElement.dataset.theme = effective;
  }
  const selector = document.getElementById("theme-select");
  if (selector) selector.value = themePreference;
  const menu = document.getElementById("appearance-menu");
  if (menu) {
    menu.dataset.preference = themePreference;
    const label = {auto:"Automático",light:"Claro",dark:"Oscuro"}[themePreference];
    menu.querySelector("summary").setAttribute("aria-label", "Apariencia: " + label);
    menu.querySelector("summary").title = "Apariencia: " + label;
  }
}

// Conservamos únicamente una preferencia visual válida; no guardamos datos de sesión.
function setTheme(value) {
  themePreference = validTheme(value);
  explicitThemePreference = true;
  try {
    localStorage.setItem(themeKey, themePreference);
  } catch {
    // La selección sigue funcionando durante la página actual.
  }
  applyTheme();
}

// Compartimos la apariencia de acceso, verificación, perfil y consola.
function useProfileTheme(value, saved = false) {
  if (!["system", "light", "dark"].includes(value)) return;
  if (saved || !explicitThemePreference) setTheme(value === "system" ? "auto" : value);
}
globalThis.NetlabAppearance = Object.freeze({useProfileTheme});

// Aplicamos antes de construir el contenido y sincronizamos las pestañas.
applyTheme();
systemTheme.addEventListener("change", () => {
  if (themePreference === "auto") applyTheme();
});
window.addEventListener("storage", event => {
  if (event.key === themeKey || event.key === null) {
    themePreference = readTheme();
    applyTheme();
  }
});

/* Presentación compartida de salud: ninguna consulta concede permisos ni prolonga sesiones. */
const NetlabHealthUI = (() => {
  const schema = "NETLAB360_OPERATIONAL_HEALTH_V1";
  const states = Object.freeze({NORMAL:["En línea","normal"],DEGRADED:["Degradada","degraded"],FAULT:["En fallo","fault"],OFFLINE:["Fuera de línea","fault"],RECOVERY:["En recuperación","recovery"],MAINTENANCE:["En mantenimiento","maintenance"],UNKNOWN:["Sin información","unknown"]});
  const processes = Object.freeze({ACTIVE:["Activo","normal"],COMPLETED:["Completado","normal"],WAITING:["En espera","unknown"],TRANSITION:["En transición","recovery"],FAILED:["En fallo","fault"],STOPPED:["Detenido","fault"],UNKNOWN:["Sin información","unknown"]});
  const sites=["HQ","S1","S2"], links=["HQ-S1-P","HQ-S1-B","HQ-S2-P","HQ-S2-B"], vlans=["110","120","130","210","220","230","310","320","330"];
  const probes=["hq-s1-icmp","hq-s2-icmp","s2-hq-icmp","s2-hq-tcp","s2-hq-http"];
  const units=Object.freeze({
    "docker.service":"Docker", "openvswitch-switch.service":"Open vSwitch", "netlab360-recovery-autonomous.service":"Recuperación autónoma",
    "netlab360-s04-exporter.service":"Exportador de red", "netlab360-s04-prometheus.service":"Prometheus", "netlab360-s05-noc.service":"NOC",
    "netlab360-s05-ha-backend-hq.service":"HTTP principal HQ", "netlab360-s05-ha-backend-s1.service":"HTTP respaldo S1", "netlab360-s05-ha-frontal-hq.service":"Frontal HTTP", "netlab360-s05-ha-monitor-s2.service":"Supervisor HA",
    "netlab360-s08-alert-am.service":"Alertmanager", "netlab360-s08-alert-read.socket":"Consulta de alertas", "netlab360-s08-alert-receiver.service":"Receptor de alertas", "netlab360-s08-console.service":"FastAPI", "netlab360-s08-grafana.service":"Grafana", "netlab360-s08-inference.service":"Inferencia ML", "netlab360-s08-inference.timer":"Temporizador ML", "netlab360-s08-observe-bb-hq.service":"Blackbox HQ", "netlab360-s08-observe-bb-s2.service":"Blackbox S2", "netlab360-s08-observe-relay-hq.service":"Relé HQ", "netlab360-s08-observe-relay-s2.service":"Relé S2", "netlab360-s08-observe-gateway.service":"Gateway de sondas", "netlab360-s08-probe.socket":"Broker de pruebas", "netlab360-s08-rag.service":"Proveedor RAG", "netlab360-s08-rag.socket":"Acceso RAG", "netlab360-s08-rca.service":"RCA e Intent", "netlab360-s08-rca.timer":"Temporizador RCA", "netlab360-s08-rfc-verify.socket":"Verificador RFC", "netlab360-s08-rfc.service":"Broker RFC"
  });
  // Normalizamos estados fuera del catálogo sin asumir normalidad.
  function state(value){return Object.hasOwn(states,value)?value:"UNKNOWN";}
  // Usamos una única etiqueta y clase semántica por estado.
  function status(value){return states[state(value)];}
  // La vigencia se calcula en servidor y se consume con reloj monotónico del navegador.
  function remaining(value){
    if(value?.schema!==schema || !Object.hasOwn(states,value.state) || !Number.isFinite(Date.parse(value.observed_at_utc)) || !Number.isInteger(value.valid_for_ms) || value.valid_for_ms<1 || value.valid_for_ms>25000) return 0;
    return value.valid_for_ms;
  }
  function accept(data,started,now){
    const value=data?.status, snapshot=data?.snapshot;
    if(data?.network_mutations_authorized!==false || snapshot?.network_mutations_authorized!==false || snapshot?.schema!==schema || snapshot?.state!==value?.state || snapshot?.observed_at_utc!==value?.observed_at_utc || !snapshot?.checks || !snapshot?.network || !snapshot?.services || !Array.isArray(snapshot?.probes)) return null;
    const until=started+remaining(value);
    return now<until?{snapshot,until}:null;
  }
  // Contrastamos la vigencia del inventario con el reloj del servidor en segundos.
  function acceptTechnology(data,status,serverSeconds,started,now){
    const cut=data?.snapshot,age=serverSeconds*1000-Date.parse(cut?.observed_at_utc);
    if(status!==200||data?.schema!=="NETLAB360_TECHNOLOGY_V1"||data.network_mutations_authorized!==false||cut?.network_mutations_authorized!==false||!Array.isArray(cut.records)||!Number.isFinite(age)||age< -5000||age>=180000)return null;
    const until=started+Math.min(60000,180000-Math.max(0,age));
    return now<until?{snapshot:cut,until}:null;
  }

  const productComponents = Object.freeze([
    ["python3.14","Python"], ["python3","Python"],
    ["fastapi","FastAPI"], ["uvicorn","Uvicorn"], ["starlette","Starlette"],
    ["pydantic","Pydantic"], ["pydantic-core","Pydantic Core"], ["plotly","Plotly"],
    ["httpx","HTTPX"], ["sqlite3","SQLite"], ["cryptography","cryptography"],
    ["pillow","Pillow"], ["qrcode","qrcode"],
    ["docker-ce","Docker"], ["docker.io","Docker"], ["containerd.io","containerd"],
    ["docker-compose-plugin","Docker Compose"], ["frr","FRRouting"],
    ["openvswitch-switch","Open vSwitch"], ["faucet","Faucet"],
    ["opentofu","OpenTofu"], ["ansible-core","Ansible Core"], ["ansible","Ansible"],
    ["iperf3","iPerf3"], ["prometheus","Prometheus"], ["blackbox_exporter","Blackbox Exporter"],
    ["alertmanager","Alertmanager"], ["grafana","Grafana"], ["ollama","Ollama"],
    ["model:qwen3","Qwen3 4B Instruct Q4_K_M"], ["science:scikit-learn","scikit-learn"],
    ["science:numpy","NumPy"], ["science:pandas","Pandas"], ["science:scipy","SciPy"],
    ["science:joblib","joblib"]
  ]);
  // Proyectamos solo tecnologías propias del proyecto; no modificamos el inventario original.
  function technologyRows(cut){
    if(!Array.isArray(cut?.records))return [];
    const records=new Map(cut.records.map(r=>[r.id,r])), seen=new Set(), rows=[];
    for(const [id,label] of productComponents){
      const r=records.get(id);if(!r||seen.has(label))continue;
      seen.add(label);
      rows.push({id,label,version:r.version||"—",installed_at_utc:r.installed_at_utc||null});
    }
    return rows;
  }


  // Distinguimos vigencia, candidatos, abstención y ausencia de transporte.
  function acceptAdvisory(data,httpStatus,started){
    if(httpStatus!==200||data?.schema!=="NETLAB360_S08_AIOPS_RESPONSE_V1"||
       data.network_mutations_authorized!==false||
       data.authorization_evidence!==false||data.approval_granted!==false||
       data.confirmed_incidents!==0)return null;
    const ttl=(v,max)=>Number.isInteger(v)&&v>0&&v<=max?v:0;
    const cut=data.cut;
    const validCut=cut?.network_mutations_authorized===false&&
      Array.isArray(cut.candidates)&&Array.isArray(cut.coverage_gaps);
    const rcaTTL=data.transport==="OK"&&data.status==="RECENT_WINDOW"&&validCut?
      ttl(data.valid_for_ms,60000):0;
    const intentTTL=data.intent_transport==="OK"&&data.intent_status==="RECENT_WINDOW"&&
      data.intent?.network_mutations_authorized===false&&rcaTTL?
      Math.min(rcaTTL,ttl(data.intent_valid_for_ms,30000)):0;
    return {
      until:started+rcaTTL,intentUntil:started+intentTTL,
      status:data.status,intentStatus:data.intent_status,
      candidates:validCut?cut.candidates.length:null,
      gaps:validCut?cut.coverage_gaps.length:null
    };
  }

  // El resultado asesor describe la evidencia, nunca confirma salud global.
  function advisoryView(cut,now){
    if(!cut)return {state:"UNKNOWN",text:"Sin información asesora"};
    const rca=now<cut.until,intent=now<cut.intentUntil;
    if(!rca){
      const labels={ABSTAIN_WINDOW:"Abstención en último corte",
        HISTORICAL:"RCA histórico",FUTURE:"Fecha inválida",
        NOT_STARTED:"Sin publicación",INVALID:"Fuente inválida",
        UNAVAILABLE:"Fuente no disponible"};
      return {state:"UNKNOWN",text:labels[cut.status]||"RCA sin vigencia"};
    }
    const text=`RCA vigente · ${cut.candidates} candidatos · ${cut.gaps} brechas · Intent ${intent?"vigente":"sin vigencia"}`;
    return {state:intent&&cut.candidates===0&&cut.gaps===0?
      "NORMAL":"DEGRADED",text};
  }

  // Priorizamos fallas observadas y conservamos estados desconocidos sin inferir normalidad.
  function aggregate(values){
    if(!values.length)return "UNKNOWN";
    const normalized=values.map(state);
    return ["FAULT","OFFLINE","DEGRADED","RECOVERY","MAINTENANCE","UNKNOWN"].find(s=>normalized.includes(s))||"NORMAL";
  }
  // Contamos resultados normales únicamente entre observaciones reconocidas.
  function count(values){
    values=values.map(state);
    const known=values.filter(v=>v!=="UNKNOWN").length;
    return {text:known?`${values.filter(v=>v==="NORMAL").length} / ${values.length}`:"— / "+values.length,state:aggregate(values)};
  }
  // Proyectamos el corte autenticado sobre un inventario de alcance fijo.
  function model(snapshot){
    const candidate=snapshot?.network, age=Date.parse(snapshot?.observed_at_utc)-Date.parse(candidate?.started_at_utc);
    const network=Number.isFinite(age)&&age>=0&&age<=60000?candidate:null, checks=snapshot?.checks;
    const observed=key=>state(checks?.[key]);
    // Los recuentos WAN y OSPF usan los extremos del catálogo, no el número de filas recibido.
    const wan=links.map(key=>state(network?.wan?.[key]?.state));
    const ospf=links.flatMap(key=>[network?.wan?.[key]?.hq_full,network?.wan?.[key]?.branch_full]).map(v=>v===true?"NORMAL":v===false?"FAULT":"UNKNOWN");
    const coverage=[...sites.map(s=>"router:"+s),"wan:S1","wan:S2",...vlans.map(v=>"vlan:"+v),"sdn",...sites.map(s=>"noc:LACP-"+s),"noc:FRONTAL_HQ",...probes.map(p=>"probe:"+p)].map(observed);
    const rows=coverage.filter(v=>v!=="UNKNOWN").length;
    return {global:state(snapshot?.state),coverage:{text:`${rows} / ${coverage.length}`,state:rows===coverage.length?"NORMAL":rows?"DEGRADED":"UNKNOWN"},routers:count(sites.map(s=>observed("router:"+s))),wan:count(wan),ospf:count(ospf),vlan:count(vlans.map(v=>observed("vlan:"+v))),lacp:count(sites.map(s=>observed("noc:LACP-"+s))),probe:count(probes.map(p=>observed("probe:"+p))),ha:observed("noc:FRONTAL_HQ"),sdn:observed("sdn"),observed,network};
  }
  function apply(node, value, label){
    const [text,css]=status(value);
    const shown=label??text;if(node.textContent!==shown)node.textContent=shown;if(node.dataset.state!==css)node.dataset.state=css;
  }
  // El indicador de acceso recibe únicamente la proyección pública; no usa cookie ni datos privados.
  function setupHelp(){
    document.addEventListener("pointerdown",event=>{for(const help of document.querySelectorAll(".nl-context-help[open]"))if(!help.contains(event.target))help.open=false;});
    document.addEventListener("keydown",event=>{if(event.key!=="Escape")return;const help=document.activeElement?.closest(".nl-context-help[open]");if(help){help.open=false;help.querySelector("summary")?.focus();}});
  }
  function login(){
    const box=document.getElementById("public-network-health");
    if(!box||location.pathname!=="/login")return;
    box.hidden=false;
    const target=box.querySelector("[data-health-value]");
    let busy=false,until=0;
    async function refresh(){
      if(busy||document.hidden)return;
      busy=true;const started=performance.now();
      try{
        const response=await fetch("/api/v1/network-status",{credentials:"omit",cache:"no-store",redirect:"error",signal:AbortSignal.timeout(5000)});
        if(!response.ok)throw new Error("STATUS");
        const data=await response.json();until=started+remaining(data);
        apply(target,performance.now()<until?data.state:"UNKNOWN");
      }catch{until=0;apply(target,"UNKNOWN");}finally{busy=false;}
    }
    document.addEventListener("visibilitychange",()=>{until=0;apply(target,"UNKNOWN");if(!document.hidden)void refresh();});
    setInterval(()=>{if(performance.now()>=until)apply(target,"UNKNOWN");},500);
    setInterval(refresh,5000);void refresh();
  }
  return Object.freeze({states,processes,sites,links,vlans,probes,units,status,remaining,accept,acceptTechnology,technologyRows,acceptAdvisory,advisoryView,aggregate,count,model,apply,login,setupHelp});
})();

document.addEventListener("DOMContentLoaded", () => {
  NetlabHealthUI.setupHelp();
  NetlabHealthUI.login();
  const selector = document.getElementById("theme-select");
  if (selector) {
    applyTheme();
    selector.addEventListener("change", () => setTheme(selector.value));
  }
  // Cerramos los desplegables al abandonar el control o pulsar Escape.
  const menus = [...document.querySelectorAll(".header-popover")];
  for (const menu of menus) {
    menu.addEventListener("toggle", () => {
      if (menu.open) for (const other of menus) if (other !== menu) other.open = false;
    });
    menu.addEventListener("keydown", event => {
      if (event.key === "Escape" && menu.open) {
        event.preventDefault(); menu.open = false; menu.querySelector("summary").focus();
      }
    });
  }
  document.addEventListener("pointerdown", event => {
    for (const menu of menus) if (menu.open && !menu.contains(event.target)) menu.open = false;
  });
  document.addEventListener("focusin", event => {
    for (const menu of menus) if (menu.open && !menu.contains(event.target)) menu.open = false;
  });
  if (document.getElementById("console-shell")) initializeConsole();
});

/* Proyección del dashboard: inventario explícito y vigencia conservadora. */
/* Formato de presentación común: las fuentes y exportaciones mantienen sus valores. */
const NetlabNumbers = (() => {
  const digits = Object.freeze({count:0,bytes:0,volume:2,rate:3,latency:3,
    jitter:4,seconds:3,percentage:2,loss:3,burn:3,probability:4,temperature:1});
  const formats = Array.from({length:5},(_,n)=>new Intl.NumberFormat("en-US",{
    useGrouping:true,minimumFractionDigits:n,maximumFractionDigits:n
  }));
  function format(value, kind) {
    if(!Object.hasOwn(digits,kind)) throw new RangeError("UNKNOWN_NUMBER_KIND");
    if(!Number.isFinite(value)) return "—";
    const n=digits[kind];
    if((kind==="count"||kind==="bytes")&&!Number.isSafeInteger(value))return "—";
    if(n>0&&value!==0&&Math.abs(value)<0.5*10**(-n))
      return (value>0?"<":">")+formats[n].format(Math.sign(value)*10**(-n));
    return formats[n].format(value===0?0:value);
  }
  // Definimos la escala y las etiquetas según la magnitud representada, sin mezclar unidades.
  function axis(kind) {
    if(!Object.hasOwn(digits,kind))throw new RangeError("UNKNOWN_NUMBER_KIND");
    return ",."+digits[kind]+"f";
  }
  return Object.freeze({format,axis,separators:".,"});
})();

const dashboardInventory = {
  sources: [
    ["EXPORTER_S04","MULTISEDE","Exportador","Inventario de routers",60],
    ["NOC_S05","MULTISEDE","Supervisión","Topología observada",60],
    ...["HQ","S1","S2"].map(s => ["NOC_S05","LACP-"+s,"Supervisión","LACP "+s,60]),
    ["NOC_S05","FAUCET","Supervisión","Faucet",60],
    ["NOC_S05","FRONTAL_HQ","Supervisión","Frontal HTTP HQ",60]
  ],
  metrics: [
    ["PROMETHEUS_S04","S04-EXPORTER","Prometheus","Exportador",60],
    ["PROMETHEUS_S04","S04-COLLECTOR","Prometheus","Colector",60],
    ["PROMETHEUS_S04","MULTISEDE","Prometheus","Inventario multisede",60],
    ...["HQ","S1","S2"].flatMap((s,i) => [
      ["PROMETHEUS_S04","R-"+s,"Prometheus","Router "+s,60],
      ...(i===0?["s1p","s1b","s2p","s2b"]:i===1?["s1p","s1b"]:["s2p","s2b"])
        .map(n => ["PROMETHEUS_S04","WAN-END-"+s+"-"+n,"Prometheus","WAN "+s+" / "+n,60]),
      ...[110,120,130].map(n => ["PROMETHEUS_S04","VLAN-"+(n+i*100),"Prometheus","VLAN "+(n+i*100),60])
    ])
  ],
  diagnostics: ["S1","S2"].map(s => ["IA_S06","HQ_A_"+s,"Inferencia","HQ → "+s,30]),
  advisory: ["INCIDENTS","HYPOTHESES","RUNBOOKS"].map((r,i) =>
    ["ADVISORY_S07",r,"Asesor",["Incidentes candidatos","Hipótesis","Guías de actuación"][i],60])
};

// Proyectamos una respuesta de adquisición con su procedencia y momento de recepción.
function dashboardBatch(key, payload, started) {
  const inventory = dashboardInventory[key];
  if (!inventory || payload?.project !== "NETLAB360" || payload.schema_version !== 1 ||
      payload.network_mutations_authorized !== false || payload.infrastructure_state !== "UNKNOWN" ||
      !Array.isArray(payload.observations) || payload.observations.length !== inventory.length) {
    throw new Error("INVALID_BATCH");
  }
  const map = new Map();
  for (const row of payload.observations) {
    const id = row?.source + "/" + row?.resource;
    const expected = inventory.find(x => x[0]+"/"+x[1]===id);
    if (!expected || map.has(id) || row.schema !== "NETLAB360_S08_SOURCE_V1" ||
        row.network_mutations_authorized !== false || row.max_age_seconds !== expected[4] ||
        !["OK","UNAVAILABLE","NOT_STARTED","INVALID"].includes(row.transport) ||
        !["VALID","MISSING","INVALID","FUTURE","STALE"].includes(row.quality) ||
        !["NORMAL","DEGRADED","FAULT","RECOVERY","UNKNOWN"].includes(row.state)) {
      throw new Error("INVALID_OBSERVATION");
    }
    const expectedKind = key === "diagnostics" ? "INFERENCE" : key === "advisory" ? "ADVISORY_SNAPSHOT" : "OBSERVATION";
    const scope = row.resource === "FRONTAL_HQ" ? "HTTP_FROM_S2" :
      row.resource === "FAUCET" ? "CONTROLLER_ONLY" :
      row.resource.startsWith("LACP-") ? "BOND_MEMBER_STATE" :
      row.resource.startsWith("WAN-END-") || row.resource.startsWith("VLAN-") ? "ADMIN_STATE_ONLY" :
      row.source === "EXPORTER_S04" ? "ROUTER_EXISTENCE_ONLY" :
      row.source === "NOC_S05" ? "TOPOLOGY_OBSERVATION" :
      row.resource === "S04-EXPORTER" ? "SCRAPE_AVAILABILITY" :
      row.resource === "S04-COLLECTOR" ? "COLLECTOR_READ" :
      row.source === "PROMETHEUS_S04" ? (row.resource === "MULTISEDE" ?
        "ROUTER_EXISTENCE_ONLY" : "CONTAINER_RUNNING_ONLY") :
      key === "diagnostics" ? "HQ_CLIENT_EGRESS_NETWORK_STATE" : null;
    if (row.kind !== expectedKind || (scope && row.scope !== scope)) throw new Error("INVALID_SCOPE");
    const valid = row.quality === "VALID";
    if (valid && (row.transport !== "OK" || typeof row.age_seconds !== "number" ||
        !Number.isFinite(row.age_seconds) || row.age_seconds < 0 || row.age_seconds > expected[4] ||
        typeof row.observed_at_utc !== "string" ||
        !Number.isFinite(Date.parse(row.observed_at_utc)) ||
        !row.details || typeof row.details !== "object" || Array.isArray(row.details))) {
      throw new Error("INVALID_FRESHNESS");
    }
    const state = valid && key !== "advisory" &&
      (key !== "diagnostics" || row.state === "NORMAL") &&
      !["ADMIN_STATE_ONLY","CONTAINER_RUNNING_ONLY","ROUTER_EXISTENCE_ONLY","TOPOLOGY_OBSERVATION"].includes(row.scope) ? row.state : "UNKNOWN";
    map.set(id, {source:expected[0],resource:expected[1],label:expected[2],
      name:expected[3],maxAge:expected[4],started,transport:row.transport,
      quality:row.quality,state,stamp:valid?row.observed_at_utc:null,
      age:valid?row.age_seconds:null,details:valid?row.details:{}});
  }
  return inventory.map(x => map.get(x[0]+"/"+x[1]));
}

// Combinamos los cortes disponibles y evaluamos su vigencia antes de presentarlos.
function dashboardRows(batches, now) {
  return Object.entries(dashboardInventory).flatMap(([key, inventory]) => {
    const batch = batches[key];
    if (!batch || !Array.isArray(batch.rows)) {
      return inventory.map(x => ({source:x[0],resource:x[1],label:x[2],name:x[3],
        quality:batch?.error || "PENDING",state:"UNKNOWN",stamp:null,details:{}}));
    }
    return batch.rows.map(row => {
      // Sumamos el tiempo de ida y vuelta completo para no ampliar la vigencia.
      if (row.quality === "VALID" && row.age + Math.max(0,now-row.started)/1000 > row.maxAge) {
        return {...row, quality:"STALE",state:"UNKNOWN",details:{},stamp:row.stamp};
      }
      return row;
    });
  });
}

function dashboardSummary(rows) {
  const get = (source, resource) => rows.find(r => r.source===source && r.resource===resource);
  const valid = r => r?.quality==="VALID";
  const items = (source,prefix) => rows.filter(r => r.source===source && r.resource.startsWith(prefix));
  const count = (subset,predicate) => subset.filter(r => valid(r)&&predicate(r)).length;
  const result = {};
  const item = (id,text,state,detail) => {result[id]={text,state,detail};};
  const operational = rows.filter(r => !["IA_S06","ADVISORY_S07"].includes(r.source));
  const live = operational.filter(valid).length;
  item("coverage",NetlabNumbers.format(live,"count")+" / "+NetlabNumbers.format(operational.length,"count"),live===operational.length?"ok":live?"warn":"unknown",
    "Cobertura de observaciones; no equivale a disponibilidad de red.");
  const routers = get("EXPORTER_S04","MULTISEDE");
  const sites = ["R-HQ","R-S1","R-S2"];
  const values = sites.map(k=>routers?.details[k]);
  const present = valid(routers) && values.every(v=>v===0||v===1);
  const running = present ? values.reduce((a,b)=>a+b,0):null;
  item("routers",present?NetlabNumbers.format(running,"count")+" / 3":"Sin datos","unknown","Contenedores detectados; no acredita OSPF ni reenvío de tráfico.");
  for (const [id,prefix,total] of [["wan","WAN-END-",8],["vlan","VLAN-",9]]) {
    const subset = items("PROMETHEUS_S04",prefix);
    const known = count(subset,r=>[0,1].includes(r.details.admin_up));
    const up = count(subset,r=>r.details.admin_up===1);
    item(id,known?NetlabNumbers.format(up,"count")+" / "+NetlabNumbers.format(known,"count")+" activas":"Sin datos","unknown",
      NetlabNumbers.format(known,"count")+" de "+NetlabNumbers.format(total,"count")+" interfaces con muestra administrativa vigente; no acredita conectividad.");
  }
  const ha = get("NOC_S05","FRONTAL_HQ");
  const backend = {BACKEND_HQ:"HQ · principal",BACKEND_S1:"S1 · respaldo"};
  item("ha",valid(ha)?({NORMAL:"Normal",DEGRADED:"Degradado",FAULT:"Falla",UNKNOWN:"Desconocido",RECOVERY:"Recuperación"}[ha.state]):"Sin datos",
    valid(ha)?ha.state.toLowerCase():"unknown",
    valid(ha)&&backend[ha.details.active_backend]?backend[ha.details.active_backend]+" · desde S2":"Observación del frontal desde S2.");
  const lacp = items("NOC_S05","LACP-");
  const n = count(lacp,r=>r.state==="NORMAL"), k=lacp.filter(valid).length;
  const bondState = lacp.some(r=>valid(r)&&r.state==="FAULT")?"fault":
    lacp.some(r=>valid(r)&&r.state==="DEGRADED")?"degraded":n===3?"normal":"unknown";
  item("lacp",k?NetlabNumbers.format(n,"count")+" / 3 normales":"Sin datos",bondState,NetlabNumbers.format(k,"count")+" de 3 sedes con observación vigente de miembros.");
  const sdn=get("NOC_S05","FAUCET");
  const connected=valid(sdn)&&typeof sdn.details.connected==="boolean";
  item("sdn",connected?(sdn.details.connected?"Conectado":"Desconectado"):"Sin datos",
    connected?sdn.state.toLowerCase():"unknown",
    connected&&Number.isSafeInteger(sdn.details.flow_count)?NetlabNumbers.format(sdn.details.flow_count,"count")+" flujos observados; no acredita reenvío de tráfico.":"Estado del controlador, no de la red completa.");
  for (const [id,source,detail] of [["inference","IA_S06","Inferencias exploratorias; no confirman incidentes."],["advisory","ADVISORY_S07","Resúmenes históricos; no acreditan salud actual."]]) {
    const subset=rows.filter(r=>r.source===source);
    const available=subset.filter(valid).length;
    item(id,available?NetlabNumbers.format(available,"count")+" / "+NetlabNumbers.format(subset.length,"count")+" vigentes":"Sin datos","unknown",detail);
  }
  return result;
}

// Nombres de presentación: conservamos las claves del contrato y sus predicciones.
const inferenceMethods=Object.freeze([["P95_RTT","Percentil 95 de latencia (P95)"],
  ["IsolationForest","Bosque de aislamiento"],["LogisticRegression","Regresión logística"]]);
function inferencePresentation(row){
  const d=row.details||{};
  const labels={NORMAL:"Normal",DEGRADED:"Indicio de degradación",UNKNOWN:"Sin consenso"};
  if(row.source!=="IA_S06"||row.quality!=="VALID"||
     !inferenceMethods.every(([key])=>["NORMAL","DEGRADED"].includes(d[key]))||
     !Number.isFinite(d.rtt_avg_ms)||!Number.isFinite(d.loss_pct)||
     !Object.hasOwn(labels,d.consensus))return null;
  return [["RTT",NetlabNumbers.format(d.rtt_avg_ms,"latency")+" ms"],
    ["Pérdida",NetlabNumbers.format(d.loss_pct,"loss")+" %"],
    ...inferenceMethods.map(([key,label])=>[label,labels[d[key]]]),
    ["Consenso",labels[d.consensus]]];
}
// Una tarjeta por ruta: las métricas y los estados no compiten por el ancho de una tabla.
function inferenceCardModel(row){
  const values=inferencePresentation(row);
  const details=values?Object.fromEntries(values):{};
  const state=values&&row.state==="NORMAL"&&row.details.consensus==="NORMAL"?"NORMAL":"UNKNOWN";
  return {
    route:row.name,quality:row.quality,state,stamp:row.stamp,
    metrics:[["Latencia (RTT)",details.RTT||"—"],["Pérdida de paquetes",details["Pérdida"]||"—"]],
    methods:inferenceMethods.map(([key,label])=>({
      label,value:details[label]||"—",
      state:values?(row.details[key]==="NORMAL"?"normal":"warn"):"unknown"
    })),
    consensus:details.Consenso||"—",
    consensusState:values&&row.details.consensus==="NORMAL"?"normal":values&&row.details.consensus==="DEGRADED"?"warn":"unknown"
  };
}
// Separamos las predicciones y sus condiciones de calidad de los estados observados de la red.
function renderInferenceCard(row,qualityLabels,formatStamp){
  const model=inferenceCardModel(row);
  function element(tag,cls,value){
    const node=document.createElement(tag);
    if(cls)node.className=cls;
    if(value!==undefined)node.textContent=value;
    return node;
  }
  function pill(text,state){
    const node=element("span","inference-pill",text);
    node.dataset.state=state;
    return node;
  }
  const card=element("article","panel inference-route");
  const header=element("header","inference-route-header");
  const title=element("h2",null,model.route);
  const status=element("div","inference-status");
  status.append(pill(qualityLabels[model.quality]||"Sin datos",model.quality==="VALID"?"ok":model.quality==="STALE"?"warn":"unknown"),
    pill(model.state==="NORMAL"?"Normal":"Desconocido",model.state.toLowerCase()));
  header.append(title,status);
  const metrics=element("div","inference-metrics");
  for(const [label,value] of model.metrics){
    const metric=element("div","inference-metric");
    metric.append(element("span","muted",label),element("strong",null,value));metrics.append(metric);
  }
  const methods=element("div","inference-methods");
  methods.append(element("h3",null,"Evaluación por método"));
  for(const method of model.methods){
    const item=element("div","inference-method");
    item.append(element("span",null,method.label),pill(method.value,method.state));methods.append(item);
  }
  const consensus=element("div","inference-consensus");
  consensus.append(element("span",null,"Consenso"),pill(model.consensus,model.consensusState));
  const footer=element("footer","inference-footer muted");
  footer.textContent="Corte de inferencia: "+(model.stamp?formatStamp(model.stamp):"—");
  card.append(header,metrics,methods,consensus,footer);
  return card;
}

// Presentamos los detalles asociados a la fila sin sustituir la observación original.
function dashboardDetail(row) {
  if(row.quality!=="VALID") return "—";
  const d=row.details;
  if (row.resource.startsWith("LACP-") && Number.isInteger(d.switch_members) && Number.isInteger(d.client_members))
    return "Conmutador "+NetlabNumbers.format(d.switch_members,"count")+" / cliente "+NetlabNumbers.format(d.client_members,"count")+" miembros";
  if (row.resource==="FAUCET" && typeof d.connected==="boolean")
    return d.connected?"Conectado · "+(Number.isSafeInteger(d.flow_count)?NetlabNumbers.format(d.flow_count,"count")+" flujos":"flujos no disponibles"):"Desconectado";
  if (row.resource==="FRONTAL_HQ") return {BACKEND_HQ:"HQ · principal",BACKEND_S1:"S1 · respaldo"}[d.active_backend] || "Sin servidor activo confirmado";
  if ([0,1].includes(d.admin_up)) return d.admin_up===1?"Admin. activa":"Admin. inactiva";
  if ([0,1].includes(d.running)) return d.running===1?"Contenedor activo":"Contenedor inactivo";
  if ([0,1].includes(d.up)) return d.up===1?"Adquisición disponible":"Adquisición fallida";
  if ([0,1].includes(d.source_up)) return d.source_up===1?"Lectura disponible":"Lectura fallida";
  if (["active","partial","offline"].includes(d.reported_topology))
    return {active:"Inventario activo",partial:"Inventario parcial",offline:"Inventario inactivo"}[d.reported_topology];
  if(row.source==="IA_S06"){
    const values=inferencePresentation(row);
    return values?values.map(([label,value])=>label+": "+value).join(" · ")+" · Verdad de terreno desconocida":"Inferencia sin detalle confirmado";
  }
  return row.source==="ADVISORY_S07"?"Resumen histórico":"Observación delimitada";
}

/* Fin de la proyección pura del dashboard. */

// Los recursos compartidos no se atribuyen a una sede sin evidencia.
function observationSite(row){
  const id=row.resource;
  const direct=/^(?:R-|WAN-END-|LACP-)(HQ|S1|S2)(?:-|$)/.exec(id);
  if(direct)return direct[1];
  const vlan=/^VLAN-([123])[123]0$/.exec(id);
  if(vlan)return ["HQ","S1","S2"][Number(vlan[1])-1];
  if(id==="FRONTAL_HQ"||/^HQ_A_S[12]$/.test(id))return "HQ";
  return null;
}
function siteInventory(rows,site){
  const filtered=rows.filter(row=>observationSite(row)===site);
  const router=filtered.find(row=>row.resource==="R-"+site);
  const counts=prefix=>{
    const items=filtered.filter(row=>row.resource.startsWith(prefix));
    const known=items.filter(row=>row.quality==="VALID"&&[0,1].includes(row.details.admin_up));
    return {up:known.filter(row=>row.details.admin_up===1).length,known:known.length,total:items.length};
  };
  const running=router?.quality==="VALID"&&[0,1].includes(router.details.running)?router.details.running:null;
  return {running,wan:counts("WAN-END-"),vlan:counts("VLAN-")};
}
// Limitamos la actualización periódica a las vistas que consumen observaciones.
function automaticPage(path){
  return ["/home","/topology","/wan","/lan","/services","/lacp","/sdn","/intelligence","/observability","/incidents"].includes(path);
}

/* Preferencias de actualización global: únicamente valores de presentación. */
const refreshIntervals=Object.freeze([5,10,15,30,60,300]);
const refreshKey="netlab360.refresh.v1";
function parseRefresh(value){
  const match=/^(on|off):(5|10|15|30|60|300)$/.exec(typeof value==="string"?value:"");
  return match?{auto:match[1]==="on",seconds:Number(match[2])}:{auto:true,seconds:5};
}
function refreshValue(auto,seconds){
  return (auto===true?"on":"off")+":"+(refreshIntervals.includes(seconds)?seconds:5);
}
// Una adquisición periódica excluye el refresco manual.
function manualRefreshBlocked(autoPage,preference){
  return autoPage && preference.auto === true;
}

function refreshScheduler(run,clock){
  let timer=null;
  return {
    configure(preference){
      if(timer!==null)clock.clearInterval(timer);
      timer=null;
      if(preference.auto)timer=clock.setInterval(()=>run("auto"),preference.seconds*1000);
    },
    stop(){if(timer!==null)clock.clearInterval(timer);timer=null;}
  };
}
/* Fin de preferencias de actualización. */

/* Inicio de conservación del desplazamiento operacional. */

// Capturamos la posición antes de modificar el DOM, nunca antes
// de esperar una respuesta HTTP. No guardamos información privada.
let preservingConsoleScroll = false;

function preserveConsoleScroll(operation, doc = document) {
  const main = doc.getElementById("main");
  const shell = doc.getElementById("console-shell");

  if (!main || !shell || shell.hidden || preservingConsoleScroll) {
    return operation();
  }

  const selector = [
    ".dashboard-table-wrap",
    ".topology-inspector",
    "#debug-output",
    "#jobs-output",
    ".jobs-history-detail pre"
  ].join(",");

  const offsets = element => ({
    left: element.scrollLeft,
    top: element.scrollTop
  });

  // Los contextos RCA se reconstruyen en cada corte.
  // Usamos una clave estable, no el índice de su tabla.
  function keyOf(element) {
    const detail = element.closest("details[data-rca-key]");

    if (detail) return "rca:" + detail.dataset.rcaKey;

    if (element.id) return "id:" + element.id;

    const body = element.querySelector("tbody[id]");

    return body ? "tbody:" + body.id : element;
  }

  const outer = Array.from(
    new Set([doc.scrollingElement, main].filter(Boolean))
  ).map(element => [element, offsets(element)]);

  const inner = new Map();

  const focused = doc.activeElement;
  let focusKey = null;

  for (const element of main.querySelectorAll(selector)) {
    if (!element.clientWidth || !element.clientHeight) continue;

    const key = keyOf(element);

    inner.set(key, offsets(element));

    if (element === focused) focusKey = key;
  }

  // Restituimos el desplazamiento dentro de los límites actuales del contenedor.
  function restore(element, saved) {
    // El navegador limita la posición si el contenido se ha reducido.
    if (element.scrollLeft !== saved.left)
      element.scrollLeft = saved.left;

    if (element.scrollTop !== saved.top)
      element.scrollTop = saved.top;
  }

  preservingConsoleScroll = true;

  try {
    return operation();
  } finally {
    try {
      // Primero se recuperan las tablas y luego el área principal.
      for (const element of main.querySelectorAll(selector)) {
        const key = keyOf(element);

        if (!inner.has(key)) continue;
        if (!element.clientWidth || !element.clientHeight) continue;

        if (focusKey === key && doc.activeElement !== element) {
          element.focus?.({preventScroll:true});
        }

        restore(element, inner.get(key));
      }

      for (const [element, saved] of outer) {
        restore(element, saved);
      }
    } finally {
      preservingConsoleScroll = false;
    }
  }
}

/* Fin de conservación del desplazamiento operacional. */

/* Inicio de reconciliación incremental operacional. */

/*
 * Actualizamos árboles de presentación sin desmontar sus nodos.
 * Los controles con manejadores de eventos propios no deben
 * reconciliarse mediante esta función de presentación pasiva.
 */

// Reutilizamos el marcador de estado sin alterar el atributo semántico de la celda.
function presentStateCell(td) {
  if (!td.dataset.state || td.childElementCount || !td.textContent.trim()) return;
  const marker=document.createElement("span");
  marker.className="nl-status-chip";
  marker.textContent=td.textContent;
  td.replaceChildren(marker);
}

// Conciliamos el DOM por identidad para conservar controles, foco y desplazamiento.
function reconcileConsole(parent, ...incoming) {
  const desired = incoming.flatMap(item =>
    item.nodeType === 11 ? Array.from(item.childNodes) : [item]
  );

  const existing = Array.from(parent.childNodes);
  const used = new Set();

  function key(node) {
    if (node.nodeType !== 1) return null;

    return node.getAttribute("id") ||
      node.getAttribute("data-refresh-key") ||
      node.getAttribute("data-rca-key") ||
      null;
  }

  // Comparamos nodos antes de reconciliar el contenido para conservar elementos reutilizables.
  function compatible(oldNode, newNode) {
    return oldNode.nodeType === newNode.nodeType &&
      oldNode.nodeName === newNode.nodeName &&
      oldNode.namespaceURI === newNode.namespaceURI &&
      key(oldNode) === key(newNode);
  }

  // Actualizamos el árbol de presentación conservando los nodos compatibles y sus controles.
  function synchronize(oldNode, newNode) {
    if (oldNode.isEqualNode(newNode)) return;

    if (oldNode.nodeType === 3 ||
        oldNode.nodeType === 8) {

      if (oldNode.nodeValue !== newNode.nodeValue)
        oldNode.nodeValue = newNode.nodeValue;

      return;
    }

    if (oldNode.nodeType !== 1) return;

    const preserveOpen = oldNode.localName === "details";

    for (const attr of Array.from(oldNode.attributes)) {

      if (preserveOpen && attr.name === "open") continue;

      if (!newNode.hasAttribute(attr.name))
        oldNode.removeAttribute(attr.name);
    }

    for (const attr of Array.from(newNode.attributes)) {

      if (preserveOpen && attr.name === "open") continue;

      if (oldNode.getAttribute(attr.name) !== attr.value)
        oldNode.setAttribute(attr.name, attr.value);
    }

    reconcileConsole(
      oldNode,
      ...Array.from(newNode.childNodes)
    );
  }

  let cursor = parent.firstChild;

  for (const fresh of desired) {
    let chosen = null;

    if (
      cursor &&
      !used.has(cursor) &&
      compatible(cursor,fresh)
    ) {

      chosen = cursor;

    } else {

      chosen = existing.find(item =>
        !used.has(item) && compatible(item,fresh)
      ) || null;
    }

    if (chosen === null) {

      chosen = fresh;
      parent.insertBefore(chosen,cursor);

    } else {

      used.add(chosen);

      if (chosen !== cursor)
        parent.insertBefore(chosen,cursor);

      synchronize(chosen,fresh);
    }

    cursor = chosen.nextSibling;
  }

  while (cursor) {

    const next = cursor.nextSibling;
    parent.removeChild(cursor);
    cursor = next;
  }
}

/* Fin de reconciliación incremental operacional. */

/* La consola solo se inicializa en su documento autenticado. */
function initializeConsole() {
  // El servidor marca exclusivamente las páginas v4 y enumera su navegación autorizada.
  const identityV4 = document.documentElement.getAttribute("data-identity-mode") === "v4";
  const allowedIdentityPages = new Set((document.documentElement.getAttribute("data-allowed-pages") || "").split(" "));
  const pageIdentityRole = document.documentElement.getAttribute("data-identity-role");
  const identityRoutes = Object.freeze({
    "/api/v1/auth/resume": "/api/v1/identity/resume",
    "/api/v1/auth/activity": "/api/v1/identity/activity",
    "/api/v1/auth/continue": "/api/v1/identity/continue",
    "/api/v1/auth/logout": "/api/v1/identity/logout"
  });
  const refresh = document.getElementById("refresh");
  const apiState = document.getElementById("api-state");
  const capabilities = document.getElementById("capabilities");
  const observed = document.getElementById("observed");
  const notice = document.getElementById("notice");

  // Una zona horaria y un formato comunes para toda la presentación.
  function formatPanama(date) {
    return globalThis.NetlabTime.format(date);
  }

  const fields = [
    ["authentication_enabled", "Autenticación HTTP"],
    ["persistence_enabled", "Persistencia privada"],
    ["source_readers_enabled", "Lectores operacionales"],
    ["diagnostics_enabled", "Diagnóstico exploratorio"],
    ["advisory_enabled", "Consulta asesora"],
    ["frontend_enabled", "Estructura visual"]
  ];

  // Consultamos metadatos públicos de la consola sin adjuntar credenciales.
  async function readPublic(path) {
    const response = await fetch(path, {
      method: "GET", credentials: "omit", cache: "no-store",
      redirect: "error", signal: AbortSignal.timeout(5000)
    });
    if (!response.ok) throw new Error("PUBLIC_METADATA_UNAVAILABLE");
    return response.json();
  }

  // Reconciliamos la presentación de capacidades con los valores recibidos.
  function showCapabilities(data) {
    return preserveConsoleScroll(()=>showCapabilitiesContent(data));
  }

  // Construimos la lista de capacidades sin confundir disponibilidad de API con salud de red.
  function showCapabilitiesContent(data) {
    const fragment=document.createDocumentFragment();
    for (const [key, label] of fields) {
      const title = document.createElement("dt");
      const value = document.createElement("dd");
      title.textContent = label;
      value.textContent = data[key] === true ? "Habilitada" :
        data[key] === false ? "No habilitada" : "Desconocido";
      fragment.append(title, value);
    }
    reconcileConsole(capabilities,fragment);
  }

  // Validamos conjuntamente salud y capacidades; ante errores no mostramos valores anteriores como actuales.
  async function update() {
    notice.textContent = "Consultando metadatos locales…";
    // Conservamos el último corte identificado hasta recibir
    // la siguiente respuesta o confirmar un error de adquisición.
    try {
      const [health, caps] = await Promise.all([
        readPublic("/healthz"), readPublic("/api/v1/capabilities")
      ]);
      if (health.project !== "NETLAB360" || caps.project !== "NETLAB360" ||
          health.service !== "netlab360-s08-console" ||
          !["AUTHENTICATED_READ_ONLY","AUTHENTICATED_JOBS"].includes(health.mode) ||
          caps.mode !== health.mode ||
          health.network_mutations_authorized !== false ||
          caps.network_mutations_authorized !== false) {
        throw new Error("INVALID_PUBLIC_METADATA");
      }
      const stamp = new Date(health.generated_at_utc);
      if (!Number.isFinite(stamp.getTime())) throw new Error("INVALID_TIMESTAMP");
      apiState.textContent = health.healthy === true ? "Disponible" : "Desconocido";
      apiState.dataset.state = health.healthy === true ? "ok" : "unknown";
      observed.textContent = "Respuesta del proceso (Panamá): " + formatPanama(stamp);
      showCapabilities(caps);
      document.getElementById("console-mode").textContent = identityV4 && pageIdentityRole === "SUPPORT" ? "Pruebas limitadas" : (identityV4 && ["VIEWER","AUDITOR"].includes(pageIdentityRole) ? "Solo lectura" : (health.mode === "AUTHENTICATED_JOBS" ? "Pruebas autorizadas" : "Solo lectura"));
      notice.textContent = "Metadatos del proceso actualizados.";
    } catch {
      apiState.textContent = "Desconocido";
      apiState.dataset.state = "unknown";
      showCapabilities({});
      document.getElementById("console-mode").textContent = "Modo no confirmado";
      notice.textContent = "No se pudieron validar los metadatos. No se conservan valores previos.";
    }
  }

  /* La sesión se recupera con cookie HttpOnly; la autoridad reside en el servidor. */
  const shell = document.getElementById("console-shell");
  const recoveryPanel = document.getElementById("session-recovery");
  const recoveryNotice = document.getElementById("recovery-notice");
  const logout = document.getElementById("logout");
  const consoleSwitch = document.getElementById("console-switch-user");
  const authNotice = document.getElementById("auth-notice");
  const accessState = document.getElementById("access-state");
  const identityLabel = document.getElementById("identity-label");
  const idleDialog = document.getElementById("idle-dialog");
  const idleContinue = document.getElementById("idle-continue");
  const idleLogout = document.getElementById("idle-logout");
  const idleNotice = document.getElementById("idle-notice");
  const idleCountdown = document.getElementById("idle-countdown");
  const idleDescription = document.getElementById("idle-description");

  let session = null;
  let profileEpoch = 0;
  let busy = false;
  let activityTimer = null;
  let lastActivitySent = -Infinity;
  // El proceso previo puede servir archivos nuevos sin tener registrada la ruta del módulo.
  const jobsView = typeof createJobsView === "function"
    ? createJobsView(() => session ? {...session, active: serverNow() < session.warningAt} : null, authRequest, formatPanama, preserveConsoleScroll)
    : {controls(){}, reset(){}, sync(){
      if (location.pathname === "/diagnostics") document.getElementById("jobs-notice").textContent = "Ejecución de pruebas no habilitada en esta instancia.";
    }};

  const rfcView = typeof createRfcView === "function"
    ? createRfcView(() => session ? {...session, active: serverNow() < session.warningAt} : null, authRequest, () => void queryNotifications())
    : {controls(){}, reset(){}, sync(){}};

  // Los plazos proceden del servidor. El reloj monotónico evita que un
  // cambio del reloj local prolongue la presentación de una sesión vencida.
  function serverNow() {
    return session.serverNow + (performance.now() - session.receivedAt) / 1000;
  }

  function controls() {
    if(!notificationAllowed()&&!notificationMenu.hidden)resetNotifications();
    syncRefreshControls();
    jobsView.controls();
    rfcView.controls();
    copilotControls();
    observationView.controls();
    logout.disabled = busy || session === null;
    consoleSwitch.hidden = !identityV4 || session === null;
    consoleSwitch.disabled = logout.disabled;
    idleLogout.disabled = busy || session === null;
    idleContinue.disabled = busy || session === null ||
      session.expiresAt >= session.absoluteExpiresAt;
  }

  // Invalidamos el estado local y limpiamos las vistas asociadas a la sesión antes de redirigir.
  function clearIdentity(message, redirect = true) {
    window.NETLAB360Forms.cancelLogout();
    clearTimeout(activityTimer);
    activityTimer = null;
    lastActivitySent = -Infinity;
    session = null;
    resetNotifications();
    rfcView.reset();
    clearCopilot();
    observationInitialized=false;
    jobsView.reset();
    observationView.clear();
    resetDebug();
    clearDashboard();
    clearHistory();
    clearTopology();
    clearNetwork();
    if (idleDialog.open) idleDialog.close();
    shell.hidden = true;
    recoveryPanel.hidden = false;
    recoveryNotice.textContent = message;
    for (const id of ["session-user","session-role","session-expiry"]) {
      document.getElementById(id).textContent = "";
    }
    clearOwnProfile();
    identityLabel.setAttribute("aria-label", "Sin sesión");
    identityLabel.title = "Sin sesión";
    accessState.textContent = "Sin sesión";
    accessState.dataset.state = "unknown";
    controls();
    if (redirect) location.replace("/login");
  }

  // Aceptamos únicamente identidades con los roles y límites declarados por el contrato.
  function validIdentity(data) {
    return data && typeof data.username === "string" &&
      /^[a-z][a-z0-9_-]{2,31}$/.test(data.username) &&
      (identityV4 ? data.scope === "FULL" && ["VIEWER", "OPERATOR", "SUPPORT", "AUDITOR", "ADMIN", "MASTER"].includes(data.role) &&
        (!["ADMIN", "MASTER"].includes(data.role) || data.mfa_verified === true) : ["VIEWER", "OPERATOR"].includes(data.role)) &&
      data.network_mutations_authorized === false;
  }

  // Restringimos las solicitudes autenticadas al mismo origen, sin caché ni redirecciones.
  async function authRequest(path, options = {}) {
    const target = identityV4 && Object.hasOwn(identityRoutes,path) ? identityRoutes[path] : path;
    return fetch(target, {
      credentials: "same-origin", cache: "no-store", redirect: "error",
      signal: AbortSignal.timeout(10000), ...options
    });
  }

  // Consultamos notificaciones con la identidad activa; descartamos respuestas de sesiones anteriores.
  const notificationMenu = document.getElementById("notification-menu");
  const notificationBell = document.getElementById("notification-bell");
  const notificationBadge = document.getElementById("notification-badge");
  const notificationCounts = document.getElementById("notification-counts");
  const notificationFilter = document.getElementById("notification-filter");
  const notificationStatus = document.getElementById("notification-status");
  const notificationList = document.getElementById("notification-list");
  let notificationEpoch=0, notificationBusy=false, notificationData=null, notificationLast=-Infinity;
  let notificationContext=null, contextBusy=false;
  const activeNotificationRows=document.getElementById("active-notification-rows");
  const activeNotificationStatus=document.getElementById("active-notification-status");
  const securityOption=document.getElementById("notification-security-option");
  const contextLabels=Object.freeze({services:"Servicios",advisory:"Diagnóstico asesor",rfc:"Trazabilidad RFC"});
  const contextStates=Object.freeze({FAILED:"Fallo del proceso",STOPPED:"Proceso detenido",TRANSITION:"En transición",UNKNOWN:"Sin información",RECENT_WINDOW:"Ventana reciente",HISTORICAL:"Histórico",ABSTAIN_WINDOW:"Abstención",FUTURE:"Fecha futura no válida",NOT_STARTED:"Sin datos",INVALID:"Datos inválidos",UNAVAILABLE:"No disponible",CUT_MISMATCH:"Cortes no coincidentes",NO_RCA:"Sin RCA",PENDING:"Pendiente",CLAIMED:"Reclamada",LINKED:"Vinculada",VERIFIED:"Verificada",CANCELLED:"Cancelada",EXPIRED:"Vencida",FAILED_NO_STIMULUS:"Sin estímulo",FAILED_BASELINE_VERIFIED:"Fallo con retorno verificado",REVIEW_REQUIRED:"Revisión requerida"});
  // Presentamos el contexto asesor separado de los incidentes y avisos pendientes.
  function drawNotificationContext(){
    notificationList.replaceChildren();
    notificationStatus.textContent="Contexto de consulta, no incidentes confirmados ni avisos pendientes de lectura.";
    if(!notificationContext){notificationStatus.textContent="Contexto sin consultar o no disponible.";return;}
    for(const [name,section] of Object.entries(notificationContext.sources)){
      if(!Object.hasOwn(contextLabels,name)||!section||!Array.isArray(section.records)||section.records.length>40)continue;
      const article=document.createElement("article"), heading=document.createElement("strong");heading.textContent=contextLabels[name];article.append(heading);
      const status=document.createElement("p");status.className="muted";
      status.textContent=section.transport!=="OK"?"Fuente no disponible.":(section.observed_at_utc?"Corte: "+formatPanama(new Date(section.observed_at_utc))+" · ":"")+(section.truncated?"Página parcial.":"Consulta registrada.");article.append(status);
      for(const record of section.records){const row=document.createElement("p");const detail=String(record.detail), parts=detail.split(" · ");row.textContent=String(record.title)+" · "+(contextStates[parts[0]]||parts[0])+(parts.length===2?" · "+parts[1]:"");article.append(row);}
      if(section.transport==="OK"&&!section.records.length){const row=document.createElement("p");row.textContent=name==="services"?"Sin unidades detenidas, fallidas, en transición o desconocidas en el corte.":"Sin registros para esta consulta.";article.append(row);}
      const route={services:"/home",advisory:"/incidents",rfc:"/rfcs"}[name];
      if(!identityV4||allowedIdentityPages.has(route)){const link=document.createElement("a");link.href=route;link.textContent="Consultar detalle";article.append(link);}
      notificationList.append(article);
    }
    if(!notificationContext.sources.rfc&&session?.role==="OPERATOR"){
      const article=document.createElement("article"),link=document.createElement("a");link.href="/rfcs";link.textContent="Consultar solicitudes propias";article.append(link);notificationList.append(article);
    }
  }
  // Vinculamos la consulta contextual a la sesión y al ciclo activo de la campana.
  async function queryNotificationContext(){
    if(!notificationAllowed()||!notificationMenu.open||notificationFilter.value!=="context"||contextBusy)return;
    const epoch=notificationEpoch,csrf=session.csrf;
    const current=()=>epoch===notificationEpoch&&notificationAllowed()&&session.csrf===csrf;
    contextBusy=true;notificationContext=null;drawNotificationContext();
    try{
      const response=await authRequest("/api/v1/notification-center/context",{signal:AbortSignal.timeout(20000)});
      if(!current())return;
      if(response.status===401||response.status===403){resetNotifications();return;}
      if(!response.ok)throw Error("CONTEXT_UNAVAILABLE");
      const data=await response.json();if(!current())return;
      if(data.schema!=="NETLAB360_NOTIFICATION_CONTEXT_V1"||data.network_mutations_authorized!==false||!data.sources||typeof data.sources!=="object")throw Error("CONTEXT_INVALID");
      if(notificationMenu.open&&notificationFilter.value==="context"){notificationContext=data;drawNotificationContext();}
    }catch{if(current()&&notificationFilter.value==="context")drawNotificationContext();}
    finally{if(epoch===notificationEpoch)contextBusy=false;}
  }
  // Restringimos la campana operacional al alcance y vigencia de la sesión.
  function notificationAllowed(){return session!==null && session.role!=="ADMIN" && serverNow()<session.warningAt;}
  // Invalidamos consultas anteriores y retiramos datos de notificaciones al finalizar la sesión.
  function resetNotifications(){
    globalThis.NetlabToast.reset();
    notificationEpoch++;notificationBusy=false;notificationData=null;notificationLast=-Infinity;
    notificationContext=null;contextBusy=false;notificationFilter.value="all";securityOption.hidden=true;securityOption.disabled=true;
    notificationMenu.open=false;notificationMenu.hidden=true;notificationBadge.hidden=true;
    document.getElementById("notification-read-all").disabled=true;
    notificationCounts.textContent="Sin consulta.";notificationStatus.textContent="";notificationList.replaceChildren();
    activeNotificationRows.replaceChildren();activeNotificationStatus.textContent="Sin consulta.";
  }
  // La gestión operacional no depende del estado de lectura ni del filtro de la campana.
  // La consulta de Prometheus tiene vigencia propia; no conservamos un cero si el corte ha caducado.
  function activeNotificationFresh(section){
    const age=serverNow()*1000-Date.parse(section?.queried_at_utc);
    return section?.transport==="OK"&&Number.isFinite(age)&&age>=-5000&&age<=45000;
  }
  function drawActiveNotifications(){
    activeNotificationRows.replaceChildren();
    if(location.pathname!=="/observability"||!notificationAllowed())return;
    if(!notificationData){activeNotificationStatus.textContent="Consultando fuente de alertas vigentes…";return;}
    const section=notificationData.current;
    if(!activeNotificationFresh(section)){activeNotificationStatus.textContent="Fuente no disponible o caducada; no equivale a cero alertas.";return;}
    const rows=section.records;
    activeNotificationStatus.textContent=section.truncated?"Cobertura parcial · "+rows.length+" registros visibles.":Number.isSafeInteger(section.firing_count)&&Number.isSafeInteger(section.pending_count)?"Activas: "+section.firing_count+" · Pendientes: "+section.pending_count+".":"Recuento no confirmado.";
    if(!section.truncated&&section.firing_count===0&&section.pending_count===0&&rows.length===0){const row=activeNotificationRows.insertRow(),cell=row.insertCell();cell.colSpan=6;cell.textContent="No hay alertas vigentes en la fuente consultada.";}
    const labels={NONE:"Sin asignación",QUEUED:"Atención solicitada",OWNED:"A mi cargo",ASSIGNED:"Asignada"};
    for(const row of rows){
      if(!/^[a-f0-9]{64}$/.test(row.key)||!["firing","pending"].includes(row.state))continue;
      const tr=document.createElement("tr");
      for(const value of [row.title,row.resource,row.state==="firing"?"Activa":"Pendiente",formatPanama(new Date(row.started_at_utc)),labels[row.attention_state]||"—"]){const td=document.createElement("td");td.textContent=value;tr.append(td);}
      const cell=document.createElement("td"),actions=document.createElement("div");actions.className="notification-actions";
      for(const [action,label,enabled] of [["acknowledge","Reconocer",row.can_acknowledge===true&&!row.acknowledged],["request-attention","Solicitar atención",row.can_request_attention===true],["claim-attention","Tomar atención",row.can_claim_attention===true],["release-attention","Liberar atención",row.can_release_attention===true]]){
        if(!enabled)continue;
        const button=document.createElement("button");button.type="button";button.className="secondary";button.textContent=label;
        button.addEventListener("click",async()=>{if(button.disabled)return;button.disabled=true;try{await queryNotifications(row.key,action);}finally{button.disabled=false;}});actions.append(button);
      }
      if(!actions.childElementCount)actions.textContent=row.acknowledged?"Reconocida personalmente":"Solo consulta";
      cell.append(actions);tr.append(cell);activeNotificationRows.append(tr);
    }
  }
  // Proyectamos avisos autorizados con cobertura explícita y acciones delimitadas.
  function drawNotifications(){
    if(!notificationAllowed()||!notificationData)return;
    const data=notificationData;
    securityOption.hidden=!data.security;securityOption.disabled=!data.security;
    if(notificationFilter.value==="security"&&!data.security)notificationFilter.value="all";
    // Todas combina solo secciones ya autorizadas por el servidor.
    const sections=[data.current,data.history,...(data.security?[data.security]:[])];
    const section=notificationFilter.value==="all"?{
      transport:sections.some(s=>s.transport==="OK")?"OK":"UNAVAILABLE",
      truncated:sections.some(s=>s.transport!=="OK"||s.truncated),
      display_truncated:sections.some(s=>s.display_truncated),
      records:sections.filter(s=>s.transport==="OK").flatMap(s=>s.records)
        .sort((a,b)=>Date.parse(b.received_at_utc||b.started_at_utc)-Date.parse(a.received_at_utc||a.started_at_utc))
    }:data[notificationFilter.value];
    const count=n=>Number.isSafeInteger(n)&&n>=0?String(n):"Sin información";
    const known=Number.isSafeInteger(data.unread_visible_count)&&data.unread_visible_count>=0?data.unread_visible_count:0;
    const exact=Number.isSafeInteger(data.unread_count)&&data.unread_count>=0;
    const label=exact?count(data.unread_count):known?"Al menos "+known:"Sin información";
    notificationCounts.textContent="Activas: "+count(data.current.firing_count)+" · No leídas: "+label;
    notificationBadge.hidden=exact&&data.unread_count===0;
    notificationBadge.textContent=exact?count(data.unread_count):known?known+"+":"?";
    document.getElementById("notification-read-all").disabled=known===0;
    notificationBell.setAttribute("aria-label","Notificaciones operacionales · No leídas: "+label);
    if(notificationFilter.value==="context"){drawNotificationContext();return;}
    if(!section)return;
    notificationList.replaceChildren();
    const unread=section.transport==="OK"?section.records.filter(row=>row.read===false):[];
    notificationStatus.textContent=section.transport!=="OK"?"Fuente no disponible.":section.truncated?"Cobertura parcial; se muestran los avisos conocidos.":section.display_truncated?"Página de avisos pendientes; el contador cubre el catálogo adquirido.":unread.length?"":"No hay avisos sin leer en esta consulta.";
    for(const row of unread){
      if(!/^[a-f0-9]{64}$/.test(row.key)||!["/wan","/lan","/observability","/administration","/topology","/services"].includes(row.route)||(identityV4&&!allowedIdentityPages.has(row.route)))continue;
      const article=document.createElement("article"), title=document.createElement("strong"), detail=document.createElement("p"), actions=document.createElement("div");
      title.textContent=row.title+" · "+row.resource;
      const states={firing:row.state?"Activa":"Activación recibida",pending:"Pendiente",resolved:"Resolución recibida",security:"Evento de seguridad"};
      detail.textContent=(states[row.state||row.event]||"Sin información")+" · "+formatPanama(new Date(row.received_at_utc||row.started_at_utc))+" · "+(row.read?"Leída":"No leída")+(row.acknowledged?" · Reconocida personalmente":"");
      const attentionLabels={QUEUED:"Atención solicitada",OWNED:"Atención a mi cargo",ASSIGNED:"Atención asignada"};
      if(Object.hasOwn(attentionLabels,row.attention_state))detail.textContent+=" · "+attentionLabels[row.attention_state];
      detail.className="muted";actions.className="notification-actions";
      const link=document.createElement("a");link.href=row.route;link.textContent="Ver recurso";actions.append(link);
      for(const [action,label,enabled] of [["read","Leer",!row.read],["acknowledge","Reconocer",row.can_acknowledge&&!row.acknowledged],["request-attention","Solicitar atención",row.can_request_attention===true],["claim-attention","Tomar atención",row.can_claim_attention===true],["release-attention","Liberar atención",row.can_release_attention===true]]){
        if(!enabled)continue;
        const button=document.createElement("button");button.type="button";button.className="secondary";button.textContent=label;
        button.addEventListener("click",async()=>{if(button.disabled)return;button.disabled=true;try{await queryNotifications(row.key,action);}finally{button.disabled=false;}});actions.append(button);
      }
      article.append(title,detail,actions);notificationList.append(article);
    }
  }
  // Revalidamos la identidad de sesión durante las consultas y escrituras de avisos.
  async function queryNotifications(key=null,action=null){
    if(!notificationAllowed())return;
    const epoch=notificationEpoch, csrf=session.csrf;
    const current=()=>epoch===notificationEpoch&&notificationAllowed()&&session.csrf===csrf;
    // Una pulsación de escritura espera la consulta previa, pero nunca sobrevive a un cambio de sesión.
    if(key){while(notificationBusy){await new Promise(resolve=>setTimeout(resolve,50));if(!current())return;}}
    if(!current()||notificationBusy||(!key&&performance.now()-notificationLast<2200))return;
    const bulk=key==="read-all"&&action==="read";
    notificationBusy=true;notificationLast=performance.now();
    try{
      const url="/api/v1/notification-center"+(bulk?"/read-all":key?"/"+key+"/"+action:"");
      const headers=key?{"X-CSRF-Token":csrf,...(bulk?{"X-Netlab360-Read-All":"confirmed"}:{})}:{};
      const response=await authRequest(url,key?{method:"POST",headers,signal:AbortSignal.timeout(60000)}:{signal:AbortSignal.timeout(20000)});
      if(!current())return;
      if(response.status===401||response.status===403){resetNotifications();return;}
      if(response.status===429){if(key)notificationStatus.textContent="No se confirmó la escritura; vuelva a consultar.";else if(!notificationData)notificationStatus.textContent="Consulta en curso; se actualizará automáticamente.";return;}
      if(response.status===409){notificationStatus.textContent="La atención cambió o la alerta ya no está activa. Actualice la consulta.";activeNotificationStatus.textContent=notificationStatus.textContent;return;}
      if(!response.ok)throw new Error("NOTIFICATIONS_UNAVAILABLE");
      const data=await response.json();if(!current())return;
      if(data.schema!=="NETLAB360_NOTIFICATION_CENTER_V1"||data.network_mutations_authorized!==false||![data.current,data.history,...(data.security?[data.security]:[])].every(x=>x&&Array.isArray(x.records)&&x.records.length<=200))throw new Error("NOTIFICATIONS_CONTRACT");
      notificationData=data;drawNotifications();drawActiveNotifications();
      void globalThis.NetlabToast.ingest(data,csrf,serverNow()*1000,notificationMenu,current).catch(()=>{});
      if(bulk){
        const b=data.bulk_read;
        if(!b||!Number.isSafeInteger(b.marked_count)||b.marked_count<0||b.scope!=="all-authorized"||typeof b.coverage_complete!=="boolean")throw Error("BULK_READ_CONTRACT");
        notificationStatus.textContent=b.marked_count+" lecturas nuevas confirmadas. "+(b.coverage_complete?"Catálogo autorizado consultado completo.":"Cobertura parcial: solo se leyeron los avisos conocidos; pueden existir otros.");
      }
    }catch(error){if(current()){notificationData=null;notificationBadge.hidden=true;notificationCounts.textContent="Sin información.";notificationList.replaceChildren();notificationStatus.textContent="Consulta no disponible.";activeNotificationRows.replaceChildren();activeNotificationStatus.textContent="Consulta no disponible.";}}
    finally{if(epoch===notificationEpoch)notificationBusy=false;}
  }
  // Confirmamos todos los ámbitos autorizados, no solamente el filtro o la página visible.
  document.getElementById("notification-read-all").addEventListener("click",async event=>{
    const button=event.currentTarget;
    if(!notificationAllowed()||button.disabled||!notificationData)return;
    if(!window.confirm("¿Leer todos los avisos autorizados, incluidos los no visibles? Si hay fuentes parciales, solo se leerán los conocidos. Las alertas activas y su atención no cambiarán."))return;
    button.disabled=true;
    try{await queryNotifications("read-all","read");}
    finally{button.disabled=!notificationAllowed()||!notificationData||notificationData.unread_visible_count===0;}
  });
  // Invalidamos el corte antiguo aunque las consultas automáticas fallen o estén pendientes.
  setInterval(()=>{if(location.pathname==="/observability"&&notificationData&&!activeNotificationFresh(notificationData.current))drawActiveNotifications();},5000);
  notificationMenu.addEventListener("toggle",()=>{
    if(notificationMenu.open){void queryNotifications();if(notificationFilter.value==="context")void queryNotificationContext();}
    else notificationContext=null;
  });
  notificationFilter.addEventListener("change",()=>{drawNotifications();if(notificationFilter.value==="context")void queryNotificationContext();});
  document.getElementById("notification-refresh").addEventListener("click",()=>{void queryNotifications();if(notificationFilter.value==="context")void queryNotificationContext();});
  setInterval(()=>{if(!notificationAllowed()){if(!notificationMenu.hidden)resetNotifications();}else if(!document.hidden){void queryNotifications();if(notificationMenu.open&&notificationFilter.value==="context")void queryNotificationContext();}},5000);
  document.addEventListener("visibilitychange",()=>{if(!document.hidden&&notificationAllowed())void queryNotifications();});
  window.addEventListener("focus",()=>{if(!document.hidden&&notificationAllowed())void queryNotifications();});
  // Proyectamos únicamente el perfil autorizado, sin persistir nombre ni correo.
    // El encabezado solo conserva nombre visible y rol de la sesión actual, no correo ni foto.
  const activeHeader=document.getElementById("console-active-user");
  let activeHeaderEpoch=0;
  async function loadHeaderIdentity(){
    const owner=session,epoch=++activeHeaderEpoch;
    if(!owner||!identityV4||serverNow()>=owner.expiresAt)return;
    try{
      const response=await authRequest("/api/v1/identity/profile");if(!response.ok)return;
      const data=await response.json();
      if(epoch!==activeHeaderEpoch||!session||session.username!==owner.username||session.role!==owner.role||session.csrf!==owner.csrf||serverNow()>=session.expiresAt||data.username!==owner.username||data.role!==owner.role)return;
      globalThis.NetlabHeaderIdentity.paint(activeHeader,owner,data.display_name);
    }catch{/* Conservamos el usuario confirmado si el perfil no está disponible. */}
  }
  window.addEventListener("focus",()=>{if(!document.hidden)void loadHeaderIdentity();});
  document.addEventListener("visibilitychange",()=>{if(!document.hidden)void loadHeaderIdentity();});
  const sessionPanel = document.getElementById("session-panel");
  const ownName = document.getElementById("session-name");
  const ownEmail = document.getElementById("session-email");
  const ownLink = document.getElementById("own-profile-link");
  const ownPhoto = document.getElementById("session-photo");
  const ownInitial = document.getElementById("session-initial");

  // Retiramos la imagen anterior y conservamos una representación local mediante iniciales.
  function resetOwnPhoto(name = "") {
    ownPhoto.removeAttribute("src");
    ownPhoto.hidden = true;
    ownInitial.textContent = name.trim().charAt(0).toUpperCase() || "N";
    ownInitial.hidden = false;
  }
  // Rechazamos respuestas que ya no pertenecen a la sesión y panel vigentes.
  function profileStillCurrent(owner, epoch) {
    return session && epoch === profileEpoch && sessionPanel.open &&
      session.username === owner.username && session.role === owner.role &&
      session.csrf === owner.csrf && serverNow() < session.expiresAt;
  }
  // Leemos solo la foto propia y validamos identidad, tipo y tamaño antes de mostrarla.
  async function loadOwnPhoto(owner, epoch) {
    try {
      const response = await authRequest("/api/v1/identity/photo");
      if (!response.ok || !profileStillCurrent(owner, epoch) ||
          (response.headers.get("Content-Type") || "").split(";")[0] !== "image/png") return;
      const blob = await response.blob();
      if (!blob.size || blob.size > 2 * 1024 * 1024 || !profileStillCurrent(owner, epoch)) return;
      const reader = new FileReader();
      reader.onload = () => {
        if (!profileStillCurrent(owner, epoch) || typeof reader.result !== "string" ||
            !reader.result.startsWith("data:image/png;base64,")) return;
        ownPhoto.src = reader.result;
        ownPhoto.hidden = false;
        ownInitial.hidden = true;
      };
      reader.readAsDataURL(blob);
    } catch { /* Conservamos la inicial si no hay fotografía disponible. */ }
  }

  // Invalidamos peticiones en tránsito y retiramos datos personales al cerrar el panel.
  function clearOwnProfile() {
    profileEpoch++;
    ownName.textContent = "";
    activeHeaderEpoch++;globalThis.NetlabHeaderIdentity.paint(activeHeader,null);
    resetOwnPhoto();
    document.getElementById("console-mode").textContent = "Modo no confirmado";
    ownEmail.textContent = "";
    ownEmail.hidden = true;
    ownLink.hidden = true;
    sessionPanel.open = false;
  }

  // Revalidamos identidad, rol y vigencia antes de presentar el perfil recibido.
  async function loadOwnProfile() {
    const owner = session;
    const epoch = ++profileEpoch;
    ownName.textContent = owner?.username || "";
    resetOwnPhoto(ownName.textContent);
    ownEmail.textContent = "";
    ownEmail.hidden = true;
    if (!identityV4 || !owner || serverNow() >= owner.expiresAt) return;
    try {
      const response = await authRequest("/api/v1/identity/profile");
      if (!response.ok) return;
      const data = await response.json();
      if (!session || epoch !== profileEpoch || session.username !== owner.username ||
          session.role !== owner.role || session.csrf !== owner.csrf ||
          serverNow() >= session.expiresAt || data.username !== owner.username ||
          data.role !== owner.role) return;
      if (typeof data.display_name === "string" && data.display_name.trim())
        ownName.textContent = data.display_name;
      globalThis.NetlabHeaderIdentity.paint(activeHeader,owner,data.display_name);
      resetOwnPhoto(ownName.textContent);
      if (data.has_photo === true) void loadOwnPhoto(owner, epoch);
      if (typeof data.email === "string" && data.email.trim()) {
        ownEmail.textContent = data.email;
        ownEmail.hidden = false;
      }
    } catch { /* Conservamos la identidad de sesión como respaldo. */ }
  }
  sessionPanel.addEventListener("toggle", () => {
    if (sessionPanel.open && session) void loadOwnProfile();
    else {
      profileEpoch++;
      ownEmail.textContent = "";
      ownEmail.hidden = true;
      ownName.textContent = session?.username || "";
      resetOwnPhoto(ownName.textContent);
    }
  });

  // Comprobamos los plazos del servidor y reinicializamos vistas cuando cambia la identidad.
  function showIdentity(data) {
    // Una sesión restringida o sustituida nunca activa las vistas operacionales.
    if (identityV4 && data && data.scope !== "FULL") {
      clearIdentity("Complete la autenticación para continuar.", false);
      location.replace("/identity-access");
      return;
    }
    if (identityV4 && data && data.role !== pageIdentityRole) {
      clearIdentity("La identidad ha cambiado.", false);
      location.replace("/");
      return;
    }
    if (!validIdentity(data) || typeof data.csrf_token !== "string" ||
        !/^[A-Za-z0-9_-]{43}$/.test(data.csrf_token) ||
        ![data.warning_at, data.expires_at, data.absolute_expires_at, data.server_now]
          .every(Number.isSafeInteger) ||
        data.server_now >= data.expires_at || data.warning_at > data.expires_at ||
        data.expires_at > data.absolute_expires_at ||
        data.expires_at - data.warning_at > 60 ||
        data.expires_at - data.server_now > (identityV4 ? 1860 : 360)) {
      throw new Error("INVALID_IDENTITY");
    }
    const first = session === null;
    const identityChanged = session !== null && (session.username !== data.username || session.role !== data.role || session.csrf !== data.csrf_token);
    if (identityChanged) {
      resetNotifications();
      clearOwnProfile();
      rfcView.reset();
      clearCopilot();
      observationInitialized=false;observationView.clear();clearHistory();
      clearDashboard();clearTopology();clearNetwork();resetDebug();
    }
    session = {
      username: data.username, role: data.role, csrf: data.csrf_token,
      expiresAt: data.expires_at, warningAt: data.warning_at,
      absoluteExpiresAt: data.absolute_expires_at,
      serverNow: data.server_now, receivedAt: performance.now()
    };
    document.getElementById("session-user").textContent = session.username;
    document.getElementById("session-role").textContent = session.role;
    document.getElementById("session-expiry").textContent =
      formatPanama(new Date(session.expiresAt * 1000));
    identityLabel.setAttribute("aria-label", "Mi perfil: " + session.username + " · " + session.role);
    identityLabel.title = "Mi perfil";
    if (first || identityChanged) { ownName.textContent = session.username; resetOwnPhoto(session.username); globalThis.NetlabHeaderIdentity.paint(activeHeader,session); void loadHeaderIdentity(); }
    ownLink.hidden = !identityV4;
    // La navegación procede del servidor; los endpoints vuelven a comprobar cada permiso.
    if (identityV4) {
      for (const link of links) link.hidden = !allowedIdentityPages.has(link.getAttribute("href"));
      for (const heading of document.querySelectorAll("#navigation .nav-label")) {
        let visible = false;
        for (let next = heading.nextElementSibling; next && !next.classList.contains("nav-label"); next = next.nextElementSibling)
          if (next.matches("a[data-view]") && !next.hidden) visible = true;
        heading.hidden = !visible;
      }
    } else document.querySelector('[data-view="debug"]').hidden = session.role !== "OPERATOR";
    if (location.pathname === "/debug" && (identityV4 ? !allowedIdentityPages.has("/debug") : session.role !== "OPERATOR")) {
      resetDebug();
      location.replace("/home");
      return;
    }
    accessState.textContent = "Autenticado";
    accessState.dataset.state = "ok";
    shell.hidden = false;
    recoveryPanel.hidden = true;
    notificationMenu.hidden=!notificationAllowed();
    if(first||identityChanged)void queryNotifications();
    if (first || identityChanged) {
      restorePresentation();
      if(location.pathname==="/rfcs")void rfcView.sync(true);
      if(location.pathname==="/copilot")void restoreCopilot();
      if (location.pathname !== "/home") void update();
      refreshCurrent("initial").then(() => restoreContentIfUnchanged());
      if (debugAllowed() && new URLSearchParams(location.search).get("tab") === "docs") openSwagger();
    }
    if(!first&&observationPage&&!observationInitialized)void refreshCurrent("initial");
    authNotice.textContent = "Sesión vigente. Las mutaciones de red están deshabilitadas.";
    controls();
    tick();
  }

  // Recuperamos la sesión vigente mediante el servidor; la cookie no se lee desde JavaScript.
  async function recover() {
    if (busy) return;
    busy = true;
    controls();
    try {
      const response = await authRequest("/api/v1/auth/resume", {
        method: "POST", headers: {"X-Netlab360-Resume": "1"}
      });
      if (response.status === 401) {
        clearIdentity("Inicie sesión para continuar.");
      } else if (response.ok) {
        showIdentity(await response.json());
      } else {
        throw new Error("SESSION_NOT_CONFIRMED");
      }
    } catch {
      clearIdentity("No se pudo comprobar la sesión. Reintente el acceso.", false);
    } finally {
      busy = false;
      controls();
    }
  }

  // Reconsultamos el plazo sin registrar actividad; la escritura administrativa puede acortarlo.
  async function syncSessionDeadline(){
    if(!identityV4||!session||busy||document.hidden)return;
    const owner=session;
    busy=true;
    try{
      const response=await authRequest("/api/v1/auth/resume",{method:"POST",headers:{"X-Netlab360-Resume":"1"}});
      if(session!==owner)return;
      if(response.status===401){clearIdentity("La sesión ha vencido.");return;}
      if(!response.ok)return;
      const data=await response.json();
      if(session!==owner)return;
      if(data.username!==owner.username||data.role!==owner.role||data.csrf_token!==owner.csrf||data.expires_at!==owner.expiresAt||data.warning_at!==owner.warningAt||data.absolute_expires_at!==owner.absoluteExpiresAt)showIdentity(data);
    }catch{ /* La indisponibilidad no extiende el plazo local. */ }
    finally{busy=false;controls();}
  }
  setInterval(()=>void syncSessionDeadline(),15000);
  document.addEventListener("visibilitychange",()=>{if(!document.hidden)void syncSessionDeadline();});

  // Calculamos el tiempo restante y actualizamos controles sin extender por sí mismo la sesión.
  function tick() {
    syncRefreshControls();
    copilotControls();
    if (!session) return;
    const remaining = Math.ceil(session.expiresAt - serverNow());
    globalThis.NetlabIdleWarning.paint(idleDialog,Math.max(0,remaining),serverNow()>=session.warningAt);
    if (remaining <= 0) {
      clearOwnProfile();
      clearCopilot();
      observationInitialized=false;
      jobsView.reset();
      observationView.clear();
      clearDashboard();
      clearHistory();
      clearTopology();
      clearNetwork();
      resetDebug();
      // Otra pestaña puede haber renovado la misma sesión. Consultamos una vez
      // sin extender el plazo; una respuesta no válida retira la identidad.
      if (!busy) recover();
      idleCountdown.textContent = "00:00";
      return;
    }
    if (serverNow() >= session.warningAt) {
      clearTimeout(activityTimer);
      activityTimer = null;
      idleCountdown.textContent =
        String(Math.floor(remaining / 60)).padStart(2, "0") + ":" +
        String(remaining % 60).padStart(2, "0");
      idleDescription.textContent = session.expiresAt >= session.absoluteExpiresAt
        ? "Se alcanzará el límite máximo de la sesión. Vuelva a autenticarse al finalizar."
        : "Detectamos inactividad. Confirme que desea continuar antes de que venza la sesión.";
      if (!idleDialog.open) {
        idleNotice.textContent = "";
        window.NETLAB360Forms.cancelLogout();
        idleDialog.showModal();
      }
    } else if (idleDialog.open) {
      idleDialog.close();
    }
    controls();
    void jobsView.sync();
    void rfcView.sync();
  }

  // Solicitamos la renovación explícita y conservamos el plazo anterior si no se confirma.
  async function renew(confirmed) {
    if (busy || session === null) return;
    if (!confirmed && serverNow() >= session.warningAt) return;
    busy = true;
    lastActivitySent = performance.now();
    controls();
    try {
      const response = await authRequest(
        confirmed ? "/api/v1/auth/continue" : "/api/v1/auth/activity", {
          method: "POST", headers: {"X-CSRF-Token": session.csrf}
        });
      if (response.status === 401 || response.status === 403) {
        busy = false;
        await recover();
      } else if (response.ok) {
        showIdentity(await response.json());
      } else {
        throw new Error("ACTIVITY_NOT_CONFIRMED");
      }
    } catch {
      authNotice.textContent = "No se confirmó la renovación. El plazo anterior sigue vigente.";
      idleNotice.textContent = "No se confirmó la renovación. Reintente.";
    } finally {
      busy = false;
      controls();
      tick();
    }
  }

  // Registramos actividad humana delimitada; los sondeos no renuevan la sesión.
  function recordActivity(event) {
    // No renovamos por carga, foco, sondeos, movimientos accidentales ni
    // eventos sintéticos. Limitamos a una solicitud cada quince segundos.
    if (!event.isTrusted || !session || busy || serverNow() >= session.warningAt ||
        idleDialog.open) return;
    clearTimeout(activityTimer);
    const delay = Math.max(0, 15000 - (performance.now() - lastActivitySent));
    activityTimer = setTimeout(() => {
      activityTimer = null;
      renew(false);
    }, delay);
  }

  for (const event of ["pointerdown", "keydown", "wheel", "touchstart"]) {
    document.addEventListener(event, recordActivity, {passive: true});
  }

  // Cerramos la sesión a través del servidor y retiramos la información asociada del navegador.
  async function closeSession(switchAccount=false) {
    if (busy || session === null) return;
    busy = true;
    controls();
    try {
      const response = await authRequest("/api/v1/auth/logout", {
        method: "POST", headers: {"X-CSRF-Token": session.csrf}
      });
      if (response.status === 401) {
        clearIdentity("Sesión no vigente. Inicie sesión nuevamente.");
      } else if (response.ok && (await response.json()).logged_out === true) {
        if(switchAccount===true&&identityV4){
          clearIdentity("Sesión cerrada correctamente.",false);
          location.replace("/login?switch=1");
        }else clearIdentity("Sesión cerrada correctamente.");
      } else {
        throw new Error("LOGOUT_NOT_CONFIRMED");
      }
    } catch {
      authNotice.textContent = "No se confirmó el cierre remoto. Reintente.";
      idleNotice.textContent = "No se confirmó el cierre remoto. Reintente.";
    } finally {
      busy = false;
      controls();
    }
  }

  // El cierre voluntario requiere confirmación; la alerta de inactividad ya ofrece una elección explícita.
  logout.addEventListener("click", () => {
    if (busy || !session) return;
    window.NETLAB360Forms.confirmLogout(closeSession);
  });
  consoleSwitch.addEventListener("click",()=>{
    if(!identityV4||busy||!session)return;
    if(window.confirm("¿Cambiar usuario? Se cerrará la sesión actual y deberá autenticarse nuevamente."))void closeSession(true);
  });
  idleLogout.addEventListener("click", closeSession);
  idleContinue.addEventListener("click", () => renew(true));
  idleDialog.addEventListener("cancel", event => event.preventDefault());
  window.addEventListener("focus", () => { if (session) recover(); });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && session) recover();
  });

  // Cada ruta se comprueba en el servidor; las vistas no habilitadas no consultan fuentes.
  const links = Array.from(document.querySelectorAll("#navigation a[data-view]"));
  const active = links.find(link => link.getAttribute("href") === location.pathname);
  if (active) {
    active.classList.add("current");
    active.setAttribute("aria-current", "page");
    const home = active.dataset.view === "home";
    document.getElementById("home-view").hidden = !home;
    const debug = active.dataset.view === "debug";
    const history = active.dataset.view === "observability";
    const topology = active.dataset.view === "topology";
    const network = ["/wan","/lan","/services","/lacp","/sdn","/intelligence"].includes(location.pathname);
    const jobs = active.dataset.view === "diagnostics";
    const rfc = active.dataset.view === "rfcs";
    document.getElementById("rfc-view").hidden = !rfc;
    document.getElementById("jobs-view").hidden = !jobs;
    const copilot = active.dataset.view === "copilot";
    document.getElementById("copilot-view").hidden = !copilot;
    const aiops = active.dataset.view === "incidents";
    document.getElementById("aiops-view").hidden = !aiops;
    document.getElementById("module-view").hidden = home || debug || history || topology || network || jobs || aiops || copilot || rfc;
    document.getElementById("network-view").hidden = !network;
    document.getElementById("topology-view").hidden = !topology;
    document.getElementById("history-view").hidden = !history;
    document.getElementById("debug-view").hidden = !debug;
    const label = active.querySelector(".nav-text").textContent;
    document.getElementById("module-title").textContent = label;
    document.title = "NETLAB360 | " + label;
  }

  // El explorador nunca toma URLs del usuario ni exporta respuestas de error.
  const debugSelect = document.getElementById("debug-select");
  const debugNotice = document.getElementById("debug-notice");
  const debugMeta = document.getElementById("debug-meta");
  const debugOutput = document.getElementById("debug-output");
  const debugCatalog = document.getElementById("debug-catalog");
  const exportButtons = ["debug-copy", "debug-json", "debug-csv"].map(id => document.getElementById(id));
  const debugPaths = new Map([
    ["health", "/healthz"], ["capabilities", "/api/v1/capabilities"],
    ["sources", "/api/v1/sources"], ["metrics", "/api/v1/metrics"],
    ["diagnostics", "/api/v1/diagnostics"], ["advisory", "/api/v1/advisory"]
  ]);
  let debugEpoch = 0;
  let debugResult = null;
  let debugReady = false;
  let debugBusy = false;

  // Limitamos el explorador técnico a la vista y al perfil autorizado.
  function debugAllowed() {
    return location.pathname === "/debug" && (identityV4 ? session !== null && allowedIdentityPages.has("/debug") : session?.role === "OPERATOR") &&
      serverNow() < session.expiresAt;
  }

  // Invalidamos las consultas técnicas anteriores y retiramos su resultado de la interfaz.
  function resetDebug() {
    closeSwagger();
    debugEpoch++;
    debugResult = null;
    debugReady = false;
    debugBusy = false;
    debugSelect.replaceChildren();
    debugCatalog.replaceChildren();
    debugSelect.disabled = true;

    exportButtons.forEach(button => button.disabled = true);
    debugOutput.textContent = "Sin resultados.";
    debugMeta.textContent = "Sin consulta.";
    debugNotice.textContent = "Esperando catálogo.";
  }

  // El documento Swagger comparte origen y sesión, no estilos ni estado de las consultas.
  const swaggerHost = document.getElementById("swagger-host");
  const swaggerPanel = document.getElementById("debug-docs");
  const queryPanel = document.getElementById("debug-queries");
  const docsTab = document.getElementById("debug-tab-docs");
  const queriesTab = document.getElementById("debug-tab-queries");
  let swaggerEpoch=0,swaggerPending=false,swaggerObserver=null;
  // Traducimos únicamente rótulos de la interfaz; no tocamos valores, rutas ni código.
  const swaggerLabels = Object.freeze({
    "Servers":"Servidores","Parameters":"Parámetros","No parameters":"Sin parámetros",
    "Responses":"Respuestas","Code":"Código","Description":"Descripción","Links":"Enlaces",
    "No links":"Sin enlaces","Successful Response":"Respuesta exitosa","Validation Error":"Error de validación",
    "Example Value":"Valor de ejemplo","Schema":"Esquema","Schemas":"Esquemas","Models":"Modelos",
    "Media type":"Tipo de medio","Controls Accept header.":"Controla la cabecera Accept.",
    "Try it out":"Probar consulta","Execute":"Ejecutar","Cancel":"Cancelar","Clear":"Limpiar",
    "Request URL":"URL de solicitud","Server response":"Respuesta del servidor","Response body":"Cuerpo de respuesta",
    "Response headers":"Cabeceras de respuesta","Request body":"Cuerpo de solicitud",
    "Details":"Detalles","Name":"Nombre","Required":"Obligatorio","Download":"Descargar",
    "Health":"Salud","Capabilities":"Capacidades","Probes":"Sondas","Notifications":"Notificaciones",
    "Job Catalog":"Catálogo de pruebas","Job History":"Historial de pruebas",
    "Submit":"Enviar prueba","Read Job":"Consultar prueba","Cancel Job":"Cancelar prueba",
    "Me":"Identidad actual","Resume":"Reanudar sesión","Record Activity":"Registrar actividad",
    "Continue Session":"Continuar sesión","Operator Check":"Verificar rol de operador",
    "History":"Históricos","List Catalog":"Consultar catálogo","Probe":"Consultar recurso",
    "Response Code":"Código de respuesta","Response Description":"Descripción de respuesta",
    "Response content type":"Tipo de contenido de respuesta","Request content type":"Tipo de contenido de solicitud",
    "Undocumented":"Sin documentar","Copy":"Copiar","Copy to clipboard":"Copiar al portapapeles",
    "Diagnostics":"Diagnóstico","Topology":"Topología","Sources":"Fuentes","Metrics":"Métricas",
    "Alerts":"Alertas","Advisory":"Consulta asesora","Login":"Iniciar sesión","Logout":"Cerrar sesión",
    "Default":"Predeterminado","Available values":"Valores disponibles",
    "No response body":"Sin cuerpo de respuesta","Response":"Respuesta",
    "Request":"Solicitud","Deprecated":"En desuso","Example":"Ejemplo"
  });
  // Adaptamos la presentación local de Swagger sin habilitar operaciones de escritura.
  function decorateSwagger(doc){
    const root=doc.getElementById("swagger-ui");
    if(!root)return;
    const info=root.querySelector(".info")?.closest(".wrapper");
    const servers=root.querySelector(".scheme-container");
    if(info&&servers&&info.parentElement===servers.parentElement){
      info.parentElement.classList.add("netlab-docs-grid");
      info.classList.add("netlab-docs-info");
      servers.classList.add("netlab-docs-servers");
    }
    // Swagger anida rótulos en spans y em; las cabeceras también pueden ser td.
    const selectors=".servers-title,.opblock-summary-description,.opblock-section-header h4,.opblock-section-header .tab-header,.parameters-container p,.responses-inner h4,.responses-inner h5,.responses-inner thead th,.responses-inner thead td,.response-col_description__inner p,.response-col_links,.tab li button,.tab li,section.models > h4,.response-control-media-type__title,.response-control-media-type__accept-message,.response-control-media-type__accept-message-wrapper,.btn,.curl-command h4,.request-url h4,.live-responses-table h4,.live-responses-table thead th,.live-responses-table thead td";
    const excluded="pre,code,input,textarea,select,.highlight-code,.microlight,.json-schema-2020-12,.model-box,.model-title";
    const visited=new Set();
    for(const element of root.querySelectorAll(selectors)){
      if(element.closest("pre,code,input,textarea,select,.highlight-code,.microlight,.json-schema-2020-12"))continue;
      const walker=doc.createTreeWalker(element,4);
      for(let node=walker.nextNode();node;node=walker.nextNode()){
        if(visited.has(node)||node.parentElement?.closest(excluded))continue;
        visited.add(node);
        const label=node.nodeValue.trim();
        if(Object.hasOwn(swaggerLabels,label))node.nodeValue=node.nodeValue.replace(label,swaggerLabels[label]);
        else if(node.parentElement?.closest(".response-control-media-type__accept-message,.response-control-media-type__accept-message-wrapper")){
          // Cuando Accept está en un nodo separado, conservamos la palabra reservada.
          const fragments={"Controls":"Controla la cabecera","header.":".","Controls Accept header":"Controla la cabecera Accept"};
          if(Object.hasOwn(fragments,label))node.nodeValue=node.nodeValue.replace(label,fragments[label]);
        }
      }
    }
    // Los controles de expansión de esquemas son rótulos, no identificadores de datos.
    const schemaTypes={object:"Objeto",array:"Arreglo",string:"Cadena",integer:"Entero",number:"Número",boolean:"Booleano",null:"Nulo"};
    for(const element of root.querySelectorAll(".json-schema-2020-12__type,.json-schema-2020-12__attribute--type,.prop-type")){
      for(const node of element.childNodes){
        if(node.nodeType!==3)continue;
        const label=node.nodeValue.trim();
        if(Object.hasOwn(schemaTypes,label))node.nodeValue=node.nodeValue.replace(label,schemaTypes[label]);
      }
    }
    const schemaActions={"Expand all":"Expandir todo","Collapse all":"Contraer todo"};
    for(const button of root.querySelectorAll("section.models button")){
      for(const node of button.childNodes){
        if(node.nodeType!==3)continue;
        const label=node.nodeValue.trim();
        if(Object.hasOwn(schemaActions,label))node.nodeValue=node.nodeValue.replace(label,schemaActions[label]);
      }
    }
    const intro=doc.querySelector(".docs-heading p");
    if(intro&&intro.textContent.includes("Try it out y Execute")){
      intro.textContent=intro.textContent.replace("Try it out y Execute","Probar consulta y Ejecutar");
    }
  }


  // Retiramos el marco de documentación técnica cuando deja de ser necesario.
  function closeSwagger() {
    swaggerEpoch++;swaggerPending=false;
    swaggerObserver?.disconnect();swaggerObserver=null;
    swaggerHost.replaceChildren();
    swaggerPanel.hidden = true;
    queryPanel.hidden = false;
    docsTab.classList.add("secondary");
    queriesTab.classList.remove("secondary");
  }

  // Abrimos exclusivamente la documentación local bajo las condiciones de acceso de operador.
  async function openSwagger() {
    if (!debugAllowed() || serverNow() >= session.warningAt) return;
    queryPanel.hidden = true;
    swaggerPanel.hidden = false;
    docsTab.classList.remove("secondary");
    queriesTab.classList.add("secondary");
    if (swaggerHost.querySelector("iframe") || swaggerPending) return;
    const epoch=++swaggerEpoch;
    const status=document.createElement("p");
    status.className="swagger-notice muted";status.setAttribute("role","status");
    status.textContent="Comprobando documentación y recursos locales…";
    swaggerHost.replaceChildren(status);swaggerPending=true;
    try{
      const response=await authRequest("/docs?embedded=1");
      if(epoch!==swaggerEpoch||!debugAllowed())return;
      if(!response.ok){
        status.textContent=response.status===503?"Documentación no disponible: no se pudieron cargar los recursos locales de Swagger.":response.status===401||response.status===403?"La documentación requiere una sesión de operador vigente.":"No se confirmó la documentación (HTTP "+response.status+").";
        return;
      }
      if(!(response.headers.get("content-type")||"").startsWith("text/html"))throw Error("DOCS_CONTENT");
    }catch{
      if(epoch===swaggerEpoch)status.textContent="No se pudo consultar la documentación. Seleccione nuevamente la pestaña para reintentar.";
      return;
    }finally{if(epoch===swaggerEpoch)swaggerPending=false;}
    if(epoch!==swaggerEpoch||!debugAllowed()||serverNow()>=session.warningAt)return;
    const frame = document.createElement("iframe");
    frame.id = "swagger-frame";
    frame.title = "Documentación interactiva de la API";
    frame.addEventListener("load", () => {
      const doc = frame.contentDocument;
      if(epoch!==swaggerEpoch||!debugAllowed())return;
      if(!doc?.getElementById("swagger-ui")){
        frame.remove();status.textContent="No se pudo representar Swagger. Seleccione nuevamente la pestaña para reintentar.";return;
      }
      status.remove();
      doc.documentElement.dataset.theme = document.documentElement.dataset.theme;
      swaggerObserver?.disconnect();
      decorateSwagger(doc);
      swaggerObserver=new MutationObserver(()=>{
        if(epoch===swaggerEpoch&&debugAllowed())decorateSwagger(doc);
      });
      swaggerObserver.observe(doc.getElementById("swagger-ui"),{childList:true,subtree:true,characterData:true});
      for (const event of ["pointerdown", "keydown", "wheel", "touchstart"]) {
        doc.addEventListener(event, recordActivity, {passive: true});
      }
    });
    frame.src = "/docs?embedded=1";
    swaggerHost.append(frame);
  }

  docsTab.addEventListener("click", openSwagger);
  queriesTab.addEventListener("click", closeSwagger);
  window.addEventListener("pagehide", closeSwagger);

  // Acotamos la respuesta técnica antes de interpretar el contenido recibido.
  async function debugRead(path, maxBytes = 262144) {
    const response = await fetch(path, {method: "GET", credentials: "same-origin",
      cache: "no-store", redirect: "error", signal: AbortSignal.timeout(15000)});
    if (!response.ok) return {status: response.status, data: null};
    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8", {fatal: true});
    let size = 0, raw = "";
    try {
      for (;;) {
        const {done, value} = await reader.read();
        if (done) break;
        size += value.byteLength;
        if (size > maxBytes) throw new Error("LIMIT");
        raw += decoder.decode(value, {stream: true});
      }
      raw += decoder.decode();
      return {status: response.status, data: JSON.parse(raw)};
    } finally {
      await reader.cancel().catch(() => {});
      reader.releaseLock();
    }
  }

  // Cargamos el catálogo permitido y comprobamos las opciones antes de habilitar la consulta.
  async function loadDebug() {
    if (!debugAllowed()) return;
    resetDebug();
    const epoch = debugEpoch;
    try {
      const {status, data} = await debugRead("/api/v1/debug/catalog");
      if (epoch !== debugEpoch || !debugAllowed()) return;
      if (status !== 200 || data?.network_mutations_authorized !== false ||
          !Array.isArray(data.endpoints) || data.endpoints.length !== debugPaths.size) {
        throw new Error("CATALOG");
      }
      const seen = new Set();
      for (const item of data.endpoints) {
        if (seen.has(item.id) || !debugPaths.has(item.id) || debugPaths.get(item.id) !== item.path ||
            item.method !== "GET" || item.role !== (identityV4 ? session?.role : "OPERATOR") ||
            item.probe !== "/api/v1/debug/probe/" + item.id) throw new Error("CATALOG");
        seen.add(item.id);
        const option = document.createElement("option");
        option.value = item.id;
        option.textContent = item.description;
        debugSelect.append(option);
        const row = document.createElement("p");
        const anchor = document.createElement("a");
        anchor.href = item.path;
        anchor.target = "_blank";
        anchor.rel = "noopener noreferrer";
        anchor.textContent = "GET " + item.path;
        row.append(anchor, document.createTextNode(" — " + item.schema + " · " + item.description));
        debugCatalog.append(row);
      }
      debugReady = true;
      debugSelect.disabled = false;

      debugNotice.textContent = "Catálogo disponible. Seleccione una consulta y pulse Ejecutar consulta.";
    } catch {
      if (epoch !== debugEpoch) return;
      resetDebug();
      debugNotice.textContent = "No se pudo validar el catálogo. Recargue la página.";
    }
  }

  // Ejecutamos únicamente la consulta seleccionada del catálogo local y verificamos su respuesta.
  async function runDebug() {
    if (!debugReady || !debugAllowed() || debugBusy || !debugPaths.has(debugSelect.value)) return;
    const epoch = debugEpoch;
    const key = debugSelect.value;
    debugBusy = true;
    debugSelect.disabled = true;
    debugResult = null;

    exportButtons.forEach(button => button.disabled = true);
    debugOutput.textContent = "Consultando…";
    debugNotice.textContent = "Consulta en curso.";
    debugMeta.textContent = "Sin resultado confirmado.";
    const start = performance.now();
    try {
      const {status, data} = await debugRead("/api/v1/debug/probe/" + key);
      if (epoch !== debugEpoch || !debugAllowed()) return;
      debugMeta.textContent = "HTTP " + status + " · " + NetlabNumbers.format(performance.now()-start,"latency") + " ms";
      if (status !== 200 || data?.network_mutations_authorized !== false ||
          data.endpoint !== debugPaths.get(key) || !Array.isArray(data.records) ||
          data.records.length > 128 || typeof data.summary !== "object" || data.summary === null ||
          !Number.isFinite(Date.parse(data.queried_at_utc))) {
        debugOutput.textContent = "Sin respuesta exportable.";
        debugNotice.textContent = status === 429 ? "Límite de consultas. Reintente después de dos segundos." :
          "No se confirmó la consulta.";
        if (status === 401 || status === 403) recover();
        return;
      }
      debugResult = data;
      debugMeta.textContent += " · " + formatPanama(new Date(data.queried_at_utc));
      debugOutput.textContent = JSON.stringify(data, null, 2);
      debugNotice.textContent = "Respuesta normalizada: " + NetlabNumbers.format(data.records.length,"count") + " observaciones.";
      exportButtons.forEach(button => button.disabled = false);
    } catch {
      if (epoch !== debugEpoch) return;
      debugOutput.textContent = "Sin respuesta exportable.";
      debugNotice.textContent = "Consulta no disponible o respuesta demasiado extensa.";
    } finally {
      if (epoch === debugEpoch) {
        debugBusy = false;
        debugSelect.disabled = !debugReady || !debugAllowed();

      }
    }
  }

  // Escapamos los campos de exportación para conservar su representación tabular.
  function csvCell(value) {
    let text = String(value ?? "");
    if (/^[\s]*[=+@-]|^[\t\r\n]/.test(text)) text = "'" + text;
    return '"' + text.replace(/"/g, '""') + '"';
  }

  // Convertimos el resultado técnico en filas delimitadas sin ejecutar su contenido.
  function debugCsv(data) {
    const fields = ["endpoint","queried_at_utc","source","resource","scope","transport",
      "quality","state","observed_at_utc","received_at_utc","age_seconds","max_age_seconds","value"];
    const rows = data.records.length ? data.records :
      Object.entries(data.summary).map(([resource,value]) => ({resource,value}));
    return [fields.map(csvCell).join(","), ...rows.map(row =>
      fields.map(field => csvCell(field === "endpoint" || field === "queried_at_utc" ?
        data[field] : row[field])).join(","))].join("\r\n") + "\r\n";
  }

  // Exportamos una respuesta técnica ya recibida, no una nueva adquisición de red.
  function saveDebug(format) {
    if (!debugResult || !debugAllowed()) return;
    const text = format === "csv" ? debugCsv(debugResult) : JSON.stringify(debugResult, null, 2);
    const url = URL.createObjectURL(new Blob([text], {type: format === "csv" ?
      "text/csv;charset=utf-8" : "application/json"}));
    const link = document.createElement("a");
    link.href = url;
    link.download = "netlab360-diagnostico-" + Date.now() + "." + format;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  debugSelect.addEventListener("change",()=>{
    debugResult=null;
    exportButtons.forEach(button=>button.disabled=true);
    debugOutput.textContent="Sin resultados.";debugMeta.textContent="Sin consulta.";
    debugNotice.textContent="Pulse Ejecutar consulta para consultar el recurso seleccionado.";
  });
  exportButtons[0].addEventListener("click", async () => {
    if (!debugResult || !debugAllowed()) return;
    try {
      await navigator.clipboard.writeText(JSON.stringify(debugResult, null, 2));
      debugNotice.textContent = "JSON copiado.";
    } catch {
      debugNotice.textContent = "No se pudo copiar. Seleccione el texto del resultado.";
    }
  });
  exportButtons[1].addEventListener("click", () => saveDebug("json"));
  exportButtons[2].addEventListener("click", () => saveDebug("csv"));

  // Las consultas son independientes; no se conserva telemetría en almacenamiento web.
  const dashboardStatus = document.getElementById("dashboard-status");
  const dashboardTable = document.getElementById("dashboard-rows");
  const dashboardSite = document.getElementById("dashboard-site");
  const siteOverview = document.getElementById("site-overview");
  // El tablero tiene su propio contrato; las vistas de dominio conservan sus rutas de lectura fijas.
  const dashboardPaths = Object.freeze({
    sources:"/api/v1/sources", metrics:"/api/v1/metrics",
    diagnostics:"/api/v1/diagnostics"
  });
  const qualityLabels = {VALID:"Vigente",STALE:"Vencida",MISSING:"Ausente",INVALID:"Inválida",
    FUTURE:"Fecha futura",PENDING:"Sin consultar",ERROR:"No disponible",LIMITED:"Ocupada"};
  const stateLabels = {NORMAL:"Normal",DEGRADED:"Degradado",FAULT:"Falla",RECOVERY:"Recuperación",UNKNOWN:"Desconocido"};
  let dashboardEpoch=0,dashboardBusy=false,healthBusy=false,dashboardSignature="",healthCut=null,diagnosticCut=null,aiopsCut=null;
  let technologyCut=null,technologyBusy=false,portalStatus=null;
  // La renovación del tablero no equivale a actividad humana ni prolonga la sesión.
  function dashboardAllowed(){return location.pathname==="/home"&&session!==null&&serverNow()<session.expiresAt;}
  function renderDashboard(force=false){return preserveConsoleScroll(()=>renderDashboardContent(force));}
  function renderDashboardContent(force=false){
    const H=NetlabHealthUI,now=performance.now(),snapshot=healthCut&&now<healthCut.until?healthCut.snapshot:null;
    const m=H.model(snapshot),selected=dashboardSite.value;
    const diag=dashboardRows(diagnosticCut?{diagnostics:diagnosticCut}:{},now).filter(r=>r.source==="IA_S06"&&r.quality==="VALID");
    const advisory=H.advisoryView(aiopsCut,now);
    const tech=technologyCut&&now<technologyCut.until?technologyCut.snapshot:null;
    const portal=portalStatus&&now<portalStatus.until?portalStatus.state:null;
    const signature=JSON.stringify([snapshot?.observed_at_utc,selected,diag.map(r=>r.stamp),advisory.state,advisory.text,tech?.observed_at_utc,portal]);
    if(!force&&signature===dashboardSignature)return;dashboardSignature=signature;
    H.apply(document.getElementById("network-health-state"),portal||m.global);
    for(const key of ["coverage","routers","wan","ospf","vlan","lacp","probe"]){const v=m[key];H.apply(document.getElementById("dash-"+key),v.state,v.text);}
    for(const key of ["ha","sdn"])H.apply(document.getElementById("dash-"+key),m[key]);
    H.apply(document.getElementById("dash-inference"),diag.length===2?"NORMAL":diag.length?"DEGRADED":"UNKNOWN",`${diag.length} / 2 vigentes`);
    H.apply(document.getElementById("dash-advisory"),advisory.state,advisory.text);
    dashboardStatus.textContent=portal==="RECOVERY"?"En recuperación. Operaciones temporalmente bloqueadas.":portal==="MAINTENANCE"?"En mantenimiento. Operaciones temporalmente bloqueadas.":snapshot?"Último corte: "+formatPanama(new Date(snapshot.observed_at_utc)):"Sin corte vigente.";
    // El selector afecta únicamente el inventario por sede y las filas del dominio multisede.
    const visible=selected==="all"?H.sites:[selected],cards=document.createDocumentFragment();
    // Reutilizamos indicadores compactos dentro de celdas, sin colorear toda la columna.
    function row(parent,columns){
      const tr=document.createElement("tr");
      for(const column of columns){
        const td=document.createElement("td");
        if(Array.isArray(column)){
          const marker=document.createElement("span");
          td.dataset.state=column[1];
          marker.className="nl-status-chip";
          marker.textContent=column[0];
          td.append(marker);
        }else td.textContent=column;
        tr.append(td);
      }
      parent.append(tr);
    }
    const resources=document.createDocumentFragment();
    // Presentamos únicamente denominadores acreditados por el servidor.
    function scopeText(value){
      const valid=["NORMAL","DEGRADED","FAULT","OFFLINE","UNKNOWN"];
      if(!value||!valid.includes(value.state)||!Number.isInteger(value.known)||!Number.isInteger(value.expected)||value.expected<1||value.known<0||value.known>value.expected)return ["UNKNOWN","Sin cobertura acreditada"];
      return [value.state,`${value.known} / ${value.expected} comprobaciones vigentes`];
    }
    if(selected==="all"){
      const labels={routers:"Routers",wan:"Redundancia WAN",vlan:"VLAN",lacp:"LACP",ha:"HA HTTP",sdn:"SDN",probes:"Sondas"};
      for(const [key,label] of Object.entries(labels)){
        const [state,coverage]=scopeText(snapshot?.scopes?.domains?.[key]);
        row(resources,["Dominio · "+label,H.status(state),coverage]);
      }
    }
    for(const site of visible){
      const card=document.createElement("article"),title=document.createElement("h3");card.className="site-card";title.textContent=site;card.append(title);
      const router=m.observed("router:"+site),l=m.observed("noc:LACP-"+site),ids=H.vlans.filter(v=>v.startsWith(String(H.sites.indexOf(site)+1))),vs=H.count(ids.map(v=>m.observed("vlan:"+v)));
      const ws=site==="HQ"?H.links:H.links.filter(k=>k.includes("-"+site+"-"));
      const w=H.count(ws.map(k=>m.network?.wan?.[k]?.state||"UNKNOWN"));
      for(const [label,state,value] of [["Router",router,H.status(router)[0]],["WAN",w.state,w.text],["VLAN",vs.state,vs.text],["LACP",l,H.status(l)[0]]]){const p=document.createElement("p");p.textContent=label+" · "+value;p.dataset.state=H.status(state)[1];card.append(p);}
      // Conservamos el detalle existente y añadimos la agregación acreditada por sede.
      const [siteState,coverage]=scopeText(snapshot?.scopes?.sites?.[site]);
      const aggregate=document.createElement("p");
      aggregate.textContent="Salud · "+H.status(siteState)[0]+" · "+coverage;
      aggregate.dataset.state=H.status(siteState)[1];
      card.append(aggregate);
      cards.append(card);
      row(resources,["Sede "+site,H.status(siteState),coverage]);
      row(resources,["Router "+site,H.status(router),"Identidad y ejecución"]);
      for(const id of ids)row(resources,["VLAN "+id,H.status(m.observed("vlan:"+id)),"ICMP cliente → gateway"]);
      row(resources,["LACP "+site,H.status(l),"Miembros de agregación"]);
    }
    for(const key of H.links.filter(k=>selected==="all"||selected==="HQ"||k.includes("-"+selected+"-")))row(resources,[key,H.status(m.network?.wan?.[key]?.state),"Adyacencia OSPF bilateral"]);
    if(selected==="all"){row(resources,["Frontal HTTP",H.status(m.ha),"Servicio desde S2"]);row(resources,["SDN independiente",H.status(m.sdn),"Controlador, puertos y pruebas de tráfico"]);}
    reconcileConsole(siteOverview,cards);reconcileConsole(dashboardTable,resources);
    // Separamos duración actual de disponibilidad observada en una ventana móvil.
    const measurements=document.createDocumentFragment();
    for(const id of H.probes){
      const status=m.observed("probe:"+id),matches=snapshot?.probes?.filter(p=>p.id===id)||[],p=matches.length===1&&matches[0].quality==="VALID"&&status!=="UNKNOWN"?matches[0]:null;
      const duration=p?.latest?.duration_seconds,w=p?.windows?.find(x=>x.window_minutes===5),availability=w?.observed_availability_pct;
      row(measurements,[id,H.status(status),typeof duration==="number"&&Number.isFinite(duration)&&duration>=0?(duration*1000).toFixed(3):"—",typeof availability==="number"&&Number.isFinite(availability)&&availability>=0&&availability<=100?availability.toFixed(2)+" %":"—",w?.quality==="OBSERVED"?"Completa":w?.quality==="PARTIAL"?"Parcial":"—"]);
    }
    reconcileConsole(document.getElementById("health-probe-rows"),measurements);
    // Conservamos las fechas locales y el catálogo de procesos sin mezclarlos con las versiones.
    const services=document.createDocumentFragment(), processes=document.createDocumentFragment();
    const date=value=>typeof value==="string"&&Number.isFinite(Date.parse(value))?formatPanama(new Date(value)):"Sin registro";
    const rows=H.technologyRows(tech);
    const installedDate=value=>{if(typeof value!=="string"||!Number.isFinite(Date.parse(value)))return "Sin registro";const parts=Object.fromEntries(new Intl.DateTimeFormat("es-PA",{timeZone:"America/Panama",day:"2-digit",month:"2-digit",year:"numeric"}).formatToParts(new Date(value)).map(p=>[p.type,p.value]));return `${parts.day}/${parts.month}/${parts.year}`;};
    for(const r of rows)row(services,[r.label,r.version,installedDate(r.installed_at_utc)]);
    // Conservamos la naturaleza de la evidencia y el estado administrativo.
    const serviceLabels={...H.units,"resource:frr":"FRRouting","resource:faucet":"Faucet"};
    for(const [unit,label] of Object.entries(serviceLabels)){
      const evidence=snapshot?.service_evidence?.[unit];
      const process=unit.startsWith("resource:")?["No aplica","unknown"]:
        H.processes[snapshot?.services?.[unit]]||H.processes.UNKNOWN;
      const modes={TIMER:"Temporizador",SOCKET:"Socket",PERIODIC_ONESHOT:"Periódico",
        RECOVERY_ONESHOT:"Recuperación",NETWORK_RESOURCE:"Recurso",SERVICE:"Servicio"};
      const kind=evidence?.kind;
      const valid=["COVERAGE","RESOURCE"].includes(kind)&&
        Number.isInteger(evidence.expected)&&Number.isInteger(evidence.known)&&
        evidence.expected>0&&evidence.known>=0&&evidence.known<=evidence.expected;
      const state=valid?H.status(evidence.state):H.status("UNKNOWN");
      const evidenceLabel=valid?[
        (kind==="COVERAGE"?"Cobertura · ":"Resultado · ")+
        `${evidence.known} / ${evidence.expected} · ${state[0]}`,state[1]
      ]:state;
      const scope=valid?evidence.scope:"Sin comprobación funcional específica";
      row(processes,[label,process,evidenceLabel,
        (modes[evidence?.mode]?modes[evidence.mode]+" · ":"")+scope]);
    }
    reconcileConsole(document.getElementById("health-service-rows"),services);
    reconcileConsole(document.getElementById("health-process-rows"),processes);
    document.getElementById("technology-status").textContent=tech?`${rows.length} componentes del proyecto · Inventario local: ${date(tech.observed_at_utc)}`:"Sin inventario tecnológico vigente.";
  }
  // Invalidamos inmediatamente datos de una sesión anterior y solicitudes pendientes.
  function clearDashboard(){dashboardEpoch++;dashboardBusy=false;healthBusy=false;technologyBusy=false;dashboardSignature="";healthCut=null;diagnosticCut=null;aiopsCut=null;technologyCut=null;portalStatus=null;renderDashboard(true);}
  // Renovamos salud aunque el ciclo de diagnósticos o AIOps esté ocupado.
  async function refreshDashboardHealth(){
    if(!dashboardAllowed()||healthBusy||document.hidden||serverNow()>=session.warningAt)return;
    const epoch=dashboardEpoch,started=performance.now();healthBusy=true;
    try{
      const {status,data}=await debugRead("/api/v1/operational-health",524288);
      if(epoch!==dashboardEpoch||!dashboardAllowed())return;
      if(status===401||status===403){clearDashboard();void recover();return;}
      if(status===200){
        healthCut=NetlabHealthUI.accept(data,started,performance.now());
        const state=data?.status?.state,ttl=NetlabHealthUI.remaining(data?.status);
        portalStatus=!healthCut&&["RECOVERY","MAINTENANCE"].includes(state)&&ttl>0?{state,until:started+ttl}:null;
      }
      renderDashboard();
    }catch{if(epoch===dashboardEpoch&&dashboardAllowed())renderDashboard();}
    finally{if(epoch===dashboardEpoch)healthBusy=false;}
  }
  // Actualizamos la tabla de versiones con una lectura autenticada y vigencia independiente.
  async function refreshTechnology(){
    if(!dashboardAllowed()||technologyBusy||document.hidden||serverNow()>=session.warningAt)return;
    const epoch=dashboardEpoch,started=performance.now();technologyBusy=true;
    try{
      const {status,data}=await debugRead("/api/v1/technology",262144);
      if(epoch!==dashboardEpoch||!dashboardAllowed())return;
      if(status===401||status===403){clearDashboard();void recover();return;}
      technologyCut=NetlabHealthUI.acceptTechnology(data,status,serverNow(),started,performance.now());
      renderDashboard();
    }catch{if(epoch===dashboardEpoch&&dashboardAllowed())renderDashboard();}
    finally{if(epoch===dashboardEpoch)technologyBusy=false;}
  }
  // Coordinamos las adquisiciones del tablero según permisos, vigencia y consultas en curso.
  async function updateDashboard(){
    if(!dashboardAllowed()||dashboardBusy||serverNow()>=session.warningAt)return;
    const epoch=dashboardEpoch;dashboardBusy=true;
    const canAiops=!identityV4||(document.documentElement.getAttribute("data-allowed-pages")||"").split(" ").includes("/incidents");
    // Descartamos respuestas de ciclos anteriores y tratamos la caducidad de sesión.
    async function get(key,path){
      const started=performance.now();let result;
      try{result=await debugRead(path,key==="aiops"?2097152:524288);}catch{result={status:0,data:null};}
      if(epoch!==dashboardEpoch||!dashboardAllowed())return;
      const {status,data}=result;
      if(status===401){clearDashboard();void recover();return;}
      if(key==="diagnostics"){
        try{diagnosticCut=status===200?{rows:dashboardBatch(key,data,started)}:null;}catch{diagnosticCut=null;}
      }
      if(key==="aiops"){
        aiopsCut=NetlabHealthUI.acceptAdvisory(data,status,started);
      }
    }
    try{
      const pending=[update(),refreshDashboardHealth(),refreshTechnology(),get("diagnostics","/api/v1/diagnostics")];
      if(canAiops)pending.push(get("aiops","/api/v1/aiops"));else aiopsCut=null;
      await Promise.allSettled(pending);
      if(epoch===dashboardEpoch&&dashboardAllowed())renderDashboard(true);
    }finally{if(epoch===dashboardEpoch)dashboardBusy=false;}
  }
  dashboardSite.addEventListener("change",()=>{if(dashboardAllowed())renderDashboard(true);});
  setInterval(()=>{if(dashboardAllowed())renderDashboard();},1000);
  setInterval(()=>{void refreshDashboardHealth();},2000);
  setInterval(()=>{void refreshTechnology();},30000);
  document.addEventListener("visibilitychange",()=>{if(!document.hidden)void refreshDashboardHealth();});

  // Vistas de dominio: reutilizamos los contratos validados del panel inicial.
  const networkConfig=Object.freeze({
    "/wan":{title:"WAN / OSPF",key:"metrics",prefix:"WAN-END-",scope:"Estado administrativo de extremos WAN. Adyacencias OSPF y conectividad extremo a extremo aún no verificadas en esta vista."},
    "/lan":{title:"LAN / VLAN / ACL",key:"metrics",prefix:"VLAN-",scope:"Estado administrativo de subinterfaces VLAN. No acredita reenvío de tráfico ni cumplimiento de ACL."},
    "/services":{title:"Servicios HTTP / HA",key:"sources",prefix:"FRONTAL_HQ",scope:"Selección del servidor activo observada desde S2; no acredita disponibilidad desde todas las sedes."},
    "/lacp":{title:"Agregación LACP",key:"sources",prefix:"LACP-",scope:"Miembros de la agregación observados en conmutador y cliente. No acredita capacidad agregada ni tráfico."},
    "/sdn":{title:"SDN / OVS / Faucet",key:"sources",prefix:"FAUCET",scope:"Conexión al controlador y flujos observados; no acredita reenvío de tráfico."},
    "/intelligence":{title:"Diagnóstico inteligente",key:"diagnostics",prefix:"HQ_A_",scope:"Inferencia exploratoria del egreso HQ a S1 y S2. Verdad de terreno desconocida; ninguna predicción confirma un incidente ni autoriza cambios."}
  });
  const networkCurrent=networkConfig[location.pathname];
  const networkBody=document.getElementById("network-rows"),networkStatus=document.getElementById("network-status");
  const networkSite=document.getElementById("network-site");
  const inferencePage=location.pathname==="/intelligence";
  let inferenceGrid=null;
  if(inferencePage){
    const tablePanel=networkBody.closest(".panel");
    tablePanel.hidden=true;
    inferenceGrid=document.createElement("div");
    inferenceGrid.className="inference-routes";
    inferenceGrid.setAttribute("aria-label","Inferencia por ruta");
    tablePanel.after(inferenceGrid);
  }
  document.getElementById("network-filter").hidden=!["/wan","/lan","/lacp"].includes(location.pathname);
  networkSite.addEventListener("change",()=>{networkSignature="";renderNetwork();});
  let networkEpoch=0,networkBusy=false,networkBatches={},networkSignature="";
  if(networkCurrent){
    document.getElementById("network-title").textContent=networkCurrent.title;
    document.getElementById("network-scope").textContent=networkCurrent.scope;
  }
  // Exigimos una vista de red y una sesión vigente antes de consultar sus datos.
  function networkAllowed(){return !!networkCurrent&&session!==null&&serverNow()<session.expiresAt;}
  // RCA comparte la sesión y el refresco de la vista de inferencia.
  const rcaPanel=document.getElementById("rca-panel");
  const rcaRoot=document.getElementById("rca-content");
  const rcaNotice=document.getElementById("rca-notice");

  if(rcaPanel)rcaPanel.hidden=!inferencePage;

  function renderRca(view) {
    return preserveConsoleScroll(()=>renderRcaContent(view));
  }

  function renderRcaContent(view) {
    const openKeys=new Set(
      Array.from(rcaRoot.querySelectorAll("details[open]"))
        .map(item=>item.dataset.rcaKey)
    );

    const focused=document.activeElement;
    const focusKey=focused?.tagName==="SUMMARY"&&rcaRoot.contains(focused)
      ? focused.parentElement.dataset.rcaKey : null;

    window.NetlabRca.render(
      rcaRoot,view,stamp=>formatPanama(new Date(stamp)),
      reconcileConsole
    );

    for(const item of rcaRoot.querySelectorAll("details")){
      item.open=openKeys.has(item.dataset.rcaKey);

      if(focusKey&&item.dataset.rcaKey===focusKey)
        item.querySelector("summary")?.focus({preventScroll:true});
    }

  }

  const rcaView=inferencePage&&rcaRoot&&rcaNotice&&window.NetlabRca
    ? window.NetlabRca.createController({
        read:()=>debugRead("/api/v1/rca",4194304),
        allowed:()=>inferencePage&&networkAllowed(),
        clock:()=>performance.now(),
        present:renderRca,
        notice:message=>{rcaNotice.textContent=message;},
        erase:()=>rcaRoot.replaceChildren(),
        unauthorized:()=>{clearNetwork();void recover();}
      })
    : {refresh:async()=>{},tick(){},clear(){}};

  // La evaluación asesora comparte sesión y refresco global.

  // La continuidad documental reside en memoria temporal del servidor.
  const copilotForm=document.getElementById("copilot-form");
  const copilotQuestion=document.getElementById("copilot-question");
  const copilotSubmit=document.getElementById("copilot-submit");
  const copilotStatus=document.getElementById("copilot-status");
  const copilotResult=document.getElementById("copilot-result");
  const copilotAnswer=document.getElementById("copilot-answer");
  const copilotSources=document.getElementById("copilot-sources");
  const copilotWelcome=document.getElementById("copilot-welcome");
  const copilotExchange=document.getElementById("copilot-exchange");
  const copilotUserText=document.getElementById("copilot-user-text");
  const copilotClear=document.getElementById("copilot-clear");
  const copilotCount=document.getElementById("copilot-count");
  const copilotResultTitle=document.getElementById("copilot-result-title");
  const copilotContinuityNotice=document.getElementById("copilot-continuity-notice");
  const copilotThread=document.getElementById("copilot-thread");
  let copilotEpoch=0,copilotBusy=false,copilotRetained=false;
  const copilotHistoryLimit=12;
  const copilotHistoryStatuses=new Set(["ANSWERED","GENERAL","GUIDANCE"]);

  // Delimitamos el acceso al copiloto a la sesión y vista activas.
  function copilotAllowed(){
    return location.pathname==="/copilot" &&
      session!==null && serverNow()<session.expiresAt;
  }

  // Bloqueamos el envío y la limpieza durante una consulta en curso o sin sesión válida.
  function copilotControls(){
    const allowed=copilotAllowed()&&serverNow()<session.warningAt;
    const length=copilotQuestion.value.length;
    copilotCount.textContent=length+"/300";
    copilotQuestion.disabled=!allowed||copilotBusy;
    copilotSubmit.disabled=!allowed||copilotBusy||!copilotQuestion.value.trim()||length>300;
    copilotClear.disabled=!allowed||copilotBusy;
    copilotForm.setAttribute("aria-busy",String(copilotBusy));
  }

  // Retiramos el contenido del copiloto e invalidamos las respuestas de una sesión anterior.
  function clearCopilot(){
    // Invalidamos la presentación, pero no liberamos una consulta aún activa.
    copilotEpoch++;
    copilotRetained=false;
    copilotThread.replaceChildren();
    copilotThread.hidden=true;
    copilotContinuityNotice.textContent="";
    copilotContinuityNotice.hidden=true;
    copilotQuestion.value="";
    copilotUserText.textContent="";
    copilotWelcome.hidden=false;
    copilotExchange.hidden=true;
    copilotResult.hidden=true;
    copilotAnswer.replaceChildren();
    copilotSources.replaceChildren();
    copilotResultTitle.textContent="Respuesta fundamentada";
    document.getElementById("copilot-time").textContent="";
    copilotStatus.textContent="Escribe una consulta para comenzar.";
    copilotControls();
  }

  // Representamos la fecha de consulta sin alterar el instante recibido.
  function formatCopilotTime(date){
    return formatPanama(date);
  }

  // Preparamos texto para la presentación del copiloto sin interpretarlo como HTML arbitrario.
  function copilotText(value){
    return value.replace(/\*\*/g,"").replace(/`/g,"");
  }

  // Representamos el fragmento recibido mediante nodos de presentación controlados.
  function renderCopilotFragment(fragment){
    const wrapper=document.createElement("div");
    const value=fragment.text;
    const lines=value.split("\n");
    wrapper.className="copilot-fragment";

    if(lines.length>=3 && lines[0].startsWith("|") &&
       /^\|[\s:|-]+\|$/.test(lines[1]) &&
       lines.every(line=>line.startsWith("|"))){

      const scroll=document.createElement("div");
      scroll.className="dashboard-table-wrap";
      // Permitimos acceder a las tablas de respuesta con el teclado.
      scroll.tabIndex=0;
      scroll.setAttribute("role","region");
      scroll.setAttribute("aria-label","Tabla de la respuesta del copiloto");

      const table=document.createElement("table");
      const head=document.createElement("thead");
      const body=document.createElement("tbody");

      // Descomponemos una fila Markdown en celdas sin interpretar su contenido como HTML.
      function cells(line){
        return line.trim().replace(/^\||\|$/g,"")
          .split("|").map(text=>text.trim());
      }

      // Creamos las celdas de cabecera o datos con nodos del DOM y contenido de texto.
      function row(values,heading){
        const element=document.createElement("tr");
        for(const value of values){
          const cell=document.createElement(heading?"th":"td");
          cell.textContent=copilotText(value);
          element.append(cell);
        }
        return element;
      }

      const columns=cells(lines[0]);
      head.append(row(columns,true));

      for(const line of lines.slice(2))
        body.append(row(cells(line),false));

      table.append(head,body);
      scroll.append(table);
      wrapper.append(scroll);

    }else if(value.startsWith("- id:")){

      const pre=document.createElement("pre");
      pre.textContent=value;
      wrapper.append(pre);

    }else{

      const paragraph=document.createElement("p");
      paragraph.textContent=copilotText(value);
      wrapper.append(paragraph);

    }

    const reference=document.createElement("details");
    const title=document.createElement("summary");
    const metadata=document.createElement("p");

    title.textContent="Referencia documental · "+fragment.source_id;
    const lineRange=fragment.line_start===fragment.line_end
      ? "Línea "+fragment.line_start
      : "Líneas "+fragment.line_start+"–"+fragment.line_end;
    metadata.textContent=fragment.path+" · "+lineRange;

    metadata.className="muted";
    reference.append(title,metadata);
    wrapper.append(reference);

    return wrapper;
  }

  // Distinguimos la respuesta, sus fuentes y las condiciones de abstención del copiloto.
  function renderCopilot(data){
    const labels={
      ANSWERED:"Respuesta documental disponible.",
      GUIDANCE:"Información sobre Copiloto RAG (IA).",
      GENERAL:"Explicación técnica general no verificada.",
      ABSTAIN:"No hay información documental suficiente para responder.",
      BLOCKED:"Consulta bloqueada por la política de seguridad.",
      INVALID:"La respuesta no superó la validación."
    };

    const reasons={
      SECRET_OUT_OF_SCOPE:"El asistente no proporciona credenciales.",
      LIVE_STATE_OUT_OF_SCOPE:"Consulte la información operacional en las vistas de supervisión.",
      NO_MATCH:"No encontré fuentes documentales pertinentes. Prueba con un componente de NETLAB360 o escribe Consulta general: antes de una pregunta conceptual.",
      GENERAL_PROJECT_SCOPE:"Usa la consulta documental para preguntas sobre NETLAB360. El conocimiento general no contiene evidencia de esta instalación.",
      INSUFFICIENT_EVIDENCE:"Las fuentes recuperadas no permiten fundamentar una respuesta.",
      INSTRUCTION_OVERRIDE:"La consulta contiene una modificación no autorizada de las instrucciones."
    };

    if(!Object.hasOwn(labels,data.status) ||
       data.network_mutations_authorized!==false ||
       data.approval_granted!==false ||
       data.root_cause!==null ||
       !Array.isArray(data.fragments))
      throw new Error("INVALID_COPILOT_RESPONSE");

    const headings={ANSWERED:"Respuesta fundamentada",GUIDANCE:"Acerca de Copiloto RAG (IA)",GENERAL:"Conocimiento técnico general",ABSTAIN:"Consulta sin respuesta",
      BLOCKED:"Consulta bloqueada",INVALID:"Respuesta no válida"};
    copilotResultTitle.textContent=headings[data.status];
    copilotStatus.textContent=labels[data.status];
    copilotAnswer.replaceChildren();
    copilotSources.replaceChildren();

    document.getElementById("copilot-time").textContent=
      "Fecha y hora: "+formatCopilotTime(new Date(data.checked_at_utc));

    if(data.status==="ANSWERED"){

      for(const fragment of data.fragments)
        copilotAnswer.append(renderCopilotFragment(fragment));

      const note=document.createElement("p");
      note.className="muted";
      note.textContent="Información documental; no constituye una medición operacional vigente.";
      copilotSources.append(note);

    }else{

      const note=document.createElement("p");
      if(data.status==="GENERAL"){
        if(typeof data.answer!=="string"||!data.answer.trim()||data.answer.length>1800||
           data.source_scope!=="GENERAL_KNOWLEDGE_NOT_VERIFIED"||
           data.reason!=="GENERAL_KNOWLEDGE"||data.generative_model_used!==true||
           !Array.isArray(data.citations)||data.citations.length!==0||data.fragments.length!==0)
          throw new Error("INVALID_GENERAL");
        note.textContent=data.answer;
        const warning=document.createElement("p");
        warning.className="muted";
        warning.textContent="Generado localmente. No verificado contra NETLAB360; puede contener errores.";
        copilotSources.append(warning);
      }else if(data.status==="GUIDANCE"){
        if(typeof data.answer!=="string"||
           data.reason!=="CAPABILITIES"||
           data.fragments.length!==0)
          throw new Error("INVALID_GUIDANCE");

        note.textContent=data.answer;
      }else{
        note.textContent=reasons[data.reason]||labels[data.status];
      }
      copilotAnswer.append(note);

    }

    copilotResult.hidden=false;
  }

  // Mostramos el estado de continuidad sin convertir una consulta no confirmada en respuesta válida.
  function continuityNotice(message){
    copilotContinuityNotice.textContent=message;
    copilotContinuityNotice.hidden=!message;
  }

  // Incorporamos la consulta visible al historial de la sesión antes de representar otra.
  function archiveCopilotCurrent(){
    if(!copilotRetained||copilotResult.hidden)return;
    const turn=document.createElement("div");
    turn.className="assistant-history-turn";
    const question=copilotUserText.parentElement.cloneNode(true);
    const answer=copilotResult.cloneNode(true);
    answer.querySelector("#copilot-answer").classList.add("assistant-history-answer");
    answer.removeAttribute("id");
    for(const node of [...question.querySelectorAll("[id]"),...answer.querySelectorAll("[id]")])
      node.removeAttribute("id");
    turn.append(question,answer);
    copilotThread.append(turn);
    while(copilotThread.children.length>=copilotHistoryLimit)
      copilotThread.firstElementChild.remove();
    copilotThread.hidden=false;
    copilotRetained=false;
  }

  // Verificamos la estructura del historial antes de mostrar intercambios recuperados.
  function validCopilotHistory(body){
    if(!body||!Array.isArray(body.history)||body.history.length>copilotHistoryLimit)
      throw new Error("INVALID_HISTORY");
    for(const record of body.history){
      if(!record||typeof record.question!=="string"||!record.question.trim()||
         record.question.length>300||!copilotHistoryStatuses.has(record.result?.status))
        throw new Error("INVALID_EXCHANGE");
    }
    return body.history;
  }

  // Reconstruimos las consultas y respuestas de la sesión a partir del historial recibido.
  function renderCopilotHistory(records){
    copilotThread.replaceChildren();
    copilotThread.hidden=true;
    copilotRetained=false;
    for(let i=0;i<records.length;i++){
      const record=records[i];
      renderCopilot(record.result);
      copilotUserText.textContent=record.question;
      copilotRetained=true;
      if(i+1<records.length)archiveCopilotCurrent();
    }
    copilotWelcome.hidden=records.length>0;
    copilotExchange.hidden=records.length===0;
    copilotResult.hidden=records.length===0;
  }

  // Consultamos el historial con CSRF y descartamos resultados de una identidad o época anterior.
  async function readCopilotHistory(csrf,epoch){
    const response=await authRequest("/api/v1/rag/last",{
      method:"POST",headers:{"X-CSRF-Token":csrf}
    });
    if(epoch!==copilotEpoch||!copilotAllowed()||session.csrf!==csrf)return null;
    if(!response.ok)throw new Error("RESTORE_UNAVAILABLE");
    const body=await response.json();
    if(epoch!==copilotEpoch||!copilotAllowed()||session.csrf!==csrf)return null;
    return validCopilotHistory(body);
  }

  // Recuperamos la conversación vigente sin iniciar una nueva consulta generativa.
  async function restoreCopilot(){
    if(!copilotAllowed()||copilotBusy)return;

    const epoch=copilotEpoch;
    const csrf=session.csrf;
    copilotBusy=true;
    copilotControls();

    try{
      const records=await readCopilotHistory(csrf,epoch);
      if(records===null||epoch!==copilotEpoch||!copilotAllowed()||session.csrf!==csrf)return;
      renderCopilotHistory(records);

    }catch{
      if(epoch===copilotEpoch&&copilotAllowed()){
        clearCopilot();
        continuityNotice("No se pudo recuperar la consulta anterior.");
      }
    }finally{
      copilotBusy=false;
      copilotControls();
    }
  }

  copilotForm.addEventListener("submit",async event=>{
    event.preventDefault();

    if(!copilotAllowed()||copilotBusy||
       serverNow()>=session.warningAt)return;

    const question=copilotQuestion.value.trim();

    if(!question||question.length>300)return;

    const epoch=++copilotEpoch;
    const csrf=session.csrf;

    continuityNotice("");
    archiveCopilotCurrent();
    copilotBusy=true;
    copilotWelcome.hidden=true;
    copilotExchange.hidden=false;
    copilotUserText.textContent=question;
    copilotQuestion.value="";
    copilotResult.hidden=true;
    copilotAnswer.replaceChildren();
    copilotSources.replaceChildren();
    copilotStatus.textContent="Consultando fuentes documentales…";
    copilotControls();

    try{
      const response=await authRequest("/api/v1/rag",{
        method:"POST",
        headers:{
          "Content-Type":"application/json",
          "X-CSRF-Token":csrf
        },
        body:JSON.stringify({question}),
        signal:AbortSignal.timeout(245000)
      });

      if(epoch!==copilotEpoch||!copilotAllowed()||
         session.csrf!==csrf)return;

      if(response.status===401||response.status===403){
        clearCopilot();
        void recover();
        return;
      }

      if(response.status===409){
        copilotQuestion.value=question;
        copilotStatus.textContent="Indica el tema en una nueva pregunta; el contexto anterior no está disponible o es demasiado largo.";
        return;
      }

      if(response.status===429){
        copilotQuestion.value=question;
        copilotStatus.textContent="El asistente está ocupado. Reintenta posteriormente.";
        return;
      }

      if(!response.ok)
        throw new Error("PROVIDER_UNAVAILABLE");

      const data=await response.json();

      if(epoch!==copilotEpoch||!copilotAllowed()||
         session.csrf!==csrf)return;

      renderCopilot(data);
      copilotRetained=copilotHistoryStatuses.has(data.status);
      if(copilotRetained){
        try{
          const records=await readCopilotHistory(csrf,epoch);
          if(records!==null&&epoch===copilotEpoch&&copilotAllowed()&&session.csrf===csrf)
            renderCopilotHistory(records);
        }catch{
          if(epoch===copilotEpoch&&copilotAllowed()&&session.csrf===csrf)
            continuityNotice("No se pudo sincronizar el historial temporal.");
        }
      }
      if(epoch===copilotEpoch&&copilotAllowed()&&session.csrf===csrf)
        copilotForm.scrollIntoView({block:"nearest",behavior:"auto"});

    }catch{
      if(epoch===copilotEpoch&&copilotAllowed()){
        copilotQuestion.value=question;
        copilotStatus.textContent="Consulta no disponible. Reintenta posteriormente.";
      }
    }finally{
      // La solicitud anterior debe finalizar antes de permitir otra.
      copilotBusy=false;
      copilotControls();
    }
  });

  copilotQuestion.addEventListener("input",copilotControls);
  copilotQuestion.addEventListener("keydown",event=>{
    if(event.key==="Enter"&&!event.shiftKey&&!event.isComposing){
      event.preventDefault();
      if(!copilotSubmit.disabled)copilotForm.requestSubmit();
    }
  });
  copilotClear.addEventListener("click",async()=>{
    if(copilotClear.disabled)return;

    const epoch=copilotEpoch;
    const csrf=session.csrf;

    copilotBusy=true;
    copilotControls();

    try{
      const response=await authRequest("/api/v1/rag/clear",{
        method:"POST",
        headers:{"X-CSRF-Token":csrf}
      });

      if(epoch!==copilotEpoch||!copilotAllowed()||
         session.csrf!==csrf)return;

      if(!response.ok)throw new Error("CLEAR_UNAVAILABLE");

      clearCopilot();

    }catch{
      if(epoch===copilotEpoch&&copilotAllowed())
        continuityNotice("No se pudo limpiar la consulta. Reintente.");
    }finally{
      copilotBusy=false;
      copilotControls();
      if(copilotAllowed())copilotQuestion.focus();
    }
  });

  window.addEventListener("pagehide",clearCopilot);

  const aiopsPage=location.pathname==="/incidents";
  const aiopsRoot=document.getElementById("aiops-content");
  const aiopsNotice=document.getElementById("aiops-notice");

  // Comprobamos que el diagnóstico AIOps pertenece a la vista y sesión vigentes.
  function aiopsAllowed(){
    return aiopsPage&&session!==null&&serverNow()<session.expiresAt;
  }

  // Presentamos el modelo AIOps mediante el renderizador especializado.
  function renderAiops(view){
    return preserveConsoleScroll(()=>{
      const opened=new Set(
        Array.from(aiopsRoot.querySelectorAll("details[open]"))
          .map(item=>item.dataset.rcaKey)
      );

      const focused=document.activeElement;
      const focusKey=focused?.tagName==="SUMMARY"&&aiopsRoot.contains(focused)
        ? focused.parentElement.dataset.rcaKey : null;

      window.NetlabAiops.render(
        aiopsRoot,view,stamp=>formatPanama(new Date(stamp)),
        reconcileConsole
      );

      for(const item of aiopsRoot.querySelectorAll("details")){
        item.open=opened.has(item.dataset.rcaKey);

        if(focusKey&&item.dataset.rcaKey===focusKey)
          item.querySelector("summary")?.focus({preventScroll:true});
      }
    });
  }

  const aiopsView=aiopsPage&&aiopsRoot&&aiopsNotice&&window.NetlabAiops
    ? window.NetlabAiops.createController({
        read:()=>debugRead("/api/v1/aiops",2097152),
        allowed:aiopsAllowed,
        clock:()=>performance.now(),
        present:renderAiops,
        notice:message=>{aiopsNotice.textContent=message;},
        erase:()=>aiopsRoot.replaceChildren(),
        unauthorized:()=>{clearNetwork();void recover();}
      })
    : {refresh:async()=>{},tick(){},clear(){}};

  window.addEventListener("pagehide",()=>aiopsView.clear());

  window.addEventListener("pagehide",()=>rcaView.clear());

  // Retiramos las observaciones de red al invalidar la vista o sesión.
  function clearNetwork(){
    clearCopilot();
    rcaView.clear();
    aiopsView.clear();
    networkEpoch++;networkBusy=false;networkBatches={};networkSignature="";
    networkBody.replaceChildren();if(inferenceGrid)inferenceGrid.replaceChildren();networkStatus.textContent="Sin observaciones autenticadas.";
  }
  // Conservamos el desplazamiento mientras reconciliamos la presentación por dominio.
  function renderNetwork() {
    return preserveConsoleScroll(()=>renderNetworkContent());
  }

  // Mostramos los datos del dominio seleccionado con sus observaciones y estados correspondientes.
  function renderNetworkContent() {
    if(!networkAllowed())return;
    const rows=dashboardRows(networkBatches,performance.now()).filter(r=>
      r.source===({metrics:"PROMETHEUS_S04",sources:"NOC_S05",diagnostics:"IA_S06"}[networkCurrent.key])&&
      r.resource.startsWith(networkCurrent.prefix)&&(networkSite.value==="all"||observationSite(r)===networkSite.value));
    const signature=JSON.stringify(rows.map(r=>[r.resource,r.quality,r.state,r.stamp,r.details]));
    if(signature===networkSignature)return;
    networkSignature=signature;
    const fragment=document.createDocumentFragment();
    if(inferenceGrid){
      for(const row of rows)fragment.append(renderInferenceCard(row,qualityLabels,stamp=>formatPanama(new Date(stamp))));
      reconcileConsole(inferenceGrid,fragment);
      return;
    }
    for(const row of rows){
      const tr=document.createElement("tr");
      for(const [i,value] of [row.label,row.name,qualityLabels[row.quality],stateLabels[row.state],dashboardDetail(row),row.stamp?formatPanama(new Date(row.stamp)):"—"].entries()){
        const td=document.createElement("td");td.textContent=value;
        if(i===2)td.dataset.state=row.quality==="VALID"?"ok":row.quality==="STALE"?"warn":"unknown";
        if(i===3)td.dataset.state=row.state.toLowerCase();
        presentStateCell(td);
        tr.append(td);
      }
      fragment.append(tr);
    }
    reconcileConsole(networkBody,fragment);
  }
  // Adquirimos las fuentes de la vista operacional y verificamos que su respuesta sigue vigente.
  async function updateNetwork(){
    if(!networkAllowed()||networkBusy||serverNow()>=session.warningAt)return;
    const epoch=networkEpoch,key=networkCurrent.key,started=performance.now();
    networkBusy=true;
    try{
      const {status,data}=await debugRead(dashboardPaths[key]);
      if(epoch!==networkEpoch||!networkAllowed())return;
      if(status===401||status===403){clearNetwork();recover();return;}
      if(status===429){networkStatus.textContent="Consulta compartida ocupada; reintento en la próxima actualización.";return;}
      networkBatches[key]=status===200?{rows:dashboardBatch(key,data,started)}:{error:"ERROR"};
      networkStatus.textContent=status===200?"Última consulta: "+formatPanama(new Date(serverNow()*1000)):"Fuente no disponible.";
    }catch{
      if(epoch!==networkEpoch)return;
      networkBatches[key]={error:"ERROR"};networkStatus.textContent="Fuente no disponible.";
    }finally{
      if(epoch===networkEpoch){networkBusy=false;renderNetwork();}
    }
  }
  setInterval(()=>{
    if(networkAllowed())renderNetwork();
    rcaView.tick();
    aiopsView.tick();
  },1000);

  // El grafo y las observaciones LACP/SDN tienen cortes independientes.
  const topologyMap=document.getElementById("topology-map");
  const topologyStatus=document.getElementById("topology-status");
  const topologyDetails=document.getElementById("topology-details");
  const topologySelection=document.getElementById("topology-selection");
  const topologyWorkspace=document.getElementById("topology-workspace");
  const topologyFull=document.getElementById("topology-fullscreen");
  const topologyMode="detailed";
  let topologyEpoch=0,topologyBusy=false,topologyData=null,topologySelected=null;
  let topologyReceived=0,topologyUnavailable=false,topologyInspectorKey="",topologySources=null;
  const topologySite=document.getElementById("topology-site");
  let topologyBox=window.NetlabTopology.viewport(topologyMode);
  function applyTopologyBox(){topologyMap.setAttribute("viewBox",topologyBox.join(" "));}
  // Restablecemos el área y la selección inicial del mapa según el modo de topología.
  function resetTopologyBox(){topologySite.value="all";topologyBox=window.NetlabTopology.viewport(topologyMode);applyTopologyBox();}
  topologySite.addEventListener("change",()=>{
    topologyBox=window.NetlabTopology.viewport(topologyMode,topologySite.value);applyTopologyBox();
  });
  for(const [id,zoom,dx,dy] of [["zoom-in",0.8,0,0],["zoom-out",1.25,0,0],["left",1,-0.2,0],["right",1,0.2,0],["up",1,0,-0.2],["down",1,0,0.2]]){
    document.getElementById("topology-"+id).addEventListener("click",()=>{
      topologyBox=window.NetlabTopology.moveViewport(topologyMode,topologyBox,zoom,dx,dy);applyTopologyBox();
    });
  }
  document.getElementById("topology-reset").addEventListener("click",resetTopologyBox);
  topologyFull.hidden=false;
  document.getElementById("topology-title").textContent="Topología en vivo";

  // Delimitamos las consultas del mapa a la vista activa con sesión vigente.
  function topologyAllowed() {
    return location.pathname==="/topology" && session!==null && serverNow()<session.expiresAt;
  }

  // Invalidamos el corte topológico y limpiamos el inspector de elementos.
  function clearTopology() {
    topologyEpoch++;topologyBusy=false;topologyData=null;topologySelected=null;
    topologyUnavailable=false;topologyInspectorKey="";topologySources=null;
    window.NetlabTopology.reset(topologyMap);topologyDetails.replaceChildren();
    resetTopologyBox();
    topologySelection.textContent="Seleccione un equipo o enlace.";
    topologyStatus.textContent="Sin observación topológica vigente.";

    if(document.fullscreenElement===topologyWorkspace)document.exitFullscreen().catch(()=>{});
  }

  // Reconciliamos el mapa sin alterar innecesariamente la posición de lectura.
  function renderTopology() {
    return preserveConsoleScroll(()=>renderTopologyContent());
  }

  // Proyectamos la topología con edad y procedencia, separando selección de estado operacional.
  function renderTopologyContent() {
    if(!topologyData||!topologyAllowed()) return;
    const model=window.NetlabTopology;
    const elapsed=(performance.now()-topologyReceived)/1000;
    const rows=dashboardRows({sources:topologySources},performance.now());
    const aged=model.augment(model.aged(topologyData,elapsed,topologyUnavailable),rows);
    if(!topologyUnavailable&&!model.isFresh(topologyData.graph,elapsed))
      topologyStatus.textContent="Observación caducada. Inventario conservado sin estados vigentes.";
    const display=model.view(aged,topologyMode);
    model.render(topologyMap,aged,topologySelected,id=>{
      topologySelected=topologySelected===id?null:id;
      renderTopology();
    },topologyMode);
    applyTopologyBox();
    const item=[...display.nodes,...display.links].find(x=>x.id===topologySelected);
    const label=item?model.name(item):"Seleccione un equipo o enlace.";
    const detailRows=item?model.details(item,formatPanama):[];
    const key=JSON.stringify([label,detailRows]);
    if(key!==topologyInspectorKey){
      topologyInspectorKey=key;topologySelection.textContent=label;
      const fragment=document.createDocumentFragment();
      for(const [name,value] of detailRows){
        const dt=document.createElement("dt"),dd=document.createElement("dd");
        dt.textContent=name;dd.textContent=value;fragment.append(dt,dd);
      }
      reconcileConsole(topologyDetails,fragment);
    }
  }

  // Comprobamos el corte recibido antes de actualizar la representación del grafo.
  async function updateTopology() {
    if(!topologyAllowed()||topologyBusy)return;
    if(serverNow()>=session.warningAt)return;
    const epoch=topologyEpoch,started=performance.now();
    topologyBusy=true;
    try {
      const {status,data}=await debugRead("/api/v1/topology");
      if(epoch!==topologyEpoch||!topologyAllowed()) return;
      if(status===401||status===403) {clearTopology();recover();return;}
      if(status===429){
        topologyStatus.textContent="Consulta compartida ocupada. Intente nuevamente o espere la próxima actualización.";
        return;
      }
      if(status!==200||!window.NetlabTopology.valid(data)||data.graph.quality!=="VALID") throw new Error("GRAPH");
      topologyData=data;topologyReceived=started;topologyUnavailable=false;
      renderTopology();
      const sourceStarted=performance.now();
      let extraStatus="Fuentes adicionales consultadas.";
      try {
        const extra=await debugRead("/api/v1/sources");
        if(epoch!==topologyEpoch||!topologyAllowed())return;
        if(extra.status===401||extra.status===403){clearTopology();recover();return;}
        if(extra.status===200)topologySources={rows:dashboardBatch("sources",extra.data,sourceStarted)};
        else if(extra.status===429)extraStatus="Fuentes adicionales ocupadas; se conserva su corte anterior.";
        else {topologySources=null;extraStatus="Fuentes adicionales no disponibles.";}
      }catch{
        if(epoch!==topologyEpoch||!topologyAllowed())return;
        topologySources=null;extraStatus="Fuentes adicionales no disponibles.";
      }
      renderTopology();
      const full=window.NetlabTopology.augment(data,[]);
      topologyStatus.textContent="Grafo: "+formatPanama(new Date(data.graph.observed_at_utc))+
        " · "+NetlabNumbers.format(full.nodes.length,"count")+" equipos y "+NetlabNumbers.format(full.links.length,"count")+" relaciones de inventario · "+NetlabNumbers.format(data.warning_count,"count")+" advertencias. "+extraStatus;
    } catch {
      if(epoch!==topologyEpoch) return;
      topologyUnavailable=true;topologySources=null;
      renderTopology();
      topologyStatus.textContent="Fuente temporalmente no disponible. Conservamos el inventario sin estados vigentes.";
    } finally {
      if(epoch===topologyEpoch) topologyBusy=false;
    }
  }
  setInterval(()=>{
    if(topologyData&&topologyAllowed())renderTopology();
  },1000);
  topologyFull.addEventListener("click",async()=>{
    try {
      if(document.fullscreenElement===topologyWorkspace)await document.exitFullscreen();
      else await topologyWorkspace.requestFullscreen();
    } catch {topologyStatus.textContent="El navegador no permitió cambiar a pantalla completa.";}
  });
  document.addEventListener("fullscreenchange",()=>{
    if(document.fullscreenElement===topologyWorkspace){ document.getElementById("refresh-menu").open=false; topologyWorkspace.prepend(refreshControls); }
    else document.getElementById("refresh-slot").append(refreshControls);
    topologyFull.textContent=document.fullscreenElement===topologyWorkspace?"Salir de pantalla completa":"Pantalla completa";
  });

  // Las series históricas permanecen en memoria y se descartan al perder la sesión.
  const historyGroup = document.getElementById("history-group");
  const historyWindow = document.getElementById("history-window");
  const historyStatus = document.getElementById("history-status");
  const historyPlot = document.getElementById("history-plot");
  let historyEpoch = 0, historyBusy = false, historyData = null, alertsData=null;
  let historyTimer=null,historyRequest=Promise.resolve();
  const alertsSite=document.getElementById("alerts-site"),alertsExport=document.getElementById("alerts-export");
  const alertNames=Object.freeze({
    NETLAB360S04ExporterUnavailable:"Exportador no disponible",NETLAB360S04CollectorUnknown:"Colector sin observación",
    NETLAB360S04WANAdminDown:"WAN administrativamente inactiva",NETLAB360S04VLANAdminDown:"VLAN administrativamente inactiva",NETLAB360S04RouterStopped:"Router detenido"
  });
  function clearAlerts(){
    alertsData=null;alertsExport.disabled=true;
    for(const id of ["alerts-current-rows","alerts-history-rows"])document.getElementById(id).replaceChildren();
    for(const id of ["alerts-current-status","alerts-history-status"])document.getElementById(id).textContent="Sin consulta confirmada.";
  }
  // Validamos el contrato de alertas antes de construir filas o exportaciones.
  function validateAlerts(data){
    if(data?.project!=="NETLAB360"||data.schema_version!==1||data.network_mutations_authorized!==false)throw Error("ALERTS");
    for(const [batch,max,historical] of [[data.current,50,false],[data.history,200,true]]){
      if(!batch||!["OK","INVALID","UNAVAILABLE","NOT_STARTED"].includes(batch.transport)||
         !Array.isArray(batch.records)||batch.records.length>max||(batch.transport!=="OK"&&batch.records.length))throw Error("ALERT_BATCH");
      if(historical&&batch.transport==="OK"&&(!Number.isSafeInteger(batch.total)||batch.total<batch.records.length||
          !Number.isFinite(Date.parse(batch.captured_at_utc))))throw Error("ALERT_HISTORY");
      for(const row of batch.records){
        if(!Object.hasOwn(alertNames,row.alertname)||!["HQ","S1","S2","GLOBAL"].includes(row.site)||
           !["pending","firing",...(historical?["resolved"]:[])].includes(row.state)||
           typeof row.resource!=="string"||row.resource.length>64||
           !Number.isFinite(Date.parse(historical?row.observed_at_utc:row.active_at_utc))||
           (historical&&!["verified_G3_terminal_log","prometheus_active_alerts"].includes(row.source)))throw Error("ALERT_RECORD");
      }
    }
    return data;
  }
  // Proyectamos las alertas recibidas para su presentación tabular.
  function alertRows(batch){
    return batch.records.filter(row=>alertsSite.value==="all"||row.site===alertsSite.value||row.site==="GLOBAL");
  }
  // Conservamos la posición de lectura al actualizar la tabla de alertas.
  function renderAlerts() {
    return preserveConsoleScroll(()=>renderAlertsContent());
  }

  // Mostramos las alertas disponibles y sus estados sin inventar registros ausentes.
  function renderAlertsContent() {
    if(!alertsData||!historyAllowed())return;
    for(const [batch,key,historical] of [[alertsData.current,"current",false],[alertsData.history,"history",true]]){
      const rows=alertRows(batch),body=document.getElementById("alerts-"+key+"-rows");
      const fragment=document.createDocumentFragment();
      for(const row of rows){
        const tr=document.createElement("tr");
        const values=[alertNames[row.alertname],row.site,row.resource,{pending:"Pendiente",firing:"Activa",resolved:"Resuelta"}[row.state],
          formatPanama(new Date(historical?row.observed_at_utc:row.active_at_utc))];
        if(historical)values.push(row.source==="verified_G3_terminal_log"?"Registro de ensayo verificado":"Prometheus");
        for(const [i,value] of values.entries()){
          const td=document.createElement("td");td.textContent=value;
          if(i===3)td.dataset.state={pending:"warn",firing:"fault",resolved:"ok"}[row.state];
          presentStateCell(td);
          tr.append(td);
        }
        fragment.append(tr);
      }
      reconcileConsole(body,fragment);
      const status=document.getElementById("alerts-"+key+"-status");
      status.textContent=batch.transport!=="OK"?"Fuente no disponible; no equivale a cero alertas.":
        historical?NetlabNumbers.format(rows.length,"count")+" registros de la copia · "+NetlabNumbers.format(batch.total,"count")+" registrados en origen · Copia: "+formatPanama(new Date(batch.captured_at_utc)):
        NetlabNumbers.format(rows.length,"count")+" alertas observadas en la vista"+(batch.truncated?" · Resultado limitado":"")+". Consulta: "+formatPanama(new Date(batch.queried_at_utc));
    }
    alertsExport.disabled=alertsData.history.transport!=="OK";
  }
  alertsSite.addEventListener("change",renderAlerts);
  alertsExport.addEventListener("click",()=>{
    if(!alertsData||!historyAllowed()||alertsData.history.transport!=="OK")return;
    const lines=[["Alerta","Sede","Recurso","Estado","Observado UTC","Origen"],...alertRows(alertsData.history).map(row=>
      [alertNames[row.alertname],row.site,row.resource,row.state,row.observed_at_utc,row.source])];
    const url=URL.createObjectURL(new Blob([lines.map(row=>row.map(csvCell).join(",")).join("\r\n")+"\r\n"],{type:"text/csv;charset=utf-8"}));
    const link=document.createElement("a");link.href=url;link.download="alertas-historicas.csv";link.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  });
  // Recuperamos alertas con los límites de consulta y descartamos respuestas obsoletas.
  async function updateAlerts(retry=true){
    if(!historyAllowed()||historyBusy||serverNow()>=session.warningAt)return;
    const epoch=historyEpoch;historyBusy=true;alertsExport.disabled=true;
    historyStatus.textContent="Consultando alertas y transiciones…";
    try{
      const {status,data}=await debugRead("/api/v1/alerts");
      if(epoch!==historyEpoch||!historyAllowed())return;
      if(status===401||status===403){clearHistory();recover();return;}
      if(status===429&&retry){
        historyStatus.textContent="Consulta ocupada; reintento en dos segundos.";
        historyTimer=setTimeout(()=>{if(epoch===historyEpoch&&historyAllowed()&&!document.hidden)void queueHistory(epoch,false);},2100);
        return;
      }
      if(status!==200)throw Error("ALERTS_HTTP");
      alertsData=validateAlerts(data);renderAlerts();
      historyStatus.textContent="Consulta de alertas completada.";
    }catch{
      if(epoch===historyEpoch){clearAlerts();historyStatus.textContent="No se pudo confirmar la consulta de alertas.";}
    }finally{if(epoch===historyEpoch)historyBusy=false;}
  }
  let plotlyLoading = null, historyDraw = Promise.resolve();
  const observationView = window.NetlabObservation?.create(debugRead,
    () => session ? {key:session.username+":"+session.role,role:session.role,active:serverNow()<session.warningAt} : null,
    formatPanama,loadPlotly,NetlabNumbers.format,preserveConsoleScroll) || {clear(){},controls(){},refresh(){},refreshNotifications(){}};

  // Restringimos la consulta histórica a la vista y sesión correspondientes.
  function historyAllowed() {
    return location.pathname === "/observability" && session !== null &&
      serverNow() < session.expiresAt;
  }

  // Invalidamos la adquisición histórica y retiramos las series anteriores.
  function clearHistory() {
    historyEpoch++;
    clearTimeout(historyTimer);historyTimer=null;
    historyData = null;
    clearAlerts();
    historyBusy = false;

    for (const id of ["history-valid","history-null","history-series","history-scope"])
      document.getElementById(id).textContent = "—";
    historyStatus.textContent = "Sin consulta histórica vigente.";
    historyPlot.hidden = true;
    // Serializamos el borrado después de cualquier dibujo pendiente.
    historyDraw = historyDraw.catch(()=>{}).then(()=>{
      if (window.Plotly) window.Plotly.purge(historyPlot);
      historyPlot.replaceChildren();
    });
  }

  function loadPlotly() {
    if (window.Plotly) return Promise.resolve(window.Plotly);
    if (!plotlyLoading) {
      plotlyLoading = new Promise((resolve,reject)=>{
        const script=document.createElement("script");
        script.src="/ui/static/plotly.js";
        script.onload=()=>window.Plotly?.newPlot?resolve(window.Plotly):reject(new Error("PLOTLY"));
        script.onerror=()=>reject(new Error("PLOTLY"));
        document.head.append(script);
      }).catch(error=>{plotlyLoading=null;throw error;});
    }
    return plotlyLoading;
  }

  // Dibujamos la serie validada únicamente si corresponde a la selección vigente.
  function drawHistory(data,epoch) {
    historyDraw=historyDraw.catch(()=>{}).then(async ()=>{
      const plotly=await loadPlotly();
      if(epoch!==historyEpoch||!historyAllowed()||historyData!==data) return;
      const style=getComputedStyle(document.documentElement);
      const color=name=>style.getPropertyValue("--"+name).trim();
      const figure=window.NetlabHistory.figure(data,formatPanama,{
        theme:document.documentElement.dataset.theme,
        surface:color("surface"),text:color("text"),line:color("line"),
        ok:color("ok"),fault:color("fault"),unknown:color("unknown")
      });
      historyPlot.hidden=false;
      await plotly.react(historyPlot,figure.traces,figure.layout,{
        responsive:true,displaylogo:false,scrollZoom:true,
        modeBarButtonsToRemove:["lasso2d","select2d","toImage"]
      });
      if(epoch!==historyEpoch||!historyAllowed()) historyPlot.hidden=true;
    });
    return historyDraw;
  }

  // Recuperamos el intervalo solicitado y comprobamos su vigencia antes de graficarlo.
  async function updateHistory(retry=true) {
    if(!historyAllowed()||historyBusy||serverNow()>=session.warningAt) return;
    const group=historyGroup.value, span=historyWindow.value;
    if(group==="alerts")return updateAlerts(retry);
    if(!window.NetlabHistory.allowed(group,span)) return;
    const epoch=historyEpoch;
    historyBusy=true;

    historyStatus.textContent="Consultando muestras históricas…";
    try {
      const {status,data}=await debugRead("/api/v1/history/"+group+"/"+span,1048576);
      if(epoch!==historyEpoch||!historyAllowed()) return;
      if(status===401||status===403) {clearHistory();recover();return;}
      if(status===429&&retry){
        historyStatus.textContent="Consulta ocupada; reintento en dos segundos.";
        historyTimer=setTimeout(()=>{if(epoch===historyEpoch&&historyAllowed()&&!document.hidden)void queueHistory(epoch,false);},2100);
        return;
      }
      if(status===429) throw new Error("LIMITED");
      if(status!==200) throw new Error("UNAVAILABLE");
      const result=window.NetlabHistory.validate(data,group,span);
      if(result.transport!=="OK") throw new Error("UNAVAILABLE");
      historyData=result;
      const counts=window.NetlabHistory.counts(result);
      document.getElementById("history-valid").textContent=NetlabNumbers.format(counts.valid,"count");
      document.getElementById("history-null").textContent=NetlabNumbers.format(counts.missing,"count");
      document.getElementById("history-series").textContent=NetlabNumbers.format(counts.series,"count")+" / "+NetlabNumbers.format(result.series.length,"count");
      document.getElementById("history-scope").textContent=window.NetlabHistory.description(group);
      if(counts.valid) await drawHistory(result,epoch);
      else {historyPlot.hidden=true;if(window.Plotly)window.Plotly.purge(historyPlot);}
      if(epoch!==historyEpoch||!historyAllowed()) return;
      historyStatus.textContent=(counts.valid?"Intervalo consultado: ":"Sin muestras válidas: ")+
        formatPanama(new Date(result.start_epoch*1000))+" — "+formatPanama(new Date(result.end_epoch*1000));
    } catch(error) {
      if(epoch!==historyEpoch) return;
      if(error.message==="LIMITED"&&historyData){
        historyStatus.textContent="Consulta ocupada; se conserva el intervalo anterior: "+formatPanama(new Date(historyData.start_epoch*1000))+" — "+formatPanama(new Date(historyData.end_epoch*1000));
        return;
      }
      clearHistory();
      historyStatus.textContent=error.message==="LIMITED"?
        "Consulta ocupada. Intente nuevamente después de dos segundos.":
        "No fue posible obtener o representar el histórico.";
    } finally {
      if(epoch===historyEpoch) historyBusy=false;
    }
  }

  // Coordinamos consultas históricas para evitar actualizaciones concurrentes incompatibles.
  function queueHistory(epoch=historyEpoch,retry=true){
    historyRequest=historyRequest.catch(()=>{}).then(()=>{
      if(epoch===historyEpoch&&historyAllowed()&&!document.hidden)return updateHistory(retry);
    });
    return historyRequest;
  }
  // Invalidamos la consulta anterior cuando cambia la selección del intervalo o grupo.
  function historySelectionChanged(){
    clearHistory();
    const alerts=historyGroup.value==="alerts";
    document.getElementById("history-chart-content").hidden=alerts;
    document.getElementById("alerts-content").hidden=!alerts;
    historyWindow.disabled=alerts;
    historyStatus.textContent="Consultando selección…";
    const epoch=historyEpoch;
    historyTimer=setTimeout(()=>{
      void queueHistory(epoch);
    },150);
  }
  historyGroup.addEventListener("change",historySelectionChanged);
  historyWindow.addEventListener("change",historySelectionChanged);
  new MutationObserver(()=>{
    if(historyData&&historyAllowed()) drawHistory(historyData,historyEpoch).catch(()=>{
      clearHistory();historyStatus.textContent="No fue posible actualizar la apariencia del gráfico.";
    });
  }).observe(document.documentElement,{attributes:true,attributeFilter:["data-theme"]});

  // Guardamos exclusivamente preferencias visuales por pestaña, nunca identidad ni CSRF.
  const menuToggle = document.getElementById("menu-toggle");
  const navigation = document.getElementById("navigation");
  const contentPanel = document.getElementById("main");
  const presentationKey = "netlab360.presentation.v1";
  const allowedPages = links.map(link => link.getAttribute("href"));

  function scrollValue(value) {
    return Number.isFinite(value) ? Math.max(0, Math.min(1000000, Math.round(value))) : 0;
  }

  function readPresentation() {
    const clean = {collapsed: false, menu: {expanded: 0, collapsed: 0}, pages: {}};
    try {
      const saved = JSON.parse(sessionStorage.getItem(presentationKey) || "{}");
      if (!saved || typeof saved !== "object") return clean;
      clean.collapsed = saved.collapsed === true;
      for (const mode of ["expanded", "collapsed"]) {
        clean.menu[mode] = scrollValue(saved.menu?.[mode]);
      }
      for (const path of allowedPages) {
        clean.pages[path] = scrollValue(saved.pages?.[path]);
      }
    } catch {
      // La navegación sigue siendo funcional si el navegador bloquea almacenamiento.
    }
    return clean;
  }

  const presentation = readPresentation();
  let presentationReady = false;
  let contentRestore = null;

  function menuMode() {
    return presentation.collapsed ? "collapsed" : "expanded";
  }

  // Elegimos el contenedor de desplazamiento según el ancho de la presentación.
  function contentScroller() {
    return matchMedia("(min-width: 701px)").matches ? contentPanel : document.scrollingElement;
  }

  // Conservamos únicamente preferencias de navegación y desplazamiento en el navegador.
  function savePresentation() {
    if (!presentationReady || shell.hidden) return;
    if (navigation.clientHeight > 0) presentation.menu[menuMode()] = scrollValue(navigation.scrollTop);
    if (allowedPages.includes(location.pathname)) {
      presentation.pages[location.pathname] = scrollValue(contentScroller().scrollTop);
    }
    try {
      sessionStorage.setItem(presentationKey, JSON.stringify(presentation));
    } catch {
      // No dependemos del almacenamiento para autenticar ni consultar.
    }
  }

  function setMenuState() {
    shell.classList.toggle("menu-collapsed", presentation.collapsed);
    menuToggle.setAttribute("aria-expanded", String(!presentation.collapsed));
    menuToggle.setAttribute("aria-label", presentation.collapsed ? "Expandir menú" : "Contraer menú");
  }

  function restorePresentation() {
    if (presentationReady) return;
    setMenuState();
    navigation.scrollTop = presentation.menu[menuMode()];
    const desired = presentation.pages[location.pathname] || 0;
    const scroller = contentScroller();
    scroller.scrollTop = desired;
    contentRestore = {desired, initial: scroller.scrollTop};
    presentationReady = true;
  }

  // El inicio puede crecer al recibir sus metadatos. Restauramos el punto
  // guardado tras cargar solo si el usuario aún no desplazó el contenido.
  function restoreContentIfUnchanged() {
    if (!contentRestore || shell.hidden) return;
    const scroller = contentScroller();
    if (scroller.scrollTop === contentRestore.initial) {
      scroller.scrollTop = contentRestore.desired;
    }
    contentRestore = null;
  }

  menuToggle.addEventListener("click", () => {
    savePresentation();
    presentation.collapsed = !presentation.collapsed;
    setMenuState();
    navigation.scrollTop = presentation.menu[menuMode()];
    savePresentation();
  });

  navigation.addEventListener("scroll", savePresentation, {passive: true});
  contentPanel.addEventListener("scroll", savePresentation, {passive: true});
  window.addEventListener("scroll", savePresentation, {passive: true});
  window.addEventListener("pagehide", savePresentation);
  document.querySelectorAll("#navigation a, .sidebar .brand").forEach(link => {
    link.addEventListener("click", savePresentation);
  });

  // Comprobar la sesión también al volver desde la caché de navegación.
  window.addEventListener("pageshow", event => {
    if(event.persisted)recover().then(()=>{
      if(session&&(observationPage||inferencePage||aiopsPage))
        void refreshCurrent("initial");
      if(session&&location.pathname==="/copilot")
        void restoreCopilot();
    });
  });
  // Un solo temporizador de adquisición; la caducidad visual continúa sin consultas.
  const refreshControls=document.getElementById("refresh-controls");
  const refreshAuto=document.getElementById("refresh-auto");
  const refreshInterval=document.getElementById("refresh-interval");
  const observationPage=location.pathname==="/observability",manualDebug=location.pathname==="/debug";
  const preferenceKey=observationPage?refreshKey+".observation":refreshKey;
  const defaultRefresh=observationPage?"on:10":null;
  let refreshPreference=parseRefresh(defaultRefresh),refreshBusy=false,observationInitialized=false;
  try{refreshPreference=parseRefresh(localStorage.getItem(preferenceKey)||defaultRefresh);}catch{}
  const scheduler=refreshScheduler(refreshCurrent,window);
  if(observationPage)refreshInterval.querySelector('option[value="5"]').disabled=true;
  const autoPage=automaticPage(location.pathname);
  const slot=document.getElementById("refresh-slot");
  if(manualDebug)document.getElementById("debug-refresh-slot").append(refreshControls);
  slot.hidden=!autoPage;
  const refreshMenu=document.getElementById("refresh-menu");
  refreshMenu.hidden=!autoPage;
  document.getElementById("refresh-auto-label").hidden=!autoPage;
  document.getElementById("refresh-interval-label").hidden=!autoPage;
  // Conservamos un único control al desplazar el contenido.
  // La altura medida evita superponer el inspector topológico.
  const refreshBar=slot.parentElement;

  function syncRefreshBarGeometry(){
    const fullscreen=document.fullscreenElement===topologyWorkspace;

    const height=0;

    contentPanel.style.setProperty(
      "--refresh-bar-height",height+"px"
    );

    const fullscreenHeight=fullscreen
      ?Math.ceil(refreshControls.getBoundingClientRect().height):0;

    topologyWorkspace.style.setProperty(
      "--refresh-fullscreen-height",fullscreenHeight+"px"
    );
  }

  if(autoPage){
    syncRefreshBarGeometry();

    if(typeof ResizeObserver==="function"){
      const refreshGeometryObserver=new ResizeObserver(syncRefreshBarGeometry);
      refreshGeometryObserver.observe(refreshBar);
      refreshGeometryObserver.observe(refreshControls);
    }

    document.addEventListener("fullscreenchange",syncRefreshBarGeometry);
  }

  const manualLabel=manualDebug?"Ejecutar consulta":"Actualizar";
  // Determinamos si la vista admite actualización según su estado y sesión.
  function refreshAvailable(){
    return dashboardAllowed()||topologyAllowed()||networkAllowed()||historyAllowed()||debugAllowed()||aiopsAllowed();
  }
  // Sincronizamos los controles manuales y automáticos con el estado real de actualización.
  function syncRefreshControls(){
    const automatic=manualRefreshBlocked(autoPage,refreshPreference);
    refresh.hidden=automatic;
    refresh.disabled=automatic||refreshBusy||!refreshAvailable()||!session||serverNow()>=session.warningAt;
    refresh.title=automatic
      ?"Desactive la actualización automática para actualizar manualmente."
      :"";
    refresh.setAttribute("aria-busy",String(refreshBusy));
    const label=refreshBusy&&!automatic?"Consultando…":manualLabel;
    if(refresh.textContent!==label)refresh.textContent=label;
  }
  // Coordinamos las adquisiciones de la vista activa evitando solapamientos.
  async function refreshCurrent(reason="manual"){
    if(refreshBusy||!refreshAvailable()||document.hidden||serverNow()>=session.warningAt)return;
    if(reason==="auto"&&(!autoPage||!refreshPreference.auto))return;
    if(reason==="manual"&&manualRefreshBlocked(autoPage,refreshPreference))return;
    refreshBusy=true;syncRefreshControls();
    try{
      if(dashboardAllowed())await updateDashboard();
      else if(topologyAllowed())await updateTopology();
      else if(networkAllowed())await Promise.all([
        updateNetwork(),rcaView.refresh()
      ]);
      else if(aiopsAllowed())await aiopsView.refresh();
      else if(historyAllowed()){
        if(reason==="initial"||!observationInitialized){
          observationInitialized=true;
          await Promise.all([observationView.refresh(),observationView.refreshNotifications(),queueHistory()]);
        }else await observationView.refresh();
      }
      else if(debugAllowed()){
        if(!debugReady)await loadDebug();
        else if(reason!=="initial")await runDebug();
      }
    }finally{refreshBusy=false;syncRefreshControls();}
  }
  // Aplicamos la cadencia permitida y sincronizamos el programador de consultas.
  function applyRefreshPreference(){
    if(observationPage&&refreshPreference.seconds<10)refreshPreference={...refreshPreference,seconds:10};
    refreshAuto.checked=refreshPreference.auto;
    refreshInterval.value=String(refreshPreference.seconds);
    refreshInterval.disabled=!refreshPreference.auto;
    scheduler.configure({...refreshPreference,auto:autoPage&&refreshPreference.auto});
    syncRefreshControls();
  }
  // Persistimos la preferencia de cadencia, no los datos de adquisición ni credenciales.
  function saveRefreshPreference(){
    const value=refreshValue(refreshAuto.checked,Number(refreshInterval.value));
    refreshPreference=parseRefresh(value);
    try{localStorage.setItem(preferenceKey,value);}catch{}
    applyRefreshPreference();
  }
  refresh.addEventListener("click",()=>refreshCurrent("manual"));
  refreshAuto.addEventListener("change",saveRefreshPreference);
  refreshInterval.addEventListener("change",saveRefreshPreference);
  window.addEventListener("storage",event=>{
    if(event.key===preferenceKey||event.key===null){
      refreshPreference=parseRefresh(event.key===null?(observationPage?"on:10":null):event.newValue);applyRefreshPreference();
    }
  });
  document.addEventListener("visibilitychange",()=>{
    if(!document.hidden&&observationPage&&!observationInitialized)refreshCurrent("initial");
    else if(!document.hidden&&autoPage&&refreshPreference.auto)refreshCurrent("auto");
  });
  applyRefreshPreference();
  setInterval(tick, 1000);
  recover();
}
