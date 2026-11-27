// Activar, desactivar y probar notificaciones push en este dispositivo.
(function () {
  "use strict";
  var caja = document.querySelector("[data-push]");
  if (!caja) return;
  var estado = caja.querySelector("[data-push-estado]"), bOn = caja.querySelector("[data-push-activar]"),
      bOff = caja.querySelector("[data-push-desactivar]"), bProbar = caja.querySelector("[data-push-probar]");
  var csrf = (document.querySelector("input[name=csrf]") || {}).value || "";
  function decir(t) { estado.textContent = t; }
  function post(url, datos) {
    return fetch(url, { method: "POST", credentials: "same-origin", body: JSON.stringify(datos || {}),
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf } })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || "No se pudo completar."); return j; }); });
  }
  function claveBytes(b64) {
    var s = atob((b64 + "===".slice((b64.length + 3) % 4)).replace(/-/g, "+").replace(/_/g, "/")), a = new Uint8Array(s.length);
    for (var i = 0; i < s.length; i++) a[i] = s.charCodeAt(i);
    return a;
  }
  var seguro = location.protocol === "https:" || location.hostname === "localhost" || location.hostname === "127.0.0.1";
  if (!seguro || !("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) {
    decir(seguro ? "Este navegador no admite notificaciones push. En iPhone, primero agrega la plataforma a la pantalla de inicio." :
      "Las notificaciones push necesitan una conexión segura (https).");
    return;
  }
  var reg = null;
  function mostrar(sub) {
    bOn.hidden = !!sub; bOff.hidden = !sub;
    if (Notification.permission === "denied") { decir("Bloqueaste las notificaciones para este sitio. Habilítalas en los ajustes del navegador."); bOn.hidden = true; return; }
    decir(sub ? "Activadas en este dispositivo." : "No están activadas en este dispositivo.");
  }
  navigator.serviceWorker.register("/sw.js").then(function (r) { reg = r; return navigator.serviceWorker.ready; })
    .then(function (r) { reg = r; return r.pushManager.getSubscription(); }).then(mostrar)
    .catch(function () { decir("No se pudo preparar el dispositivo para recibir notificaciones."); });
  bOn.addEventListener("click", function () {
    bOn.disabled = true; decir("Pidiendo permiso…");
    Notification.requestPermission().then(function (p) {
      if (p !== "granted") throw new Error("No diste permiso para mostrar notificaciones.");
      return fetch("/cuenta/push/clave", { credentials: "same-origin" }).then(function (r) { return r.json(); });
    }).then(function (j) {
      return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: claveBytes(j.clave) });
    }).then(function (sub) {
      return post("/cuenta/push/suscribir", sub.toJSON()).then(function () { return sub; });
    }).then(function (sub) { bOn.disabled = false; mostrar(sub); bProbar.hidden = false; setTimeout(function () { location.reload(); }, 900); })
      .catch(function (e) { bOn.disabled = false; decir(e.message || "No se pudo activar."); });
  });
  bOff.addEventListener("click", function () {
    reg.pushManager.getSubscription().then(function (sub) {
      if (!sub) return mostrar(null);
      return post("/cuenta/push/quitar", { endpoint: sub.endpoint }).then(function () { return sub.unsubscribe(); })
        .then(function () { mostrar(null); location.reload(); });
    }).catch(function (e) { decir(e.message); });
  });
  bProbar.addEventListener("click", function () {
    bProbar.disabled = true; decir("Enviando la prueba…");
    post("/cuenta/push/probar").then(function (j) {
      bProbar.disabled = false;
      var ok = j.resultados.filter(function (r) { return r.ok; }).length;
      decir(ok === j.resultados.length ? "Prueba enviada a " + ok + " dispositivo(s)." : "Llegó a " + ok + " de " + j.resultados.length + " dispositivos; los demás no respondieron.");
    }).catch(function (e) { bProbar.disabled = false; decir(e.message); });
  });
})();
