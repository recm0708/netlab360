/* Interfaz de identidad: solicitudes locales, estado efímero y contenido sin HTML dinámico. */
"use strict";
const byId = id => document.getElementById(id);
const panels = ["login", "enroll", "password", "recovery", "profile", "mfa", "history", "codes"];
const prefix = "/api/v1/identity";
let session = null;
let busy = false;
let expiryTimer = null;
let recoveryCodes = [];
let serverAnchor = 0;
let monotonicAnchor = 0;
let lastActivity = 0;
let activityPending = false;
const notice = (message, error = false) => {
  byId("notice").textContent = message;
  byId("notice").dataset.error = String(error);
};

// Seleccionamos exclusivamente paneles del alcance vigente.
function show(...names) {
  // Los estados restringidos nunca muestran las funciones de perfil completo.
  for (const name of panels) byId(name + "-panel").hidden = !names.includes(name);
}
// Aplicamos únicamente las tres preferencias admitidas.
function theme(value) {
  if (!["system", "light", "dark"].includes(value)) return;
  byId("appearance").value = value;
  if (value === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = value;
}
// Eliminamos los valores sensibles al abandonar el documento.
function clearSecrets() {
  // No conservamos contraseñas, TOTP ni códigos de recuperación al abandonar la vista.
  document.querySelectorAll('input[type="password"],input[autocomplete="one-time-code"]').forEach(input => { input.value = ""; });
  for (const id of ["enroll-qr", "rotate-qr"]) { byId(id).removeAttribute("src"); byId(id).hidden = true; }
  byId("recovery-codes").textContent = "";
  recoveryCodes = [];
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
  const response = await fetch(prefix + path, options);
  if (!response.ok) { const error = new Error("SOLICITUD_RECHAZADA"); error.status = response.status; throw error; }
  return response.json();
}
// Traducimos estados HTTP sin mostrar cuerpos de error ni credenciales.
function errorMessage(error) {
  const messages = {400:"Datos no válidos o política de contraseña incumplida.",401:"Credenciales incorrectas, código no válido o sesión vencida.",403:"Operación no permitida. Compruebe la contraseña y espere un código nuevo.",413:"Archivo demasiado grande.",429:"Límite de intentos alcanzado. Espere un minuto."};
  notice(messages[error.status] || "No se pudo confirmar la operación. Intente nuevamente.", true);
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
    controls.forEach(button => { button.disabled = false; });
    document.querySelectorAll('input[type="password"],input[autocomplete="one-time-code"]').forEach(input => { input.value = ""; });
    busy = false;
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
// Destruimos el contexto cliente antes de volver a solicitar credenciales.
function loginAgain(message) {
  clearSecrets(); session = null;
  if (expiryTimer !== null) clearInterval(expiryTimer);
  if (location.pathname !== "/login") { location.replace("/login"); return; }
  byId("session-summary").hidden = true;
  show("login"); notice(message);
}
// Entregamos los códigos una sola vez y sin persistencia local.
function deliverCodes(data) {
  // La única copia en el cliente vive en memoria hasta que el titular confirme su resguardo.
  clearSecrets(); session = null;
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
  if (!session) return;
  const remaining = Math.max(0, session.expires_at - Math.floor(serverAnchor + (performance.now()-monotonicAnchor)/1000));
  byId("session-expiry").textContent = "Vence en " + Math.floor(remaining/60) + " min " + (remaining%60) + " s";
  byId("continue-session").hidden = session.scope !== "FULL" || remaining > 60;
  if (remaining === 0 && !busy) loginAgain("La sesión ha vencido.");
}
// Formateamos la fecha UTC en la zona horaria del navegador.
function dateText(value) {
  const date = new Date(typeof value === "number" ? value * 1000 : value);
  return Number.isFinite(date.getTime()) ? date.toLocaleString("es-PA", {dateStyle:"short", timeStyle:"medium"}) : "No disponible";
}
const eventLabels = Object.freeze({LOGIN_ACCEPTED:"Inicio de sesión", LOGIN_FAILED:"Acceso fallido", SESSION_LOGOUT:"Cierre de sesión", LOGIN_RECOVERY_RESTRICTED:"Acceso de recuperación", PASSWORD_CHANGED:"Contraseña modificada", PASSWORD_RESET:"Contraseña restablecida", PASSWORD_RESET_RANDOM:"Contraseña aleatoria restablecida", PASSWORD_RESET_EXCEPTION:"Excepción de contraseña", PROFILE_NAME_UPDATED:"Nombre modificado", PROFILE_EMAIL_UPDATED:"Correo modificado", PROFILE_THEME_UPDATED:"Tema modificado", PROFILE_PHOTO_UPDATED:"Fotografía actualizada", PROFILE_PHOTO_REMOVED:"Fotografía eliminada", MFA_ROTATION_STARTED:"Renovación iniciada", MFA_ROTATION_CONFIRMED:"MFA renovado", MFA_ROTATION_FAILED:"Renovación rechazada", MFA_ROTATION_CANCELLED:"Renovación cancelada", MFA_CONFIRMED:"MFA confirmado", MFA_ENROLL_PENDING:"Enrolamiento pendiente", MASTER_MFA_CONFIRMED:"MFA maestro confirmado", SESSIONS_REVOKED:"Sesiones revocadas", ACCOUNT_ROLE_CHANGED:"Rol modificado", ACCOUNT_DISABLED:"Cuenta deshabilitada", ACCOUNT_ENABLED:"Cuenta habilitada", REAUTH_FAILED:"Reautenticación rechazada", ACCOUNT_CREATED:"Cuenta creada", ACCOUNT_CREATED_RANDOM:"Cuenta creada con contraseña aleatoria", ACCOUNT_CREATED_MANUAL:"Cuenta creada con contraseña manual"});
// Proyectamos solo el historial autorizado del titular.
async function audit() {
  const events = await request("/audit");
  const target = byId("audit-rows"); target.replaceChildren();
  // Los eventos y los identificadores se representan como texto, nunca como marcado.
  for (const item of events) {
    const row = document.createElement("tr");
    for (const value of [dateText(item.observed_at_utc), eventLabels[item.event] || "Evento de seguridad", item.actor, item.target]) {
      const cell = document.createElement("td"); cell.textContent = value; row.append(cell);
    }
    target.append(row);
  }
  if (!events.length) { const row = target.insertRow(); const cell = row.insertCell(); cell.colSpan = 4; cell.textContent = "Sin eventos disponibles."; }
  const rows = await request("/sessions");
  byId("session-detail").textContent = rows.length ? "Inicio: " + dateText(rows[0].created_at) + " · MFA: " + (rows[0].mfa_verified ? "Verificado" : "No configurado") : "Sin sesiones disponibles.";
}
// Cargamos los atributos propios y la fotografía desde la sesión vigente.
async function profile() {
  const data = await request("/profile");
  byId("profile-user").textContent = data.username;
  byId("profile-role").textContent = data.role;
  const form = byId("profile");
  form.elements.display_name.value = data.display_name;
  form.elements.email.value = data.email;
  form.elements.theme.value = data.theme;
  theme(data.theme);
  const photo = byId("photo"); photo.removeAttribute("src");
  photo.hidden = !data.has_photo; byId("no-photo").hidden = data.has_photo;
  if (data.has_photo) photo.src = prefix + "/photo";
}
// Mostramos vistas según el alcance comprobado por la API.
async function render(grant) {
  // El alcance se determina en el servidor; una sesión temporal no lee perfil ni auditoría.
  session = grant; setClock(grant); lastActivity = performance.now();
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
    show("profile", "password", "mfa", "history");
    await profile(); await audit(); notice("Sesión autenticada.");
  } else { loginAgain("Alcance de sesión no reconocido."); return; }
  for (const [id,label] of [["change-password","password-code-label"],["rotate-start","rotate-code-label"]]) {
    byId(label).hidden = !grant.mfa_verified; byId(id).elements.code.required = grant.mfa_verified;
  }
}
// Los formularios de acceso y enrolamiento no revelan si un identificador existe.
submit("signin", async data => {
  await request("/login", "POST", {username:data.username,password:data.password,code:data.code || null,recovery:data.recovery === "on"});
  location.replace("/identity-access");
});
byId("signin").elements.recovery.addEventListener("change", event => {
  const input = byId("signin").elements.code;
  input.value = ""; input.maxLength = event.target.checked ? 32 : 6;
  input.pattern = event.target.checked ? "[0-9a-f]{32}" : "[0-9]{6}";
  input.inputMode = event.target.checked ? "text" : "numeric"; input.required = event.target.checked;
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
submit("profile", async data => { await request("/profile","PUT",data); await profile(); notice("Perfil actualizado."); });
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
action("refresh-audit", async () => { await audit(); notice("Historial actualizado."); });
action("continue-session", async () => { session = await request("/continue","POST"); setClock(session); timing(); notice("Sesión renovada."); });
action("logout", async () => { await request("/logout","POST"); loginAgain("Sesión cerrada."); });
action("copy-codes", async () => { if (!recoveryCodes.length || !navigator.clipboard) { notice("Seleccione y copie los códigos manualmente."); return; } await navigator.clipboard.writeText(recoveryCodes.join("\n")); notice("Códigos copiados. Guárdelos de forma privada."); });
action("finish-codes", async () => loginAgain("Ingrese sus credenciales con el autenticador confirmado."));
byId("appearance").addEventListener("change", event => theme(event.target.value));
// La actividad humana puede renovar la sesión antes del aviso.
async function recordActivity(event) {
  // Renovamos solo por interacción humana y fuera de la ventana de aviso; no mediante sondeos.
  const grant = session;
  if (!event.isTrusted || !grant || grant.scope !== "FULL" || busy || activityPending ||
      performance.now()-lastActivity < 30000 || !byId("continue-session").hidden) return;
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
// La reanudación obtiene CSRF desde el servidor sin guardar credenciales en el navegador.
if (location.pathname === "/login") { show("login"); notice("Ingrese su cuenta local."); }
else void perform(async () => {
  try { await render(await request("/resume","POST",undefined,{"X-Netlab360-Resume":"1"})); }
  catch (error) { if (error.status === 401) loginAgain("Inicie sesión."); else throw error; }
});
