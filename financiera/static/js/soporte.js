/* Conversación de soporte en vivo: trae los mensajes nuevos cada pocos segundos mientras la página está a la vista y envía
   sin recargar. Las consultas automáticas llevan X-Sondeo: no cuentan como actividad, así la sesión vence igual por inactividad. */
(function () {
  "use strict";
  var hilo = document.querySelector("[data-sondeo]");
  if (!hilo || !window.fetch) return;
  var url = hilo.getAttribute("data-sondeo"), ultimo = parseInt(hilo.getAttribute("data-ultimo"), 10) || 0;
  var estado = hilo.getAttribute("data-estado"), lista = hilo.querySelector("[data-mensajes]");
  var visto = hilo.querySelector("[data-visto]"), online = hilo.querySelector("[data-en-linea]");
  var form = hilo.querySelector("form[data-chat]"), err = hilo.querySelector("[data-error]");
  var espera = 4000, timer = null, enCurso = false, activo = true;

  function alFondo() { return window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 160; }
  function agregar(m) {
    if (lista.querySelector('[data-id="' + m.id + '"]')) return;
    var d = document.createElement("div");
    d.className = "msg " + (m.del_equipo ? "equipo" : "cliente") + (m.mio ? " mio" : "") + " nuevo";
    d.setAttribute("data-id", m.id);
    var c = document.createElement("div"); c.className = "xs muted"; c.textContent = m.autor + " · " + m.ts;
    var p = document.createElement("p"); p.textContent = m.texto;
    d.appendChild(c); d.appendChild(p); lista.appendChild(d);
  }
  function programar() { clearTimeout(timer); if (activo) timer = setTimeout(sondear, espera); }
  function sondear() {
    if (document.hidden || enCurso) { programar(); return; }
    enCurso = true;
    fetch(url + "?desde=" + ultimo, { credentials: "same-origin", headers: { Accept: "application/json", "X-Sondeo": "1" } })
      .then(function (r) {
        if (r.redirected || r.status === 401 || r.status === 403 || r.status === 404) { activo = false; return null; }
        return r.ok ? r.json() : null;
      })
      .then(function (j) {
        if (!j) return;
        var abajo = alFondo(), nuevos = 0;
        (j.mensajes || []).forEach(function (m) { if (m.id > ultimo) { agregar(m); ultimo = m.id; nuevos++; } });
        if (nuevos) {
          espera = 3000;
          if (abajo) lista.lastElementChild.scrollIntoView({ block: "end", behavior: "smooth" });
        } else {
          espera = Math.min(Math.round(espera * 1.25), 15000);
        }
        if (visto) visto.hidden = !j.visto;
        if (online && "en_linea" in j) online.hidden = !j.en_linea;
        if (j.estado !== estado) {
          if (j.estado === "cerrada") { activo = false; location.reload(); return; }
          estado = j.estado;
          var pill = document.querySelector("[data-estado-pill] .pill");
          if (pill) { pill.className = "pill " + (j.estado_tono || ""); pill.textContent = j.estado_txt; }
        }
      })
      .catch(function () { espera = Math.min(espera * 2, 30000); })
      .then(function () { enCurso = false; programar(); });
  }
  document.addEventListener("visibilitychange", function () { if (!document.hidden && activo) { espera = 3000; sondear(); } });

  if (form) {
    var ta = form.querySelector("textarea"), boton = form.querySelector("[data-enviar]");
    form.addEventListener("submit", function (e) {
      if (e.submitter && e.submitter.name === "accion") return; // cerrar la consulta: envío normal
      e.preventDefault();
      if (!ta.value.trim()) { ta.focus(); return; }
      boton.disabled = true;
      if (err) err.hidden = true;
      fetch(location.pathname, { method: "POST", body: new FormData(form), credentials: "same-origin",
                                 headers: { "X-Requested-With": "fetch", Accept: "application/json" } })
        .then(function (r) { return r.json().catch(function () { return { error: r.status === 429 ? "Enviaste muchos mensajes seguidos. Espera un momento." : "No se pudo enviar. Revisa tu conexión e inténtalo de nuevo." }; }); })
        .then(function (j) {
          if (j && j.ok) { ta.value = ""; espera = 3000; clearTimeout(timer); enCurso = false; sondear(); }
          else if (err) { err.textContent = (j && j.error) || "No se pudo enviar."; err.hidden = false; }
        })
        .catch(function () { if (err) { err.textContent = "No se pudo enviar. Revisa tu conexión e inténtalo de nuevo."; err.hidden = false; } })
        .then(function () { boton.disabled = false; ta.focus(); });
    });
    ta.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); if (form.requestSubmit) form.requestSubmit(boton); else boton.click(); }
    });
  }
  programar();
})();
