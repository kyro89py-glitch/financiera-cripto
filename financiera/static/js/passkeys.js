// Passkeys: crear una en este dispositivo (Seguridad) e ingresar con ella (Ingresar). El servidor verifica todo.
(function () {
  "use strict";
  if (!window.PublicKeyCredential || !navigator.credentials) return;
  var csrf = (document.querySelector("input[name=csrf]") || {}).value || "";
  function b2u(buf) { var s = "", b = new Uint8Array(buf); for (var i = 0; i < b.length; i++) s += String.fromCharCode(b[i]); return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""); }
  function u2b(t) { var s = atob((t + "===".slice((t.length + 3) % 4)).replace(/-/g, "+").replace(/_/g, "/")), a = new Uint8Array(s.length); for (var i = 0; i < s.length; i++) a[i] = s.charCodeAt(i); return a.buffer; }
  function post(url, datos) {
    return fetch(url, { method: "POST", credentials: "same-origin", body: JSON.stringify(datos || {}), headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf } })
      .then(function (r) { return r.json().then(function (j) { if (!r.ok) throw new Error(j.error || "No se pudo completar."); return j; }); });
  }
  function motivo(e) {
    if (e && e.name === "NotAllowedError") return "Se canceló o se venció el tiempo. Vuelve a intentarlo.";
    if (e && e.name === "InvalidStateError") return "Este dispositivo ya tiene una passkey para tu cuenta.";
    return (e && e.message) || "No se pudo completar.";
  }
  // ---- crear ----
  var alta = document.querySelector("[data-passkey-alta]");
  if (alta) {
    var est = alta.querySelector("[data-passkey-estado]"), btn = alta.querySelector("[data-passkey-crear]");
    btn.addEventListener("click", function () {
      var clave = document.getElementById("pk-clave").value, cod = document.getElementById("pk-codigo");
      if (!clave) { est.textContent = "Escribe tu contraseña para confirmar que eres tú."; return; }
      btn.disabled = true; est.textContent = "Siguiendo las indicaciones de tu dispositivo…";
      post("/cuenta/passkeys/opciones", { clave: clave, codigo: cod ? cod.value : "" }).then(function (o) {
        o.challenge = u2b(o.challenge); o.user.id = u2b(o.user.id);
        o.excludeCredentials = o.excludeCredentials.map(function (c) { return { type: c.type, id: u2b(c.id) }; });
        return navigator.credentials.create({ publicKey: o });
      }).then(function (c) {
        return post("/cuenta/passkeys", { nombre: document.getElementById("pk-nombre").value, credencial: {
          id: c.id, rawId: b2u(c.rawId), type: c.type,
          response: { clientDataJSON: b2u(c.response.clientDataJSON), attestationObject: b2u(c.response.attestationObject) } } });
      }).then(function () { est.textContent = "Passkey creada."; location.reload(); })
        .catch(function (e) { btn.disabled = false; est.textContent = motivo(e); });
    });
  }
  // ---- ingresar ----
  var ing = document.querySelector("[data-passkey-ingreso]");
  if (ing) {
    ing.hidden = false;
    var est2 = ing.querySelector("[data-passkey-estado]"), b2 = ing.querySelector("[data-passkey-entrar]");
    b2.addEventListener("click", function () {
      b2.disabled = true; est2.textContent = "Siguiendo las indicaciones de tu dispositivo…";
      post("/ingresar/passkey/opciones").then(function (o) {
        o.challenge = u2b(o.challenge);
        return navigator.credentials.get({ publicKey: o });
      }).then(function (c) {
        var r = c.response, sig = (document.querySelector("input[name=siguiente]") || {}).value || "";
        return post("/ingresar/passkey", { siguiente: sig, credencial: { id: c.id, rawId: b2u(c.rawId), type: c.type, response: {
          clientDataJSON: b2u(r.clientDataJSON), authenticatorData: b2u(r.authenticatorData), signature: b2u(r.signature),
          userHandle: r.userHandle ? b2u(r.userHandle) : null } } });
      }).then(function (j) { location.href = j.ir; })
        .catch(function (e) { b2.disabled = false; est2.textContent = motivo(e); });
    });
  }
})();
