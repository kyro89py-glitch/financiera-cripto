/* Financiera Cripto: service worker. Guarda solo archivos públicos (estilos, scripts, íconos) y la página sin conexión.
   Nunca guarda páginas con datos de la cuenta: la navegación siempre va a la red. */
var VERSION = "fc-v4";
var ESTATICOS = ["/sin-conexion", "/static/css/app.css", "/static/js/app.js", "/static/js/escena3d.js", "/static/js/graficos.js",
                 "/static/fonts/inter-400.woff", "/static/fonts/inter-600.woff", "/static/fonts/inter-display-700.woff", "/static/img/marca.svg",
                 "/static/img/icono-192.png", "/static/manifest.webmanifest"];

self.addEventListener("install", function (e) {
  e.waitUntil(caches.open(VERSION).then(function (c) { return c.addAll(ESTATICOS); }).then(function () { return self.skipWaiting(); }));
});

self.addEventListener("activate", function (e) {
  e.waitUntil(caches.keys().then(function (ks) {
    return Promise.all(ks.filter(function (k) { return k !== VERSION; }).map(function (k) { return caches.delete(k); }));
  }).then(function () { return self.clients.claim(); }));
});

self.addEventListener("fetch", function (e) {
  var r = e.request;
  if (r.method !== "GET") return;
  var url = new URL(r.url);
  if (url.origin !== location.origin) return;
  if (r.mode === "navigate") {
    e.respondWith(fetch(r).catch(function () { return caches.match("/sin-conexion"); }));
    return;
  }
  if (url.pathname.indexOf("/static/") === 0) {
    // primero la red (los archivos llevan ?v=versión); sin conexión, lo guardado
    e.respondWith(fetch(r).then(function (resp) {
      var copia = resp.clone();
      if (resp.ok) caches.open(VERSION).then(function (c) { c.put(r, copia); });
      return resp;
    }).catch(function () { return caches.match(r, { ignoreSearch: true }); }));
  }
});

// Notificaciones push: el servidor manda el aviso cifrado; el navegador lo descifra y lo entrega aquí.
self.addEventListener("push", function (e) {
  var d = {};
  try { d = e.data ? e.data.json() : {}; } catch (err) { d = { b: e.data ? e.data.text() : "" }; }
  e.waitUntil(self.registration.showNotification(d.t || "Financiera Cripto", {
    body: d.b || "Tienes una novedad en tu cuenta.", icon: "/static/img/icono-192.png", badge: "/static/img/icono-192.png",
    tag: d.tag || "general", renotify: d.tag === "seguridad", data: { u: d.u || "/cuenta/avisos" }
  }));
});

self.addEventListener("notificationclick", function (e) {
  e.notification.close();
  var destino = new URL((e.notification.data && e.notification.data.u) || "/cuenta/avisos", location.origin);
  if (destino.origin !== location.origin) destino = new URL("/cuenta/avisos", location.origin);
  e.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(function (lista) {
    for (var i = 0; i < lista.length; i++) {
      if (new URL(lista[i].url).origin === location.origin && "focus" in lista[i]) { lista[i].navigate(destino.href); return lista[i].focus(); }
    }
    return self.clients.openWindow(destino.href);
  }));
});

// Si el navegador renueva la suscripción, se avisa al servidor para no perder los avisos.
self.addEventListener("pushsubscriptionchange", function (e) {
  e.waitUntil(fetch("/cuenta/push/clave", { credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function () { return null; }));
});
