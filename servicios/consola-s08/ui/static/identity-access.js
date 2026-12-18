/* Interfaz de identidad: solicitudes locales, estado efímero y contenido sin HTML dinámico. */
"use strict";
const byId = id => document.getElementById(id);
const panels = ["login", "verify", "enroll", "password", "recovery", "profile", "mfa", "history", "codes", "accounts", "global-audit", "notification-log"];
const prefix = "/api/v1/identity";
let session = null;
let busy = false;
let expiryTimer = null;
let verifyTimer = null;
let recoveryCodes = [];
let serverAnchor = 0;
let monotonicAnchor = 0;
let lastActivity = 0;
let activityPending = false;
let noticeTimer = null;
let auditTimer = null, auditDirty = false, auditRefreshing = false;
let globalBefore = null, globalEpoch = 0;
const notice = (message, error = false, temporary = false) => {
  const element = byId("notice");
  if (noticeTimer !== null) clearTimeout(noticeTimer);
  element.textContent = message;
  element.dataset.error = String(error);
  element.hidden = !message;
  noticeTimer = temporary && !error ? setTimeout(() => {
    element.textContent = ""; element.hidden = true; noticeTimer = null;
  }, 6000) : null;
};

// Presentamos solamente las secciones de seguridad autorizadas y el retorno permitido.
function identityNavigation(names) {
  const full = names.includes("profile");
  document.body.dataset.accessLayout = full ? "full" : "restricted";
  const nav = byId("identity-nav"), toggle = byId("identity-menu-toggle");
  const local = byId("identity-section-links");
  const summary = byId("session-summary"), intro = document.querySelector(".identity-intro");
  nav.hidden = !full; toggle.hidden = !full;
  local.replaceChildren();
  const canReturn = full && allowedConsoleReturn();
  byId("return-console-header").hidden = !canReturn;
  const logout = byId("logout");
  // Un único conjunto de controles en cabecera para las sesiones completas.
  const headerLogout = full && session?.scope === "FULL";
  const switchUser = byId("switch-user");
  logout.classList.toggle("header-icon",headerLogout);
  switchUser.classList.toggle("header-icon",headerLogout);
  if (!full) {
    switchUser.hidden=true; summary.append(logout); intro.insertBefore(summary,nav);
    globalThis.NetlabHeaderIdentity.paint(byId("identity-active-user"),null); return;
  }
  byId("appearance-menu").after(switchUser,logout);
  switchUser.hidden=!canSwitchAccount();
  document.querySelector(".identity-content").prepend(summary);
  // Cada enlace corresponde a un panel autorizado; el menú no altera los permisos del servidor.
  for (const item of byId("identity-sections-template").content.children) {
    if (!names.includes(item.dataset.panel)) continue;
    const link=item.cloneNode(true);
    link.addEventListener("click",()=>{
      local.querySelectorAll("a").forEach(a=>{a.classList.remove("current");a.removeAttribute("aria-current");});
      link.classList.add("current"); link.setAttribute("aria-current","location");
      if(item.dataset.panel==="notification-log")void refreshNotificationLog(true);
    });
    local.append(link);
  }
  updateIdentityMenu();
}
// El retorno no se ofrece a ADMIN ni a sesiones restringidas; la ruta se comprueba nuevamente en el servidor.
function allowedConsoleReturn() {
  const allowed = new Set((document.documentElement.dataset.allowedPages || "").split(" "));
  return session?.scope === "FULL" && session.role !== "ADMIN" && allowed.has("/home");
}
function returnToConsole() {
  if (allowedConsoleReturn()) location.assign("/home");
}
byId("return-console-header").addEventListener("click", returnToConsole);
// Conservamos el estado visual durante la página; ningún dato de identidad se guarda en el navegador.
let identityCollapsed = matchMedia("(max-width: 800px)").matches;
function updateIdentityMenu() {
  document.body.classList.toggle("identity-menu-collapsed",identityCollapsed);
  const toggle=byId("identity-menu-toggle");
  toggle.setAttribute("aria-expanded",String(!identityCollapsed));
  toggle.setAttribute("aria-label",identityCollapsed ? "Expandir menú" : "Contraer menú");
  toggle.title=identityCollapsed ? "Expandir menú" : "Contraer menú";
}
byId("identity-menu-toggle").addEventListener("click",()=>{identityCollapsed=!identityCollapsed;updateIdentityMenu();});

// Sincronizamos la navegación con los paneles autorizados.
function show(...names) {
  // Los estados restringidos nunca muestran las funciones de perfil completo.
  window.NETLAB360Forms.concealPasswords();
  for (const name of panels) byId(name + "-panel").hidden = !names.includes(name);
  identityNavigation(names);
  syncSwitchDialogs(names);
}
// Eliminamos los valores sensibles al abandonar el documento.
function clearSecrets() {
  stopVerification();
  window.NETLAB360Forms.concealPasswords();
  // No conservamos contraseñas, TOTP ni códigos de recuperación al abandonar la vista.
  document.querySelectorAll('input[type="password"],input[autocomplete="one-time-code"]').forEach(input => { input.value = ""; });
  for (const id of ["enroll-qr", "rotate-qr"]) { byId(id).removeAttribute("src"); byId(id).hidden = true; }
  byId("recovery-codes").textContent = "";
  recoveryCodes = [];
  clearAccountSecret();
  clearAccountConfirmation();
  closeIdlePolicy();
  closeUsernameChange();byId("username-change-controls").hidden=true;
  globalThis.NetlabHeaderIdentity.paint(byId("identity-active-user"),null);
}
// Aceptamos solo la representación Base64 acotada del PNG local.
function qr(id, data) {
  if (typeof data !== "string" || data.length > 200000 || !/^[A-Za-z0-9+/]+={0,2}$/.test(data)) throw new Error("QR_INVALIDO");
  byId(id).src = "data:image/png;base64," + data;
  byId(id).hidden = false;
}
// Centralizamos el transporte HTTP de identidad y los encabezados CSRF.
async function request(path, method = "GET", data, extra = {}) {
  // Las rutas son relativas y fijas; el token de sesión permanece en la cookie HttpOnly.
  const headers = {...extra};
  if (session && method !== "GET") headers["X-CSRF-Token"] = session.csrf_token;
  const options = {method, headers, credentials:"same-origin", cache:"no-store", redirect:"error", signal:AbortSignal.timeout(20000)};
  if (data instanceof Blob) { headers["Content-Type"] = data.type; options.body = data; }
  else if (data !== undefined) { headers["Content-Type"] = "application/json"; options.body = JSON.stringify(data); }
  // Las consultas de auditoría no renuevan la sesión.
  if (session?.scope === "FULL" && method !== "GET" && !["/resume","/activity","/continue","/logout"].includes(path)) auditDirty = true;
  const response = await fetch(prefix + path, options);
  if (!response.ok) { const error = new Error("SOLICITUD_RECHAZADA"); error.status = response.status; error.path = path; throw error; }
  return response.json();
}
// Traducimos estados HTTP sin mostrar cuerpos de error ni credenciales.
function errorMessage(error) {
  const messages = {400:"Datos no válidos o política de contraseña incumplida.",401:"Credenciales incorrectas, código no válido o sesión vencida.",403:"Operación no permitida. Compruebe la contraseña y espere un código nuevo.",413:"Archivo demasiado grande.",429:"Límite de intentos alcanzado. Espere un minuto."};
  const reauth = error.status === 403 && /^\/(accounts(?:\/|$)|password$|mfa\/)/.test(error.path || "");
  notice(reauth ? "Operación rechazada. Compruebe su contraseña. Si el código MFA ya se utilizó o venció, espere un código nuevo antes de reintentar." : messages[error.status] || "No se pudo confirmar la operación. Intente nuevamente.", true);
}
// Bloqueamos solicitudes simultáneas y limpiamos credenciales al finalizar.
async function perform(operation) {
  // Una solicitud a la vez evita consumir dos veces un código y duplicar escrituras.
  if (busy) return;
  busy = true;
  const controls = [...document.querySelectorAll("button")].filter(button => !button.disabled);
  controls.forEach(button => { button.disabled = true; });
  try { await operation(); }
  catch (error) { if (error.status === 401 && session) loginAgain("La sesión ha vencido."); else errorMessage(error); }
  finally {
    window.NETLAB360Forms.concealPasswords();
    controls.forEach(button => { button.disabled = false; });
    document.querySelectorAll('input[type="password"],input[autocomplete="one-time-code"]').forEach(input => { input.value = ""; });
    busy = false;
    if (auditDirty) { auditDirty = false; void refreshSecurityAudit(); }
  }
}
// Leemos el formulario únicamente durante una acción del titular.
function values(form) { return Object.fromEntries(new FormData(form).entries()); }
// Interceptamos el envío nativo para no incluir credenciales en navegación.
function submit(id, handler) {
  byId(id).addEventListener("submit", event => {
    event.preventDefault();
    const data = values(event.currentTarget);
    void perform(() => handler(data));
  });
}
// Asociamos los botones a operaciones explícitas.
function action(id, handler) { byId(id).addEventListener("click", () => void perform(handler)); }
// El indicador de navegación no contiene identidad, credenciales ni autorización.
const switching = location.pathname === "/login" && new URLSearchParams(location.search).get("switch") === "1";
const credentialsDialog = byId("switch-credentials-dialog"), verifyDialog = byId("switch-verify-dialog");
function syncSwitchDialogs(names) {
  if (!switching) return;
  const login = names.includes("login"), verify = names.includes("verify");
  const content = document.querySelector(".identity-content");
  const active = login ? credentialsDialog : verify ? verifyDialog : null;
  for (const d of [credentialsDialog, verifyDialog]) if (d !== active && d.open) d.close();
  if (!active) {
    content.prepend(byId("notice")); content.append(byId("login-panel"), byId("verify-panel"));
    return;
  }
  byId("signin-heading").textContent = "Cambiar usuario";
  byId("open-enroll").hidden = true;
  const slot = byId(login ? "switch-credentials-slot" : "switch-verify-slot");
  slot.append(byId("notice"), byId(login ? "login-panel" : "verify-panel"));
  if (!active.open) active.showModal();
}
byId("switch-cancel").addEventListener("click", () => {
  if (busy) return;
  clearSecrets(); location.replace("/login");
});
credentialsDialog.addEventListener("cancel", event => {
  event.preventDefault(); if (!busy) byId("switch-cancel").click();
});
verifyDialog.addEventListener("cancel", event => {
  event.preventDefault(); if (!busy) byId("cancel-verify").click();
});
// El cambio de cuenta destruye la sesión anterior y nunca concede un rol nuevo.
function canSwitchAccount() {
  return session?.scope==="FULL" && ["MASTER","ADMIN","OPERATOR","SUPPORT","AUDITOR","VIEWER"].includes(session.role) &&
    (!["MASTER","ADMIN"].includes(session.role)||session.mfa_verified===true);
}
action("switch-user", async () => {
  if (!canSwitchAccount() || !window.confirm("¿Cambiar usuario? Se cerrará la sesión actual y deberá autenticarse nuevamente.")) return;
  const result = await request("/logout", "POST");
  if (result.logged_out !== true) throw new Error("LOGOUT_NOT_CONFIRMED");
  clearSecrets(); session = null; stopSecurityAudit(); clearSecurityNotifications();
  if (expiryTimer !== null) clearInterval(expiryTimer);
  location.replace("/login?switch=1");
});
// Destruimos el contexto cliente antes de volver a solicitar credenciales.
function loginAgain(message) {
  window.NETLAB360Forms.cancelLogout();
  if (byId("identity-idle-dialog").open) byId("identity-idle-dialog").close();
  clearSecrets(); session = null; stopSecurityAudit(); clearSecurityNotifications();
  if (expiryTimer !== null) clearInterval(expiryTimer);
  if (location.pathname !== "/login") { location.replace("/login"); return; }
  byId("session-summary").hidden = true;
  show("login"); notice(message);
}
// Entregamos los códigos una sola vez y sin persistencia local.
function deliverCodes(data) {
  // La única copia en el cliente vive en memoria hasta que el titular confirme su resguardo.
  clearSecrets(); session = null; stopSecurityAudit(); clearSecurityNotifications();
  if (expiryTimer !== null) clearInterval(expiryTimer);
  byId("session-summary").hidden = true;
  if (!Array.isArray(data.recovery_codes) || data.recovery_codes.length === 0) throw new Error("CODIGOS_INVALIDOS");
  recoveryCodes = data.recovery_codes.slice();
  byId("recovery-codes").textContent = recoveryCodes.join("\n");
  show("codes"); notice("Autenticador confirmado. Guarde sus códigos antes de continuar.");
}
// Anclamos el reloj de sesión al tiempo informado por el servidor.
function setClock(grant) {
  // Usamos el reloj monotónico del cliente anclado al servidor; no dependemos de su hora de pared.
  serverAnchor = grant.server_now;
  monotonicAnchor = performance.now();
}
// Avisamos del vencimiento sin renovarlo por el mero transcurso del tiempo.
function timing() {
  if (!securityAllowed()&&!securityBell.hidden)clearSecurityNotifications();
  if (!session) return;
  const remaining = Math.max(0, session.expires_at - Math.floor(serverAnchor + (performance.now()-monotonicAnchor)/1000));
  const full = session.scope === "FULL";
  const dialog = byId("identity-idle-dialog");
  globalThis.NetlabIdleWarning.paint(dialog,remaining,full && remaining <= session.expires_at-session.warning_at);
  byId("session-expiry").hidden = full;
  byId("session-expiry").textContent = full ? "" : "Vence en " + Math.floor(remaining/60) + " min " + (remaining%60) + " s";
  if (remaining === 0) {
    byId("identity-idle-countdown").textContent="00:00";
    if (!busy && !activityPending) void syncIdentityDeadline(true);
    return;
  }
  const warning = full && remaining <= session.expires_at - session.warning_at;
  if (warning) {
    byId("identity-idle-countdown").textContent = String(Math.floor(remaining/60)).padStart(2,"0") + ":" + String(remaining%60).padStart(2,"0");
    const absolute = session.expires_at >= session.absolute_expires_at;
    byId("identity-idle-description").textContent = absolute ? "Se alcanzará el límite máximo. Vuelva a autenticarse al finalizar." : "Detectamos inactividad. Confirme que desea continuar antes de que venza la sesión.";
    byId("continue-session").disabled = busy || absolute;
    byId("identity-idle-logout").disabled = busy;
    if (!dialog.open && !busy) {
      window.NETLAB360Forms.cancelLogout();
      byId("identity-idle-notice").textContent = "";
      dialog.showModal();
    }
  } else if (dialog.open) dialog.close();
}
// Proyectamos fechas de seguridad en Panamá, con día/mes/año y hora de 12 horas.
function dateText(value) {
  return globalThis.NetlabTime.format(value);
}
function auditEventLabel(item){
  const label=eventLabels[item.event]||"Evento de seguridad";
  return item.event==="SESSION_IDLE_POLICY_CHANGED"&&Number.isInteger(item.previous_idle_seconds)&&Number.isInteger(item.idle_seconds)?label+" ("+item.previous_idle_seconds/60+" → "+item.idle_seconds/60+" min)":label;
}
const eventLabels = Object.freeze({LOGIN_ACCEPTED:"Inicio de sesión", LOGIN_FAILED:"Acceso fallido", SESSION_LOGOUT:"Cierre de sesión", LOGIN_RECOVERY_RESTRICTED:"Acceso de recuperación", PASSWORD_CHANGED:"Contraseña modificada", PASSWORD_RESET:"Contraseña restablecida", PASSWORD_RESET_RANDOM:"Contraseña aleatoria restablecida", PASSWORD_RESET_EXCEPTION:"Excepción de contraseña", PROFILE_NAME_UPDATED:"Nombre modificado", PROFILE_EMAIL_UPDATED:"Correo modificado", PROFILE_THEME_UPDATED:"Tema modificado", PROFILE_PHOTO_UPDATED:"Fotografía actualizada", PROFILE_PHOTO_REMOVED:"Fotografía eliminada", MFA_ROTATION_STARTED:"Renovación iniciada", MFA_ROTATION_CONFIRMED:"MFA renovado", MFA_ROTATION_FAILED:"Renovación rechazada", MFA_ROTATION_CANCELLED:"Renovación cancelada", MFA_SUPERVISED_STARTED:"Recuperación supervisada iniciada", MFA_SUPERVISED_FAILED:"Recuperación supervisada rechazada", MFA_SUPERVISED_CONFIRMED:"Recuperación supervisada confirmada", MFA_SUPERVISED_CANCELLED:"Recuperación supervisada cancelada", MFA_CONFIRMED:"MFA confirmado", MFA_ENROLL_PENDING:"Enrolamiento pendiente", MASTER_MFA_CONFIRMED:"MFA maestro confirmado", SESSIONS_REVOKED:"Sesiones revocadas", SESSION_IDLE_POLICY_CHANGED:"Política de inactividad modificada", ACCOUNT_ROLE_CHANGED:"Rol modificado", ACCOUNT_USERNAME_CHANGED:"Usuario modificado", ACCOUNT_DISABLED:"Cuenta deshabilitada", ACCOUNT_ARCHIVED:"Cuenta archivada", ACCOUNT_ENABLED:"Cuenta habilitada", REAUTH_FAILED:"Reautenticación rechazada", ACCOUNT_CREATED:"Cuenta creada", ACCOUNT_CREATED_RANDOM:"Cuenta creada con contraseña aleatoria", ACCOUNT_CREATED_MANUAL:"Cuenta creada con contraseña manual"});
// Proyectamos solo el historial autorizado del titular.
async function audit() {
  const owner = session;
  const events = await request("/audit");
  if (!owner || owner !== session) return;
  const target = byId("audit-rows"), region = target.closest(".identity-table-scroll");
  const scroll = region?.scrollTop || 0;
  target.replaceChildren();
  // Los eventos y los identificadores se representan como texto, nunca como marcado.
  for (const item of events) {
    const row = document.createElement("tr");
    for (const value of [dateText(item.observed_at_utc), auditEventLabel(item), item.actor, item.target]) {
      const cell = document.createElement("td"); cell.textContent = value; row.append(cell);
    }
    target.append(row);
  }
  if (!events.length) { const row = target.insertRow(); const cell = row.insertCell(); cell.colSpan = 4; cell.textContent = "Sin eventos disponibles."; }
  if (region) region.scrollTop = scroll;
  const rows = await request("/sessions");
  if (owner !== session) return;
  byId("session-detail").textContent = rows.length ? "Inicio: " + dateText(rows[0].created_at) + " · MFA: " + (rows[0].mfa_verified ? "Verificado" : "No configurado") : "Sin sesiones disponibles.";
}
// La disponibilidad proviene del servidor; ni el botón ni la URL activan el cambio.
async function refreshUsernameChange(owner) {
  const controls=byId("username-change-controls");controls.hidden=true;
  if(!owner||owner!==session||owner.scope!=="FULL")return;
  try {
    const result=await request("/username-change");
    if(owner===session&&owner.scope==="FULL")controls.hidden=result.available!==true;
  } catch(error) {
    if(owner===session)controls.hidden=true;
  }
}
function closeUsernameChange(restoreFocus=false) {
  const dialog=byId("username-change-dialog"), open=dialog.open;
  byId("username-change-form").reset();
  const message=byId("username-change-error");message.textContent="";message.hidden=true;
  if(open)dialog.close();
  if(open&&restoreFocus&&!byId("username-change-controls").hidden)byId("username-change-open").focus();
}
// Reutilizamos la sesión completa y nunca aceptamos un usuario objetivo proporcionado por el formulario.
byId("username-change-open").addEventListener("click",()=>{
  if(busy||session?.scope!=="FULL"||byId("username-change-controls").hidden||document.querySelector("dialog[open]"))return;
  closeUsernameChange();
  const form=byId("username-change-form");
  form.elements.new_username.value="";
  byId("username-change-factor").hidden=!session.mfa_verified;
  form.elements.code.required=session.mfa_verified===true;
  byId("username-change-dialog").showModal();
});
for(const id of ["username-change-close","username-change-cancel"]){
  byId(id).addEventListener("click",()=>{if(!busy)closeUsernameChange(true);});
}
byId("username-change-dialog").addEventListener("cancel",event=>{event.preventDefault();if(!busy)closeUsernameChange(true);});
submit("username-change-form",async data=>{
  const owner=session, message=byId("username-change-error");
  if(!owner||owner.scope!=="FULL"||!byId("username-change-dialog").open||byId("username-change-controls").hidden)return;
  message.hidden=true;message.textContent="";
  try {
    const result=await request("/username-change","POST",{new_username:data.new_username,password:data.password,code:owner.mfa_verified?data.code:null});
    if(result.changed!==true||result.reauthentication_required!==true)throw new Error("CAMBIO_NO_CONFIRMADO");
    closeUsernameChange();loginAgain("Usuario modificado. Inicie sesión con su nuevo nombre.");
  } catch(error) {
    if(error.status===401)throw error;
    if(owner!==session)return;
    message.textContent=error.status===429?"Espere un minuto antes de reintentar.":"No se confirmó el cambio. El nombre debe cumplir la política y estar disponible para esta cuenta; verifique su contraseña y, si corresponde, utilice un código MFA nuevo. Si hubo un error de conexión, compruebe su sesión antes de reintentar.";
    message.hidden=false;
  }
});

// Cargamos los atributos propios y la fotografía desde la sesión vigente.
async function profile(savedTheme = false) {
  const owner = session;
  const data = await request("/profile");
  if (!owner || owner !== session || data.username !== owner.username || data.role !== owner.role) return;
  globalThis.NetlabHeaderIdentity.paint(byId("identity-active-user"),owner,data.display_name);
  byId("profile-user").textContent = data.username;
  byId("profile-role").textContent = data.role;
  const form = byId("profile");
  form.elements.display_name.value = data.display_name;
  form.elements.email.value = data.email;
  form.elements.theme.value = data.theme;
  globalThis.NetlabAppearance.useProfileTheme(data.theme, savedTheme);
  const photo = byId("photo"); photo.removeAttribute("src");
  photo.hidden = !data.has_photo; byId("no-photo").hidden = data.has_photo;
  if (data.has_photo) photo.src = prefix + "/photo";
  void refreshUsernameChange(owner);
}
// Mostramos vistas según el alcance comprobado por la API.
async function render(grant) {
  // El alcance se determina en el servidor; una sesión temporal no lee perfil ni auditoría.
  clearSecurityNotifications();
  clearNotificationLog();
  closeUsernameChange();byId("username-change-controls").hidden=true;
  session = grant; setClock(grant); lastActivity = performance.now();
  securityBell.hidden=!securityAllowed();
  byId("session-summary").hidden = false;
  byId("session-user").textContent = grant.username + " · " + grant.role;
  byId("session-scope").textContent = grant.scope === "FULL" ? "Sesión completa" : "Sesión restringida";
  if (expiryTimer !== null) clearInterval(expiryTimer);
  expiryTimer = setInterval(timing, 1000); timing();
  if (grant.scope === "PASSWORD_CHANGE_REQUIRED") {
    byId("password-heading").textContent = "Cambio obligatorio de contraseña";
    show("password"); notice("Establezca su contraseña definitiva para continuar.");
  } else if (grant.scope === "RECOVERY_REQUIRED") {
    show("recovery"); notice("Recuperación supervisada requerida.");
  } else if (grant.scope === "FULL") {
    byId("password-heading").textContent = "Cambiar contraseña";
    byId("mfa-state").textContent = grant.mfa_verified ? "Autenticador verificado · Renovación disponible" : "Puede configurar un autenticador personal";
    const sections = ["profile", "password", "mfa", "history", "notification-log"];
    if (grant.mfa_verified && ["MASTER", "ADMIN"].includes(grant.role)) sections.push("accounts");
    if (["MASTER", "ADMIN", "AUDITOR"].includes(grant.role)) sections.push("global-audit");
    show(...sections);
    globalThis.NetlabHeaderIdentity.paint(byId("identity-active-user"),grant);
    await profile(); await audit();
    if (sections.includes("accounts")) await loadAccounts();
    if (sections.includes("global-audit")) await loadGlobalAudit();
    startSecurityAudit();
    void refreshNotificationLog(true);
    setTimeout(()=>void querySecurityNotifications(),0);
    notice("");
  } else { loginAgain("Alcance de sesión no reconocido."); return; }
  for (const [id,label] of [["change-password","password-code-label"],["rotate-start","rotate-code-label"]]) {
    byId(label).hidden = !grant.mfa_verified; byId(id).elements.code.required = grant.mfa_verified;
  }
}
// Dirigimos la sesión ya emitida a la página autorizada por el servidor.
function enterConsole(grant) {
  location.replace(grant.scope === "FULL" ? (grant.role === "ADMIN" ? "/administration" : "/home") : "/identity-access");
}
// El desafío dura dos minutos; el contador TOTP informa del siguiente intervalo de 30 s.
function stopVerification() {
  if (verifyTimer !== null) clearInterval(verifyTimer);
  verifyTimer = null;
}
function verificationClock(grant) {
  stopVerification();
  const anchor = performance.now();
  const tick = () => {
    const now = grant.server_now + Math.floor((performance.now()-anchor)/1000);
    const remaining = Math.max(0, grant.expires_at-now);
    byId("verify-totp-clock").textContent = "El código cambia en " + (30-now%30) + " s";
    byId("verify-deadline").textContent = "Tiempo para verificar: " + Math.floor(remaining/60) + " min " + remaining%60 + " s";
    if (!remaining && !busy) { stopVerification(); void perform(async () => {
      try { await request("/login/cancel", "POST"); }
      finally { loginAgain("El acceso preliminar venció. Inicie sesión nuevamente."); }
    }); }
  };
  verifyTimer = setInterval(tick, 1000); tick();
}
// El primer formulario no solicita ni almacena el segundo factor.
submit("signin", async data => {
  const grant = await request("/login/start", "POST", {username:data.username,password:data.password});
  byId("signin").elements.password.value = "";
  if (grant.mfa_required === false) { enterConsole(grant); return; }
  if (grant.mfa_required !== true || !Number.isInteger(grant.server_now) || !Number.isInteger(grant.expires_at) || grant.expires_at <= grant.server_now) throw new Error("DESAFIO_INVALIDO");
  byId("verify-login").reset();
  byId("verify-login").elements.recovery.dispatchEvent(new Event("change"));
  show("verify"); notice("Credenciales verificadas. Complete el segundo paso.");
  verificationClock(grant); byId("verify-login").elements.code.focus();
});
// Una recuperación alternativa conserva el alcance restringido de la sesión existente.
byId("verify-login").elements.recovery.addEventListener("change", event => {
  const input = byId("verify-login").elements.code;
  input.value = ""; input.maxLength = event.target.checked ? 32 : 6;
  input.pattern = event.target.checked ? "[0-9a-f]{32}" : "[0-9]{6}";
  input.inputMode = event.target.checked ? "text" : "numeric"; input.required = true;
  // Actualizamos el texto interno sin retirar el asterisco de obligatoriedad compartido.
  byId("verify-code-caption").textContent = event.target.checked ? "Código de recuperación" : "Código de autenticación";
  byId("verify-totp-clock").hidden = event.target.checked;
});
// El servidor consume el desafío una sola vez, incluso si el código es incorrecto.
submit("verify-login", async data => {
  try {
    const grant = await request("/login/verify", "POST", {code:data.code,recovery:data.recovery === "on"});
    stopVerification(); enterConsole(grant);
  } catch (error) {
    try { await request("/login/cancel", "POST"); } catch { /* El vencimiento limita el comprobante si no hay conexión. */ }
    loginAgain("No se pudo verificar el código. Inicie sesión nuevamente.");
    if (error.status === 401) {
      notice(data.recovery === "on" ? "Código de recuperación rechazado. Compruebe que no haya sido utilizado e inicie sesión nuevamente." : "Código MFA rechazado. Si ya fue utilizado o venció, espere el siguiente código e inicie sesión nuevamente.", true);
      return;
    }
    throw error;
  }
});
action("cancel-verify", async () => {
  try { await request("/login/cancel", "POST"); }
  finally { loginAgain("Verificación cancelada. Ingrese sus credenciales."); }
});
action("open-enroll", async () => { clearSecrets(); byId("enroll").elements.username.value = byId("signin").elements.username.value; show("enroll"); notice("Prepare o confirme el autenticador inicial."); });
action("back-login", async () => { clearSecrets(); show("login"); notice("Ingrese sus credenciales."); });
action("request-qr", async () => {
  const data = values(byId("enroll"));
  if (!data.username || !data.password) { notice("Ingrese usuario y contraseña.",true); return; }
  const result = await request("/mfa/enrollment/start", "POST", {username:data.username,password:data.password});
  qr("enroll-qr",result.qr_png_base64); notice("Escanee el QR y vuelva a introducir la contraseña para confirmar.");
});
submit("enroll", async data => { deliverCodes(await request("/mfa/enrollment/confirm","POST",{username:data.username,password:data.password,code:data.code})); });
submit("change-password", async data => {
  if (data.new_password !== data.confirmation || [...data.new_password].length < 15 || new TextEncoder().encode(data.new_password).length > 256) { notice("Revise la coincidencia y longitud de la nueva contraseña.",true); return; }
  await request("/password","POST",{password:data.password,code:data.code || null,new_password:data.new_password});
  loginAgain("Contraseña modificada. Inicie sesión nuevamente.");
});
submit("profile", async data => { await request("/profile","PUT",data); await profile(true); notice("Perfil actualizado."); });
submit("upload-photo", async data => {
  if (!(data.photo instanceof File) || !["image/jpeg","image/png"].includes(data.photo.type) || data.photo.size > 2*1024*1024) { notice("Seleccione una fotografía JPEG o PNG de hasta 2 MiB.",true); return; }
  await request("/photo","PUT",data.photo); byId("upload-photo").reset(); await profile(); notice("Fotografía actualizada.");
});
action("remove-photo", async () => { await request("/photo","DELETE"); await profile(); notice("Fotografía eliminada."); });
submit("rotate-start", async data => {
  const result = await request("/mfa/rotation/start","POST",{password:data.password,code:data.code || null});
  qr("rotate-qr",result.qr_png_base64); byId("rotate-confirm").hidden = false;
  notice("Escanee el nuevo QR y confirme con el código nuevo. El autenticador anterior sigue activo.");
});
submit("rotate-confirm", async data => { deliverCodes(await request("/mfa/rotation/confirm","POST",{password:data.password,new_code:data.new_code})); });
action("cancel-rotation", async () => { await request("/mfa/rotation/cancel","POST"); byId("rotate-qr").removeAttribute("src"); byId("rotate-qr").hidden = true; byId("rotate-confirm").hidden = true; notice("Renovación cancelada."); });
action("refresh-audit", async () => { await audit(); });
// El diálogo no concede una renovación sin respuesta explícita del servidor.
byId("identity-idle-dialog").addEventListener("cancel", event => event.preventDefault());
byId("continue-session").addEventListener("click", async () => {
  if (!session || busy || session.scope !== "FULL" || session.expires_at >= session.absolute_expires_at || !byId("identity-idle-dialog").open) return;
  const grant = session;
  busy = true;
  try {
    const renewed = await request("/continue","POST");
    if (session === grant) { session = renewed; setClock(renewed); lastActivity = performance.now(); }
  } catch (error) {
    if (error.status === 401) loginAgain("La sesión ha vencido.");
    else byId("identity-idle-notice").textContent = "No se confirmó la renovación. Reintente.";
  } finally { busy = false; timing(); }
});
action("identity-idle-logout", async () => { await request("/logout","POST"); loginAgain("Sesión cerrada."); });
// Confirmamos el cierre voluntario antes de entrar en la operación autenticada.
byId("logout").addEventListener("click", () => {
  if (!session || busy) return;
  window.NETLAB360Forms.confirmLogout(() => void perform(async () => {
    if (!session) return;
    await request("/logout","POST"); loginAgain("Sesión cerrada.");
  }));
});
action("copy-codes", async () => { if (!recoveryCodes.length || !navigator.clipboard) { notice("Seleccione y copie los códigos manualmente."); return; } await navigator.clipboard.writeText(recoveryCodes.join("\n")); notice("Códigos copiados. Guárdelos de forma privada."); });
action("finish-codes", async () => loginAgain("Ingrese sus credenciales con el autenticador confirmado."));
// La actividad humana puede renovar la sesión antes del aviso.
async function recordActivity(event) {
  // Renovamos solo por interacción humana y fuera de la ventana de aviso; no mediante sondeos.
  const grant = session;
  if (!event.isTrusted || !grant || grant.scope !== "FULL" || busy || activityPending ||
      performance.now()-lastActivity < 30000 || byId("identity-idle-dialog").open ||
      serverAnchor + Math.floor((performance.now()-monotonicAnchor)/1000) >= grant.warning_at) return;
  activityPending = true; lastActivity = performance.now();
  try {
    const result = await request("/activity","POST");
    if (session === grant) { session = result; setClock(result); timing(); }
  } catch { /* La expiración se conserva si no se confirma la actividad. */ }
  finally { activityPending = false; }
}
for (const name of ["pointerdown", "keydown"]) document.addEventListener(name, recordActivity);
window.addEventListener("pagehide", clearSecrets);
window.addEventListener("pageshow", event => { if (event.persisted) location.reload(); });
// La reanudación consulta el reloj de sesión sin tocar la última actividad.
async function syncIdentityDeadline(expired=false){
  const owner=session;
  if(!owner||busy||activityPending||(!expired&&(document.hidden||owner.scope!=="FULL")))return;
  activityPending=true;
  let accepted=false;
  try{
    const grant=await request("/resume","POST",undefined,{"X-Netlab360-Resume":"1"});
    if(session!==owner||busy)return;
    if(grant.username!==owner.username||grant.role!==owner.role||grant.scope!==owner.scope||grant.csrf_token!==owner.csrf_token){loginAgain("La sesión ha cambiado.");return;}
    if(!Number.isSafeInteger(grant.server_now)||!Number.isSafeInteger(grant.expires_at)||!Number.isSafeInteger(grant.warning_at)||!Number.isSafeInteger(grant.absolute_expires_at)||grant.expires_at<=grant.server_now||grant.warning_at>grant.expires_at||grant.expires_at>grant.absolute_expires_at)return;
    if(expired||grant.expires_at!==owner.expires_at||grant.warning_at!==owner.warning_at||grant.absolute_expires_at!==owner.absolute_expires_at){session=grant;setClock(grant);}
    accepted=true;timing();
  }catch(error){if(session===owner&&error.status===401)loginAgain("La sesión ha vencido.");}
  finally{activityPending=false;if(expired&&!accepted&&session===owner&&!busy)loginAgain("La sesión ha vencido.");}
}
setInterval(()=>void syncIdentityDeadline(),15000);
document.addEventListener("visibilitychange",()=>{if(!document.hidden)void syncIdentityDeadline();});

// La administración presenta únicamente las cuentas autorizadas y usa reautenticación por operación.
let accountTarget = null;
let accountNext = null;
let auditNext = null;
let globalEvents = [];
const accountForm = byId("account-form");
const accountEditor = byId("account-editor-dialog");
const accountDialog = byId("account-confirm-dialog");
const accountConfirmForm = byId("account-confirm-form");
let accountFilterState = "active";
let archiveSupported = false;
let accountRetiring = false;
// Eliminamos la entrega efímera cuando el titular termina o abandona la sesión.
function clearAccountSecret() {
  byId("account-secret-value").textContent = "";
  byId("account-secret").hidden = true;
}
// Construimos celdas de texto sin insertar marcado procedente de la API.
function appendCells(row, cells) {
  for (const value of cells) { const cell = row.insertCell(); cell.textContent = String(value); }
}
// Restringimos los roles elegibles también en la presentación; el servidor vuelve a verificarlos.
function configureRoles() {
  const roles = ["VIEWER", "OPERATOR", "SUPPORT", "AUDITOR"];
  if (session?.role === "MASTER") roles.push("ADMIN");
  const field=accountForm.elements.role, previous=field.value;
  if(JSON.stringify(Array.from(field.options,o=>o.value))!==JSON.stringify(roles)){
    field.replaceChildren(...roles.map(role => new Option(role, role)));
    if(roles.includes(previous))field.value=previous;
  }
}
// Alternamos campos y obligatoriedad según la operación, sin enviar campos ajenos al contrato.
function accountFields() {
  const e = accountForm.elements;
  const create = accountTarget === null;
  const op = create ? "create" : e.operation.value;
  const password = create || op === "password";
  byId("account-name-label").hidden = !create; e.username.disabled = !create;
  byId("account-operation-label").hidden = create; e.operation.disabled = create;
  byId("account-role-label").hidden = !(create || op === "role"); e.role.disabled = !(create || op === "role");
  byId("account-enabled-label").hidden = op !== "enabled"; e.enabled.disabled = op !== "enabled";
  byId("account-password-fields").hidden = !password;
  const manual = password && e.mode.value === "manual";
  byId("account-initial-label").hidden = !manual; e.initial_password.disabled = !manual; e.initial_password.required = manual;
  byId("account-exception-label").hidden = !manual; e.acknowledge_exception.disabled = !manual;
  e.force_change.disabled = !manual; if (!manual) { e.force_change.checked = true; e.acknowledge_exception.checked = false; e.initial_password.value = ""; }
}
// Abrimos un formulario limpio para crear o gestionar una cuenta concreta.
function editAccount(item = null) {
  if (session?.scope !== "FULL" || !["MASTER","ADMIN"].includes(session.role) ||
      document.querySelector("dialog[open]") || (item && !item.manageable)) return false;
  clearAccountSecret(); accountTarget = item; accountRetiring = false; accountForm.reset(); configureRoles();
  byId("account-title").textContent = item ? "Gestionar " + item.username : "Crear cuenta";
  if (item) { accountForm.elements.role.value = item.role; accountForm.elements.enabled.value = String(item.enabled); }
  accountForm.hidden = false; accountFields();
  accountEditor.showModal();
  return true;
}
// Clonamos exclusivamente iconos definidos en la plantilla local.
function accountSymbol(name) {
  return byId("account-symbols").content.querySelector(`[data-symbol="${name}"]`).cloneNode(true);
}
function accountIconButton(name, label, handler) {
  const button = document.createElement("button"); button.type = "button";
  button.className = "identity-account-icon identity-account-" + name;
  button.title = label; button.setAttribute("aria-label", label);
  button.append(accountSymbol(name));
  // Los iconos protegidos carecen de manejador y quedan deshabilitados de forma nativa.
  button.disabled = typeof handler !== "function";
  if (!button.disabled) button.addEventListener("click",handler);
  return button;
}
function protectedOwnAccount(item){
  return item.manageable === false && item.idle_manageable === true && !item.archived &&
    session?.scope === "FULL" && session.username === item.username && session.role === item.role &&
    ["MASTER","ADMIN"].includes(item.role);
}
byId("account-refresh").prepend(accountSymbol("refresh"));
// Cada página se solicita con un cursor devuelto por el inventario autorizado.
async function loadAccounts(after = "") {
  const data = await request("/accounts?limit=25&after=" + encodeURIComponent(after) + "&state=" + encodeURIComponent(accountFilterState));
  archiveSupported = data.archive_supported === true;
  byId("account-state-filter").querySelector('option[value="archived"]').hidden = !archiveSupported;
  const rows = byId("account-rows"); rows.replaceChildren();
  accountNext = data.next_after; byId("account-next").hidden = !accountNext;
  for (const item of data.accounts) {
    const row = rows.insertRow();
    // Mostramos el estado efectivo de MFA; la obligatoriedad se conserva como información adicional.
    const mfaState = item.archived ? "Retirado" : item.enrollment_pending ? "Pendiente" : item.enabled && item.mfa_confirmed ? "Activado" : "Deshabilitado";
    appendCells(row, [item.username,item.role,item.archived?"Archivada":item.enabled?"Habilitada":item.enrollment_pending?"Enrolamiento pendiente":"Deshabilitada",mfaState,item.archived?"Invalidada":item.must_change?"Cambio pendiente":"Vigente",Number.isInteger(item.idle_seconds)?item.idle_seconds/60+" min":"No aplica"]);
    if (item.archived_at_utc) row.cells[2].title = "Archivada: " + dateText(item.archived_at_utc);
    row.cells[2].dataset.accountState = item.archived ? "archived" : item.enabled ? "enabled" : item.enrollment_pending ? "pending" : "disabled";
    row.cells[3].dataset.mfaState = mfaState;
    if (mfaState === "Activado") {
      const indicator = document.createElement("span"); indicator.className = "identity-mfa-indicator";
      indicator.append(accountSymbol("shield"),document.createTextNode(mfaState)); row.cells[3].replaceChildren(indicator);
    }
    row.cells[3].title = (!item.enabled && item.mfa_confirmed ? "Cuenta inactiva; factor confirmado conservado. " : "") + (item.mfa_required ? "MFA obligatorio." : "MFA opcional.");
    const cell = row.insertCell();
    if (item.manageable === true) {
      const actions = document.createElement("div"); actions.className = "identity-account-actions";
      actions.append(accountIconButton("gear","Gestionar " + item.username,()=>{if(!busy)editAccount(item);}));
      // El archivo irreversible solo se ofrece cuando el esquema lo admite.
      if (archiveSupported && !item.archived) {
        actions.append(accountIconButton("trash","Archivar definitivamente: " + item.username,()=>openAccountRetirement(item)));
      }
      cell.append(actions);
    } else if(protectedOwnAccount(item)){
      const actions=document.createElement("div");actions.className="identity-account-actions";
      actions.setAttribute("role","group");actions.setAttribute("aria-label","Cuenta propia protegida: gestión y archivo no disponibles; inactividad autorizada");
      actions.append(accountIconButton("gear","Gestionar: cuenta propia protegida",null),
                     accountIconButton("trash","Archivar: cuenta propia protegida",null));
      cell.append(actions);
    } else cell.textContent = item.archived ? "Solo historial" : item.idle_manageable ? "" : "No delegable";
    if(item.idle_manageable===true){
      const button=accountIconButton("clock","Configurar inactividad: "+item.username,()=>openIdlePolicy(item));
      button.classList.add("identity-idle-action");
      (cell.querySelector(".identity-account-actions")||cell).append(button);
    }
  }
  if (!data.accounts.length) { const cell=rows.insertRow().insertCell(); cell.colSpan=7; cell.textContent="No hay cuentas en esta página."; }
}
// El diálogo solo contiene el objetivo autorizado y los factores del administrador actual.
let idlePolicyTarget=null;
function closeIdlePolicy(){
  idlePolicyTarget=null;byId("idle-policy-form").reset();byId("idle-policy-target").textContent="";
  if(byId("idle-policy-dialog").open)byId("idle-policy-dialog").close();
}
function openIdlePolicy(item){
  if(busy||session?.scope!=="FULL"||session.mfa_verified!==true||!["MASTER","ADMIN"].includes(session.role)||item.idle_manageable!==true||document.querySelector("dialog[open]"))return;
  closeIdlePolicy();idlePolicyTarget=item.username;byId("idle-policy-target").textContent="Usuario: "+item.username;
  byId("idle-policy-form").elements.minutes.value=item.idle_seconds/60;
  byId("idle-policy-dialog").showModal();
}
byId("idle-policy-cancel").addEventListener("click",()=>{if(!busy)closeIdlePolicy();});
byId("idle-policy-close").addEventListener("click",()=>{if(!busy)closeIdlePolicy();});
byId("idle-policy-dialog").addEventListener("cancel",event=>{event.preventDefault();if(!busy)closeIdlePolicy();});
submit("idle-policy-form",async data=>{
  const target=idlePolicyTarget,minutes=Number(data.minutes);
  if(!target||!byId("idle-policy-dialog").open||!Number.isInteger(minutes)||minutes<2||minutes>30)return;
  closeIdlePolicy();
  const result=await request("/accounts/"+encodeURIComponent(target)+"/idle-policy","POST",{idle_seconds:minutes*60,password:data.password,code:data.code});
  if(result.updated!==true||result.idle_seconds!==minutes*60)throw new Error("POLITICA_NO_CONFIRMADA");
  // La propia sesión puede haber sido acortada o revocada por el nuevo valor.
  if(target===session?.username){const grant=await request("/resume","POST",undefined,{"X-Netlab360-Resume":"1"});session=grant;setClock(grant);}
  await loadAccounts();notice("Política de inactividad actualizada: "+target+".",false,true);
});
// La contraseña devuelta nunca se persiste ni aparece en el historial de auditoría.
function accountResult(result, op, username) {
  clearAccountSecret(); accountForm.reset(); accountForm.hidden = true;
  if (typeof result.generated_password === "string" && result.generated_password.length) {
    byId("account-secret-value").textContent = result.generated_password;
    byId("account-secret").hidden = false;
  }
  const labels = {create:"Cuenta creada", password:"Contraseña restablecida", role:"Rol actualizado", enabled:"Estado actualizado", retire:"Cuenta archivada definitivamente", "sessions/revoke":"Sesiones revocadas"};
  notice((labels[op] || "Cuenta actualizada") + ": " + username + "." + (result.must_change ? " Cambio de contraseña obligatorio." : ""), false, true);
}
// Descartamos secretos al cerrar o abandonar la confirmación; no se conservan en una variable global.
function clearAccountConfirmation() {
  window.NETLAB360Forms.concealPasswords();
  accountConfirmForm.reset();
  accountForm.reset(); accountForm.elements.initial_password.value = ""; accountForm.hidden = true;
  accountTarget = null; accountRetiring = false;
  byId("account-confirm-summary").textContent = "";
  if (accountDialog.open) accountDialog.close();
  if (accountEditor.open) accountEditor.close();
}
function openAccountConfirmation() {
  if (busy || session?.scope !== "FULL" || !["MASTER","ADMIN"].includes(session.role) ||
      !accountEditor.open || accountDialog.open || accountForm.hidden || !accountForm.reportValidity()) return;
  const data = values(accountForm), op = accountTarget === null ? "create" : data.operation;
  const labels = {create:"Crear cuenta",password:"Restablecer contraseña",role:"Cambiar rol",enabled:data.enabled==="true"?"Habilitar cuenta":"Deshabilitar cuenta","sessions/revoke":"Revocar sesiones"};
  if (!Object.hasOwn(labels,op)) return;
  const disabling = op === "enabled" && data.enabled !== "true";
  const summary = labels[op] + ": " + (accountTarget?.username ?? data.username) + (op==="role"||op==="create"?" · "+data.role:"");
  accountEditor.close();
  showAccountConfirmation(summary, disabling);
}
// La papelera abre directamente la advertencia; no presenta el editor ni duplica su selector.
function openAccountRetirement(item) {
  if (busy || session?.scope !== "FULL" || !["MASTER","ADMIN"].includes(session.role) ||
      document.querySelector("dialog[open]") || item.manageable !== true ||
      !archiveSupported || item.archived) return;
  clearAccountConfirmation(); clearAccountSecret();
  accountTarget = item; accountRetiring = true;
  showAccountConfirmation("¿Archivar definitivamente a " + item.username + "?", true);
}
// Conservamos la reautenticación del actor en la misma advertencia, sin otro diálogo intermedio.
function showAccountConfirmation(summary, disabling) {
  window.NETLAB360Forms.concealPasswords();
  accountConfirmForm.reset();
  byId("account-confirm-title").textContent = accountRetiring ? "Archivar cuenta" : "Confirmar operación";
  byId("account-confirm-summary").textContent = summary;
  byId("account-retire-warning").hidden = !accountRetiring;
  byId("account-disable-warning").hidden = !disabling || accountRetiring;
  byId("account-confirm-accept").textContent = accountRetiring ? "Archivar definitivamente" : "Confirmar operación";
  byId("account-confirm-accept").classList.toggle("nl-danger-button",disabling);
  accountDialog.showModal();
  byId("account-confirm-cancel").focus();
}
accountForm.addEventListener("submit",event=>{event.preventDefault();openAccountConfirmation();});
for (const id of ["account-confirm-close","account-confirm-cancel"]) byId(id).addEventListener("click",()=>{if(!busy)clearAccountConfirmation();});
accountDialog.addEventListener("cancel",event=>{event.preventDefault();if(!busy)clearAccountConfirmation();});
accountEditor.addEventListener("cancel",event=>{event.preventDefault();if(!busy)clearAccountConfirmation();});
byId("account-editor-close").addEventListener("click",()=>{if(!busy)clearAccountConfirmation();});
// Releemos la operación inmovilizada por el diálogo y enviamos solo las credenciales propias.
submit("account-confirm-form", async confirmation => {
  if (!accountDialog.open || (accountForm.hidden && !accountRetiring)) return;
  const data = accountRetiring ? confirmation : {...values(accountForm),...confirmation};
  const create = !accountRetiring && accountTarget === null;
  const op = accountRetiring ? "retire" : create ? "create" : data.operation;
  if (accountRetiring && (!archiveSupported || !accountTarget || accountTarget.archived)) return;
  if (data.confirm_operation !== "on" || (!create && (!accountTarget.manageable || !/^[a-z][a-z0-9_-]{2,31}$/.test(accountTarget.username)))) return;
  const body = {password:data.password,code:data.code};
  if (create || op === "password") {
    Object.assign(body,{mode:data.mode,initial_password:data.mode==="manual"?data.initial_password:null,force_change:data.mode==="random"||data.force_change==="on",acknowledge_exception:data.acknowledge_exception==="on"});
  }
  if (create) Object.assign(body,{username:data.username,role:data.role});
  else if (op === "role") body.role=data.role;
  else if (op === "enabled") body.enabled=data.enabled==="true";
  else if (!["password","sessions/revoke","retire"].includes(op)) return;
  const path = create ? "/accounts" : "/accounts/"+encodeURIComponent(accountTarget.username)+"/"+(op==="retire"?"archive":op);
  const username = create ? data.username : accountTarget.username;
  clearAccountConfirmation();
  accountResult(await request(path,"POST",body), op, username);
  try { await loadAccounts(); } catch { notice("Operación confirmada; no se pudo actualizar el inventario.",true); }
});
for (const name of ["operation","mode"]) accountForm.elements[name].addEventListener("change",accountFields);
action("account-new",async()=>editAccount());
action("account-refresh",async()=>{await loadAccounts();});
byId("account-state-filter").addEventListener("change",event=>{
  if (busy) { event.target.value=accountFilterState; return; }
  accountFilterState=event.target.value; clearAccountConfirmation();
  void perform(()=>loadAccounts());
});
action("account-next",async()=>{if(accountNext)await loadAccounts(accountNext);});
byId("account-cancel").addEventListener("click",()=>{if(!busy)clearAccountConfirmation();});
action("account-copy",async()=>{const value=byId("account-secret-value").textContent;if(value&&navigator.clipboard)await navigator.clipboard.writeText(value);else notice("Seleccione y copie la contraseña manualmente.");});
action("account-dismiss",async()=>clearAccountSecret());
// Los filtros de auditoría se aplican a la página actual, no a eventos que aún no se consultaron.
function renderGlobalAudit() {
  const term=byId("global-filter").value.toLocaleLowerCase("es-PA");
  const rows=byId("global-rows"), region=rows.closest(".identity-table-scroll"), scroll=region?.scrollTop || 0;
  rows.replaceChildren();
  for (const item of globalEvents) {
    const cells=[dateText(item.observed_at_utc),auditEventLabel(item),item.actor,item.target];
    if(cells.join(" ").toLocaleLowerCase("es-PA").includes(term))appendCells(rows.insertRow(),cells);
  }
  if(!rows.rows.length){const cell=rows.insertRow().insertCell();cell.colSpan=4;cell.textContent="Sin eventos para esta página o filtro.";}
  if(region)region.scrollTop=scroll;
}
// La auditoría general conserva el orden del servidor y usa un cursor numérico.
async function loadGlobalAudit(before=null) {
  const owner=session, epoch=++globalEpoch;
  const events=await request("/audit?global_view=true&limit=50"+(before===null?"":"&before="+encodeURIComponent(before)));
  if(!owner || session!==owner || epoch!==globalEpoch)return;
  globalBefore=before; globalEvents=events;
  byId("global-live-state").textContent=before===null?"Eventos recientes · actualización automática":"Página histórica · vuelva a los eventos recientes para seguir las novedades";
  auditNext=globalEvents.length===50?globalEvents[globalEvents.length-1].id:null;
  byId("global-next").hidden=auditNext===null; renderGlobalAudit();
}
action("global-refresh",async()=>loadGlobalAudit());
action("global-next",async()=>{if(auditNext!==null)await loadGlobalAudit(auditNext);});
byId("global-filter").addEventListener("input",renderGlobalAudit);
// No renovamos la inactividad ni interrumpimos las páginas históricas.
function stopSecurityAudit(){
  if(auditTimer!==null)clearInterval(auditTimer);
  auditTimer=null; auditDirty=false; globalEpoch++;
  clearNotificationLog();
}
async function refreshSecurityAudit(){
  if(auditRefreshing || busy || !session || session.scope!=="FULL" || document.hidden) return;
  auditRefreshing=true;
  const owner=session;
  try {
    await audit();
    if(session===owner && !busy && globalBefore===null && ["MASTER","ADMIN","AUDITOR"].includes(owner.role)) await loadGlobalAudit();
  } catch(error) {
    if(session===owner && error.status===401)loginAgain("La sesión ha vencido.");
  } finally { auditRefreshing=false; }
}
// Reiniciamos exclusivamente el temporizador de actualización de auditoría.
function startSecurityAudit(){
  stopSecurityAudit();
  auditTimer=setInterval(()=>void refreshSecurityAudit(),5000);
}
document.addEventListener("visibilitychange",()=>{if(!document.hidden)void refreshSecurityAudit();});
// El historial conserva su propio cursor; las consultas recientes no desplazan las páginas históricas.
let notificationLogEpoch=0, notificationLogNext=null, notificationLogBefore=null, notificationLogBusy=false, notificationLogSignature=null;
function clearNotificationLog(){
  notificationLogEpoch++;notificationLogNext=null;notificationLogBefore=null;notificationLogBusy=false;notificationLogSignature=null;
  byId("notification-log-rows").replaceChildren();
  byId("notification-log-next").hidden=true;byId("notification-log-first").hidden=true;
  byId("notification-log-status").textContent="Sin consultar";
}
async function loadNotificationLog(before=null){
  if(session?.scope!=="FULL"||byId("notification-log-panel").hidden)return;
  const owner=session,epoch=++notificationLogEpoch;notificationLogBusy=true;
  const current=()=>session===owner&&epoch===notificationLogEpoch&&!byId("notification-log-panel").hidden;
  try{
    const response=await fetch("/api/v1/notification-read-log"+(before===null?"":"?before="+encodeURIComponent(before)),{credentials:"same-origin",cache:"no-store",redirect:"error",signal:AbortSignal.timeout(10000)});
    if(!current())return;
    if(!response.ok){const error=new Error("NOTIFICATION_LOG");error.status=response.status;throw error;}
    const data=await response.json();
    if(!current())return;
    if(data.schema!=="NETLAB360_NOTIFICATION_READ_LOG_V1"||data.network_mutations_authorized!==false||!Array.isArray(data.records)||data.records.length>50)throw Error("NOTIFICATION_LOG_CONTRACT");
    const body=byId("notification-log-rows"),region=body.closest(".identity-table-scroll");
    const signature=JSON.stringify([before,data.scope,data.records,data.next_before]);
    // Si no hay cambios no sustituimos el DOM: preservamos foco, selección y posición de desplazamiento.
    if(signature!==notificationLogSignature){
      const x=region.scrollLeft,y=region.scrollTop;
      body.replaceChildren();
      const categories={current:"Alerta actual",history:"Recepción histórica",security:"Seguridad"};
      for(const row of data.records)appendCells(body.insertRow(),[dateText(row.event_at_utc),row.title,row.resource,categories[row.category]||"Sin información",row.actor,row.role,dateText(row.read_at_utc),row.action==="acknowledge"?"Reconocimiento y lectura":"Lectura"]);
      if(!body.rows.length){const cell=body.insertRow().insertCell();cell.colSpan=8;cell.textContent="No hay lecturas registradas en este alcance.";}
      region.scrollLeft=x;region.scrollTop=y;notificationLogSignature=signature;
    }
    notificationLogBefore=before;
    notificationLogNext=Number.isSafeInteger(data.next_before)&&data.next_before>0?data.next_before:null;
    byId("notification-log-next").hidden=notificationLogNext===null;
    byId("notification-log-first").hidden=before===null;
    byId("notification-log-status").textContent=(data.scope==="global"?"Registro autorizado global":"Lecturas propias")+" · "+data.records.length+" registros"+(before===null?" · Actualización automática":" · Página histórica");
  }catch(error){
    if(current()){
      if(error.status===401){loginAgain("La sesión ha vencido.");return;}
      if(error.status===403){clearNotificationLog();byId("notification-log-status").textContent="Consulta no autorizada.";return;}
      byId("notification-log-status").textContent="No se pudo actualizar el registro; los datos anteriores no están confirmados.";
    }
  }finally{if(epoch===notificationLogEpoch)notificationLogBusy=false;}
}
// Actualizamos el registro reciente sin sustituir las páginas históricas seleccionadas.
async function refreshNotificationLog(force=false){
  if(session?.scope!=="FULL"||notificationLogBefore!==null||notificationLogBusy||document.hidden)return;
  if(serverAnchor+(performance.now()-monotonicAnchor)/1000>=session.warning_at)return;
  const panel=byId("notification-log-panel");if(panel.hidden)return;
  const bounds=panel.getBoundingClientRect();
  if(force||(bounds.bottom>0&&bounds.top<window.innerHeight))await loadNotificationLog();
}
action("notification-log-next",async()=>{if(notificationLogNext!==null)await loadNotificationLog(notificationLogNext);});
action("notification-log-first",async()=>loadNotificationLog());
setInterval(()=>void refreshNotificationLog(),5000);
document.addEventListener("visibilitychange",()=>{if(!document.hidden)void refreshNotificationLog();});
window.addEventListener("focus",()=>void refreshNotificationLog());
// Compartimos las fuentes autorizadas con la consola sin ampliar el ámbito de cada rol.
const securityBell=byId("security-notification-menu");
let securityEpoch=0,securityBusy=false,securityLast=-Infinity,securityKnown=0,securityData=null;
const securityFilter=byId("security-notification-filter");
function securityAllowed(){return canSwitchAccount()&&serverAnchor+(performance.now()-monotonicAnchor)/1000<session.warning_at;}
function securityOnly(){return session?.role==="ADMIN";}
function clearSecurityNotifications(){
  globalThis.NetlabToast.reset();
  securityEpoch++;securityBusy=false;securityLast=-Infinity;securityKnown=0;securityData=null;securityBell.open=false;securityBell.hidden=true;
  securityFilter.value="all";byId("security-notification-filter-label").hidden=true;
  byId("security-notification-read-all").disabled=true;
  byId("security-notification-list").replaceChildren();byId("security-notification-badge").hidden=true;
  byId("security-notification-count").textContent="Sin consulta.";byId("security-notification-status").textContent="";
}
// Filtramos únicamente secciones devueltas por el servidor y conservamos la primera lectura compartida.
function drawIdentityNotifications(){
  const data=securityData;if(!data||!securityAllowed())return;
  const only=securityOnly();
  byId("security-notification-heading").textContent=only?"Notificaciones de seguridad":"Notificaciones";
  byId("security-notification-filter-label").hidden=only;
  const securityOption=byId("identity-notification-security-option");
  securityOption.hidden=!data.security;securityOption.disabled=!data.security;
  if(!data.security&&securityFilter.value==="security")securityFilter.value="all";
  const names=only?["security"]:["current","history",...(data.security?["security"]:[])];
  const sections=names.map(kind=>data[kind]);
  const section=only||securityFilter.value==="all"?{
    transport:sections.some(s=>s.transport==="OK")?"OK":"UNAVAILABLE",
    truncated:sections.some(s=>s.transport!=="OK"||s.truncated),
    display_truncated:sections.some(s=>s.display_truncated),
    records:sections.filter(s=>s.transport==="OK").flatMap(s=>s.records)
      .sort((a,b)=>Date.parse(b.received_at_utc||b.started_at_utc)-Date.parse(a.received_at_utc||a.started_at_utc))
  }:data[securityFilter.value];
  if(!section)return;
  const exact=Number.isSafeInteger(data.unread_count)&&data.unread_count>=0;
  const known=Number.isSafeInteger(data.unread_visible_count)&&data.unread_visible_count>=0?data.unread_visible_count:0;
  const count=exact?String(data.unread_count):known?"Al menos "+known:"Sin información";
  securityKnown=known;byId("security-notification-read-all").disabled=known===0;
  const badge=byId("security-notification-badge");badge.hidden=exact&&data.unread_count===0;badge.textContent=exact?String(data.unread_count):known?known+"+":"?";
  byId("security-notification-bell").setAttribute("aria-label","Notificaciones · No leídas: "+count);
  const active=data.current?.transport==="OK"&&!data.current.truncated&&Number.isSafeInteger(data.current.firing_count)?String(data.current.firing_count):"Sin información";
  byId("security-notification-count").textContent=(only?"":"Activas: "+active+" · ")+"No leídas: "+count;
  const unread=section.transport==="OK"?section.records.filter(row=>row.read===false):[];
  byId("security-notification-status").textContent=section.transport!=="OK"?"Fuente no disponible.":section.truncated?"Cobertura parcial; se muestran los avisos conocidos.":section.display_truncated?"Página de avisos pendientes; el contador cubre el catálogo adquirido.":unread.length?"":"Sin avisos no leídos en el alcance consultado.";
  const list=byId("security-notification-list"),scroll=list.scrollTop;
  list.replaceChildren();
  const routes=new Set((document.documentElement.dataset.allowedPages||"").split(" "));
  const labels={firing:"Activación",pending:"Pendiente",resolved:"Resolución recibida",security:"Evento de seguridad"};
  for(const row of unread){
    if(!/^[a-f0-9]{64}$/.test(row.key))continue;
    const article=document.createElement("article"),title=document.createElement("strong"),detail=document.createElement("p"),actions=document.createElement("div");
    title.textContent=row.title+" · "+row.resource;
    detail.textContent=(labels[row.state||row.event]||"Aviso")+" · "+dateText(row.received_at_utc||row.started_at_utc)+" · No leída";
    detail.className="muted";actions.className="notification-actions";
    if(!only&&["/wan","/lan","/observability","/administration","/topology","/services"].includes(row.route)&&routes.has(row.route)){
      const link=document.createElement("a");link.href=row.route;link.textContent="Ver recurso";actions.append(link);
    }
    const button=document.createElement("button");button.type="button";button.className="secondary";button.textContent="Leer";
    button.addEventListener("click",async()=>{if(button.disabled)return;button.disabled=true;try{await querySecurityNotifications(row.key);}finally{button.disabled=false;}});
    actions.append(button);article.append(title,detail,actions);list.append(article);
  }
  list.scrollTop=scroll;
  const alertsLink=byId("identity-alerts-link");alertsLink.hidden=only||!routes.has("/observability");
}
// Vinculamos las consultas de seguridad a la identidad, sesión y permisos vigentes.
async function querySecurityNotifications(key=null){
  if(!securityAllowed())return;
  const epoch=securityEpoch,owner=session.username,role=session.role,csrf=session.csrf_token;
  const current=()=>epoch===securityEpoch&&securityAllowed()&&session.username===owner&&session.role===role&&session.csrf_token===csrf;
  // Las escrituras esperan consultas en tránsito; nunca sobreviven a un cambio de sesión.
  if(key){while(securityBusy||busy){await new Promise(resolve=>setTimeout(resolve,50));if(!current())return;}}
  if(!current()||securityBusy||busy||(!key&&performance.now()-securityLast<2200))return;
  const bulk=key==="read-all",only=securityOnly();
  securityBusy=true;securityLast=performance.now();
  try{
    const path=(only?"/api/v1/notification-security":"/api/v1/notification-center")+(bulk?"/read-all":key?"/"+key+"/read":"");
    const headers=key?{"X-CSRF-Token":csrf,...(bulk?{"X-Netlab360-Read-All":"confirmed"}:{})}:{};
    const response=await fetch(path,{method:key?"POST":"GET",headers,credentials:"same-origin",cache:"no-store",redirect:"error",signal:AbortSignal.timeout(key?60000:20000)});
    if(!current())return;
    if(response.status===401||response.status===403){clearSecurityNotifications();return;}
    if(response.status===429){if(key)byId("security-notification-status").textContent="No se confirmó la escritura; vuelva a consultar.";else if(!securityData)byId("security-notification-status").textContent="Consulta en curso; se actualizará automáticamente.";return;}
    if(!response.ok)throw Error("NOTIFICATIONS_UNAVAILABLE");
    const data=await response.json();if(!current())return;
    const permittedSecurity=["MASTER","ADMIN","AUDITOR"].includes(role);
    const validSection=x=>x&&Array.isArray(x.records)&&x.records.length<=200;
    if(data.schema!=="NETLAB360_NOTIFICATION_CENTER_V1"||data.network_mutations_authorized!==false||
      (only?(!validSection(data.security)||data.current||data.history):(!validSection(data.current)||!validSection(data.history)))||
      (data.security&&(!permittedSecurity||!validSection(data.security))))throw Error("NOTIFICATIONS_INVALID");
    securityData=data;drawIdentityNotifications();
    void globalThis.NetlabToast.ingest(data,csrf,(serverAnchor+(performance.now()-monotonicAnchor)/1000)*1000,securityBell,current).catch(()=>{});
    if(bulk){
      const b=data.bulk_read;
      if(!b||!Number.isSafeInteger(b.marked_count)||b.marked_count<0||b.scope!==(only?"security-authorized":"all-authorized")||typeof b.coverage_complete!=="boolean")throw Error("BULK_READ_CONTRACT");
      byId("security-notification-status").textContent=b.marked_count+" lecturas nuevas confirmadas. "+(b.coverage_complete?"Catálogo autorizado consultado completo.":"Cobertura parcial: solo se leyeron los avisos conocidos; pueden existir otros.");
    }
    if(key)void refreshNotificationLog(true);
  }catch{if(current()){securityData=null;securityKnown=0;byId("security-notification-read-all").disabled=true;byId("security-notification-list").replaceChildren();byId("security-notification-badge").hidden=true;byId("security-notification-count").textContent="Sin información.";byId("security-notification-status").textContent="Consulta no disponible.";}}
  finally{if(epoch===securityEpoch)securityBusy=false;}
}
securityBell.addEventListener("toggle",()=>{if(securityBell.open)void querySecurityNotifications();});
securityFilter.addEventListener("change",drawIdentityNotifications);
byId("security-notification-refresh").addEventListener("click",()=>void querySecurityNotifications());
byId("security-notification-read-all").addEventListener("click",async event=>{
  const button=event.currentTarget;if(!securityAllowed()||button.disabled)return;
  if(!window.confirm("¿Leer todos los avisos autorizados, incluidos los no visibles? Si la fuente es parcial, solo se leerán los conocidos. Las alertas activas y su atención no cambiarán."))return;
  button.disabled=true;try{await querySecurityNotifications("read-all");}finally{button.disabled=!securityAllowed()||securityKnown===0;}
});
setInterval(()=>{if(!securityAllowed()){if(!securityBell.hidden)clearSecurityNotifications();}else{securityBell.hidden=false;if(!document.hidden)void querySecurityNotifications();}},30000);
document.addEventListener("visibilitychange",()=>{if(!document.hidden&&securityAllowed())void querySecurityNotifications();});
window.addEventListener("focus",()=>{if(!document.hidden&&securityAllowed())void querySecurityNotifications();});

// La reanudación obtiene CSRF desde el servidor sin guardar credenciales en el navegador.
if (location.pathname === "/login") { show("login"); notice(""); }
else void perform(async () => {
  try { await render(await request("/resume","POST",undefined,{"X-Netlab360-Resume":"1"})); }
  catch (error) { if (error.status === 401) loginAgain("Inicie sesión."); else throw error; }
});
