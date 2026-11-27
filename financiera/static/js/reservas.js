/* Verificación de la prueba de pasivos en el navegador: recalcula la hoja y el camino hasta la raíz con SHA-256 (Web Crypto),
   sin pedir nada al servidor. Mismo algoritmo que financiera/reservas.py. */
(function () {
  "use strict";
  var boton = document.querySelector("[data-verificar-pasivos]"), datos = document.getElementById("prueba-datos");
  if (!boton || !datos) return;
  var salida = document.querySelector("[data-verif-resultado]");
  function hex(buf) { return Array.prototype.map.call(new Uint8Array(buf), function (x) { return x.toString(16).padStart(2, "0"); }).join(""); }
  function sha(t) { return crypto.subtle.digest("SHA-256", new TextEncoder().encode(t)).then(hex); }
  function canon(o) { return "{" + Object.keys(o).sort().map(function (k) { return JSON.stringify(k) + ":" + JSON.stringify(String(BigInt(o[k]))); }).join(",") + "}"; }
  function sumar(a, b) {
    var r = {}, ks = Object.keys(a).concat(Object.keys(b));
    ks.forEach(function (k) { r[k] = (BigInt(a[k] || 0) + BigInt(b[k] || 0)).toString(); });
    return r;
  }
  function paso(ok, texto) { var li = document.createElement("li"); li.className = ok ? "ok" : "mal"; li.textContent = texto; salida.appendChild(li); }
  boton.addEventListener("click", function () {
    if (!window.crypto || !crypto.subtle || typeof BigInt === "undefined") { salida.hidden = false; salida.textContent = ""; paso(false, "Este navegador no puede calcular SHA-256: descarga los datos y verifícalos con otro programa."); return; }
    var p = JSON.parse(datos.textContent);
    salida.hidden = false; salida.textContent = ""; boton.disabled = true;
    sha("hoja|" + p.nonce + "|" + canon(p.saldos)).then(function (hoja) {
      paso(hoja === p.hoja, hoja === p.hoja ? "Tu hoja coincide con tus saldos y tu secreto." : "Tu hoja no coincide con tus saldos.");
      var actual = { h: hoja, s: p.saldos }, cadena = Promise.resolve(), negativo = false;
      p.camino.forEach(function (c) {
        cadena = cadena.then(function () {
          Object.keys(c.sumas).forEach(function (k) { if (BigInt(c.sumas[k]) < BigInt(0)) negativo = true; });
          var izq = c.lado === "izq" ? { h: c.hash, s: c.sumas } : actual, der = c.lado === "izq" ? actual : { h: c.hash, s: c.sumas };
          return sha("nodo|" + izq.h + "|" + canon(izq.s) + "|" + der.h + "|" + canon(der.s)).then(function (h) { actual = { h: h, s: sumar(izq.s, der.s) }; });
        });
      });
      return cadena.then(function () {
        paso(!negativo, negativo ? "Un nodo del camino tiene un saldo negativo." : "Ningún nodo del camino tiene saldos negativos.");
        var raizOk = actual.h === p.raiz, totOk = canon(actual.s) === canon(p.totales);
        paso(raizOk, raizOk ? "La raíz calculada coincide con la publicada (" + p.camino.length + " pasos)." : "La raíz calculada NO coincide con la publicada.");
        paso(totOk, totOk ? "Los totales calculados coinciden con los publicados." : "Los totales calculados NO coinciden con los publicados.");
        if (hoja === p.hoja && !negativo && raizOk && totOk) paso(true, "Listo: tu saldo está incluido en el total publicado.");
      });
    }).catch(function () { paso(false, "No se pudo completar la verificación."); }).then(function () { boton.disabled = false; });
  });
})();
