/* Mejoras compartidas de formularios: no solicitan datos ni conservan credenciales. */
(() => {
  "use strict";
  const fields = "input,select,textarea";
  const passwordFields = new Map();
  let queued = false;
  // Restauramos el tipo antes de que los manejadores originales limpien los secretos.
  function concealPasswords() {
    for (const [input,button] of passwordFields) {
      input.type = "password";
      button.textContent = "Ver";
      button.setAttribute("aria-label","Mostrar contraseña");
      button.setAttribute("aria-pressed","false");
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
  // El botón no tiene nombre de formulario ni contiene el valor de la contraseña.
  function passwordToggle(input) {
    if (passwordFields.has(input) || input.type !== "password") return;
    const wrap = document.createElement("span"); wrap.className = "nl-password-wrap";
    const button = document.createElement("button"); button.type = "button";
    button.className = "nl-password-toggle"; button.textContent = "Ver";
    button.setAttribute("aria-label","Mostrar contraseña"); button.setAttribute("aria-pressed","false");
    input.before(wrap); wrap.append(input,button); passwordFields.set(input,button);
    // Solo alternamos la presentación; el mismo control conserva su nombre y validación.
    button.addEventListener("click", () => {
      if (input.matches(":disabled")) return;
      const reveal = input.type === "password";
      input.type = reveal ? "text" : "password";
      button.textContent = reveal ? "Ocultar" : "Ver";
      button.setAttribute("aria-label",reveal ? "Ocultar contraseña" : "Mostrar contraseña");
      button.setAttribute("aria-pressed",String(reveal));
    });
  }
  // Actualizamos también los campos creados dinámicamente y los requisitos condicionales.
  function sync() {
    queued = false;
    for (const [input] of passwordFields) if (!input.isConnected) passwordFields.delete(input);
    document.querySelectorAll(fields).forEach(field => { mark(field); if (field.type === "password") passwordToggle(field); });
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
  document.addEventListener("visibilitychange",()=>{ if(document.hidden) concealPasswords(); });
  // Observamos solo cambios relevantes para controles y obligatoriedad, sin consultar valores.
  function initialize() {
    sync();
    bindLogout();
    new MutationObserver(records => {
      if (records.some(record => record.type === "attributes" || [...record.addedNodes,...record.removedNodes].some(node => node instanceof Element && (node.matches(fields) || node.querySelector(fields))))) schedule();
    }).observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:["required","disabled"]});
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded",initialize,{once:true}); else initialize();
})();
