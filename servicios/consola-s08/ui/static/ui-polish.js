/* Presentación temporal común. Conservamos los instantes originales de API y exportaciones. */
(() => {
  "use strict";
  const clock = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/Panama", year: "numeric", month: "2-digit",
    day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit",
    hourCycle: "h12"
  });
  function parts(value) {
    if (value === null || value === undefined || typeof value === "boolean" ||
        (typeof value === "string" && !value.trim())) return null;
    const date = new Date(typeof value === "number" ? value * 1000 : value);
    if (!Number.isFinite(date.getTime())) return null;
    const p = Object.fromEntries(clock.formatToParts(date)
      .filter(part => part.type !== "literal").map(part => [part.type, part.value]));
    return {date:p.day + "/" + p.month + "/" + p.year,
      time:p.hour + ":" + p.minute + ":" + p.second + " " + p.dayPeriod};
  }
  // Presentamos fecha y hora válidas sin fabricar valores ausentes.
  function format(value) {
    const p = parts(value);
    return p ? p.date + " · " + p.time : "No disponible";
  }
  // Incluimos la fecha en las etiquetas cuando las observaciones abarcan varios días.
  function ticks(values) {
    const rows = values.map(parts);
    const multiDay = new Set(rows.filter(Boolean).map(p=>p.date)).size > 1;
    return rows.map(p=>p ? (multiDay ? p.date + " · " : "") + p.time : "No disponible");
  }
  // En gráficas dividimos la fecha y la hora en dos líneas para evitar recortar etiquetas.
  function plotTicks(values) {
    return values.map(value=>{const p=parts(value);return p?p.date+"<br>"+p.time:"No disponible";});
  }
  globalThis.NetlabTime = Object.freeze({format, ticks, plotTicks});
})();

/* Mejoras compartidas de formularios: no solicitan datos ni conservan credenciales. */
(() => {
  "use strict";
  if (typeof document === "undefined") return;
  const fields = "input,select,textarea";
  const passwordFields = new Map();
  let queued = false;
  // Dibujamos ambos estados con SVG local; el botón no conserva el secreto.
  function eyeIcon(button, reveal) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns,"svg");
    for (const [k,v] of Object.entries({viewBox:"0 0 24 24",width:"20",height:"20",fill:"none",stroke:"currentColor","stroke-width":"1.8","stroke-linecap":"round","stroke-linejoin":"round","aria-hidden":"true",focusable:"false"})) svg.setAttribute(k,v);
    const path = document.createElementNS(ns,"path");
    path.setAttribute("d",reveal ? "M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7z" : "M3 3l18 18M10.6 5.1A11 11 0 0 1 12 5c6.4 0 10 7 10 7a15 15 0 0 1-3 3.7M6.2 6.2C3.5 8.4 2 12 2 12s3.6 7 10 7a10 10 0 0 0 5.1-1.4");
    svg.append(path);
    if (reveal) {
      const pupil = document.createElementNS(ns,"circle");
      pupil.setAttribute("cx","12"); pupil.setAttribute("cy","12"); pupil.setAttribute("r","3"); svg.append(pupil);
    }
    button.replaceChildren(svg);
  }
  // El estado visible es transitorio; no hacemos toggle persistente al hacer clic.
  function setPasswordVisible(input, button, reveal) {
    const visible = Boolean(reveal && !input.matches(":disabled") && !button.disabled && !document.hidden);
    input.type = visible ? "text" : "password";
    button.setAttribute("aria-pressed",String(visible));
    eyeIcon(button,visible);
  }
  // Restauramos el tipo antes de que los manejadores originales limpien los secretos.
  const passwordHides = new WeakMap();
  function concealPasswords() {
    for (const [input,button] of passwordFields) {
      const hide = passwordHides.get(input);
      if (hide) hide();
      else if (input.type !== "password") setPasswordVisible(input,button,false);
    }
  }
  // Asociamos la marca a la etiqueta real del campo, no a un contenedor vecino.
  function labelFor(field) {
    let label = field.labels?.[0];
    if (!label && field.required && field.id && field.hasAttribute("aria-label")) {
      label = document.createElement("label");
      label.htmlFor = field.id;
      label.className = "nl-required-label";
      label.textContent = field.getAttribute("aria-label");
      field.before(label);
    }
    return label;
  }
  // Colocamos el asterisco junto al texto y lo sincronizamos con required y disabled.
  function mark(field) {
    const label = labelFor(field);
    if (!label) return;
    let marker = label.querySelector(".nl-required");
    const required = field.required && !field.matches(":disabled");
    if (!marker && required) {
      marker = document.createElement("span");
      marker.className = "nl-required";
      marker.setAttribute("aria-hidden","true");
      marker.textContent = "*";
      const text = [...label.childNodes].find(node => node.nodeType === Node.TEXT_NODE && node.textContent.trim());
      if (text) {
        const title = document.createElement("span"); title.className = "nl-field-title";
        text.before(title); title.append(text,marker);
      } else {
        const title = label.querySelector(":scope > span:not(.nl-password-wrap)");
        if (title) title.append(marker); else label.prepend(marker);
      }
    }
    if (marker && marker.hidden === required) marker.hidden = !required;
  }
  // El control no tiene nombre de formulario ni permite dejar visible el secreto al soltar.
  function passwordToggle(input) {
    if (passwordFields.has(input) || input.type !== "password") return;
    const wrap = document.createElement("span"); wrap.className = "nl-password-wrap";
    const button = document.createElement("button"); button.type = "button";
    button.className = "nl-password-toggle";
    button.setAttribute("aria-label","Mantener presionado para mostrar contraseña");
    button.title = "Mantener presionado para mostrar contraseña";
    input.before(wrap); wrap.append(input,button); passwordFields.set(input,button);
    setPasswordVisible(input,button,false);
    let pointer = null, key = null;
    const hide = () => {
      pointer = null; key = null;
      if (input.type !== "password" || button.getAttribute("aria-pressed") !== "false") setPasswordVisible(input,button,false);
    };
    passwordHides.set(input,hide);
    // Capturamos el puntero y ocultamos también al salir físicamente de los límites del icono.
    button.addEventListener("pointerdown",event=>{
      if (event.button !== 0 || !event.isPrimary || pointer !== null || key !== null || input.matches(":disabled")) return;
      concealPasswords(); pointer=event.pointerId; event.preventDefault();
      try { button.setPointerCapture(pointer); } catch { hide(); return; }
      setPasswordVisible(input,button,true);
    });
    button.addEventListener("pointermove",event=>{
      if (pointer !== event.pointerId) return;
      const rect=button.getBoundingClientRect();
      if (event.clientX<rect.left || event.clientX>rect.right || event.clientY<rect.top || event.clientY>rect.bottom) hide();
    });
    for (const event of ["pointerup","pointercancel","lostpointercapture","pointerleave","blur"]) button.addEventListener(event,hide);
    // Espacio y Enter mantienen la misma semántica para acceso por teclado.
    button.addEventListener("keydown",event=>{
      if (event.key !== " " && event.key !== "Enter") return;
      event.preventDefault();
      if (event.repeat || pointer !== null || key !== null) return;
      concealPasswords(); key=event.key; setPasswordVisible(input,button,true);
    });
    button.addEventListener("keyup",event=>{
      if (event.key !== " " && event.key !== "Enter") return;
      event.preventDefault(); hide();
    });
    button.addEventListener("click",event=>{ event.preventDefault(); hide(); });
    button.addEventListener("contextmenu",event=>{ event.preventDefault(); hide(); });
  }
  // Explicamos restricciones nativas con mensajes propios; nunca copiamos valores ni sustituimos la autorización del servidor.
  const validationErrors = new Map();
  let validationId = 0, firstInvalid = null;
  function fieldPolicyMessage(field) {
    const v=field.validity, label=field.name;
    if(v.valid) return "";
    if(v.valueMissing) return field.type==="checkbox"?"Marque esta opción para continuar.":"Complete este campo obligatorio.";
    if(v.badInput) return "Ingrese un número válido.";
    if(v.typeMismatch) return field.type==="email"?"Ingrese un correo electrónico válido, por ejemplo usuario@ejemplo.com.":"Ingrese una dirección URL válida.";
    if(v.patternMismatch){
      if(["username","new_username"].includes(label)) return "Use de 3 a 32 caracteres: comience con una letra minúscula; solo se permiten letras minúsculas, números, guiones y guiones bajos, sin espacios ni acentos.";
      if(field.pattern==="[0-9]{6}") return "Ingrese exactamente 6 dígitos del autenticador, sin espacios.";
      if(field.pattern==="[0-9a-f]{32}") return "Ingrese el código de recuperación de 32 caracteres hexadecimales en minúscula, sin espacios.";
      return field.dataset.policyMessage||field.title||"Utilice el formato indicado para este campo.";
    }
    if(v.tooShort) return `Ingrese al menos ${field.minLength} caracteres.`;
    if(v.tooLong) return `Ingrese como máximo ${field.maxLength} caracteres.`;
    if(v.rangeUnderflow) return `El valor mínimo permitido es ${field.min}.`;
    if(v.rangeOverflow) return `El valor máximo permitido es ${field.max}.`;
    if(v.stepMismatch) return field.step==="1"?"Ingrese un número entero dentro del intervalo permitido.":`Utilice incrementos de ${field.step||1}.`;
    if(v.customError) return field.validationMessage;
    return "Revise los requisitos de este campo.";
  }
  // Preservamos las descripciones de accesibilidad preexistentes y retiramos solo los atributos propios.
  function clearFieldError(field){
    const old=validationErrors.get(field);if(!old)return;
    const ids=(field.getAttribute("aria-describedby")||"").split(/\s+/).filter(x=>x&&x!==old.node.id);
    if(ids.length)field.setAttribute("aria-describedby",ids.join(" "));else field.removeAttribute("aria-describedby");
    if(field.getAttribute("aria-invalid")==="true"){
      if(old.invalid===null)field.removeAttribute("aria-invalid");else field.setAttribute("aria-invalid",old.invalid);
    }
    old.node.remove();validationErrors.delete(field);
  }
  function showFieldError(field){
    const message=fieldPolicyMessage(field);if(!message){clearFieldError(field);return;}
    let entry=validationErrors.get(field);
    if(!entry){
      const node=document.createElement("span");node.className="nl-field-error";node.id=`nl-validation-${++validationId}`;node.setAttribute("role","alert");
      entry={node,invalid:field.getAttribute("aria-invalid")};validationErrors.set(field,entry);
      const host=labelFor(field)||field.parentElement;host.append(node);
      const ids=(field.getAttribute("aria-describedby")||"").split(/\s+/).filter(Boolean);ids.push(node.id);field.setAttribute("aria-describedby",ids.join(" "));
    }
    field.setAttribute("aria-invalid","true");if(entry.node.textContent!==message)entry.node.textContent=message;
  }
  document.addEventListener("invalid",event=>{
    const field=event.target;if(!field.matches?.(fields))return;
    event.preventDefault();showFieldError(field);
    if(!firstInvalid){firstInvalid=field;queueMicrotask(()=>{const target=firstInvalid;firstInvalid=null;if(target?.isConnected&&target.willValidate&&!target.validity.valid)target.focus();});}
  },true);
  for(const type of ["input","change"])document.addEventListener(type,event=>{
    const field=event.target;if(!validationErrors.has(field))return;
    if(field.validity.valid)clearFieldError(field);else showFieldError(field);
  },true);
  document.addEventListener("reset",event=>{for(const field of [...validationErrors.keys()])if(field.form===event.target)clearFieldError(field);},true);
  document.addEventListener("submit",event=>{for(const field of [...validationErrors.keys()])if(field.form===event.target)clearFieldError(field);},true);
  // Actualizamos también los campos creados dinámicamente y los requisitos condicionales.
  function sync() {
    queued = false;
    for (const field of [...validationErrors.keys()]) { if (!field.isConnected || !field.willValidate || field.validity.valid) clearFieldError(field); else showFieldError(field); }
    for (const [input] of passwordFields) if (!input.isConnected) passwordFields.delete(input);
    document.querySelectorAll(fields).forEach(field => {
      mark(field); if (field.type === "password") passwordToggle(field);
      const button=passwordFields.get(field);
      if (button && field.matches(":disabled")) passwordHides.get(field)?.();
    });
  }
  // Las mutaciones propias de las marcas no disparan un bucle de reconstrucción.
  function schedule() {
    if (!queued) { queued = true; requestAnimationFrame(sync); }
  }
  // Aislamos la confirmación de cierre: cancelar nunca ejecuta el callback de sesión.
  let pendingLogout = null;
  function cancelLogout() {
    pendingLogout = null;
    const dialog = document.getElementById("logout-confirm-dialog");
    if (dialog?.open) dialog.close();
  }
  // Abrimos solo si no existe otra operación modal, y dejamos el foco inicial en Cancelar.
  function confirmLogout(callback) {
    const dialog = document.getElementById("logout-confirm-dialog");
    if (!dialog || dialog.open || document.querySelector("dialog[open]")) return;
    if (typeof callback !== "function") return;
    pendingLogout = callback;
    concealPasswords();
    dialog.showModal();
    document.getElementById("logout-confirm-cancel").focus();
  }
  // Los controles del diálogo no tienen acceso a credenciales ni realizan solicitudes HTTP.
  function bindLogout() {
    const dialog = document.getElementById("logout-confirm-dialog");
    if (!dialog) return;
    for (const id of ["logout-confirm-cancel","logout-confirm-close"]) {
      document.getElementById(id).addEventListener("click",cancelLogout);
    }
    dialog.addEventListener("cancel",event=>{ event.preventDefault(); cancelLogout(); });
    document.getElementById("logout-confirm-accept").addEventListener("click",()=>{
      const callback = pendingLogout;
      cancelLogout();
      if (callback) callback();
    });
    window.addEventListener("pagehide",cancelLogout);
  }
  window.NETLAB360Forms = Object.freeze({concealPasswords,confirmLogout,cancelLogout});
  document.addEventListener("submit",concealPasswords,true);
  document.addEventListener("reset",concealPasswords,true);
  window.addEventListener("pagehide",concealPasswords);
  window.addEventListener("blur",concealPasswords);
  document.addEventListener("pointerup",concealPasswords,true);
  document.addEventListener("pointercancel",concealPasswords,true);
  document.addEventListener("visibilitychange",()=>{ if(document.hidden) concealPasswords(); });
  // Observamos solo cambios relevantes para controles y obligatoriedad, sin consultar valores.
  function initialize() {
    sync();
    bindLogout();
    new MutationObserver(records => {
      if (records.some(record => record.type === "attributes" || [...record.addedNodes,...record.removedNodes].some(node => node instanceof Element && (node.matches(fields) || node.querySelector(fields))))) schedule();
    }).observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:["required","disabled","pattern","min","max","step","minlength","maxlength","type"]});
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded",initialize,{once:true}); else initialize();
})();
