// Cobros con QR: copiar el enlace y leer códigos con la cámara o desde una foto (BarcodeDetector del navegador).
// Solo se aceptan enlaces de pago de esta misma plataforma: cualquier otro contenido se ignora.
(function () {
  "use strict";
  // copiar enlaces: lo resuelve app.js para todos los [data-copiar]
  var caja = document.querySelector("[data-escaner]");
  if (!caja) return;
  var estado = caja.querySelector("[data-escaner-estado]"), video = caja.querySelector("video"), base = caja.getAttribute("data-base");
  var det = null, flujo = null, activo = false;
  function decir(t) { estado.textContent = t; }
  function destino(texto) {
    try {
      var u = new URL(texto);
      if (u.origin !== new URL(base).origin || u.pathname.indexOf("/pagar/") !== 0) return null;
      return u.pathname + u.search;
    } catch (e) { return null; }
  }
  function leido(lista) {
    for (var i = 0; i < lista.length; i++) {
      var d = destino(lista[i].rawValue || "");
      if (d) { parar(); decir("Código leído. Abriendo el envío…"); location.href = d; return true; }
    }
    if (lista.length) decir("Ese código no es un cobro de esta plataforma.");
    return false;
  }
  function parar() { activo = false; if (flujo) flujo.getTracks().forEach(function (t) { t.stop(); }); flujo = null; }
  if (!("BarcodeDetector" in window)) {
    decir("Este navegador no puede leer códigos QR. Usa la cámara del teléfono o escribe el @usuario más abajo.");
    caja.querySelectorAll("[data-escaner-iniciar], [data-escaner-foto]").forEach(function (b) { (b.closest("label") || b).hidden = true; });
    return;
  }
  det = new window.BarcodeDetector({ formats: ["qr_code"] });
  function ciclo() {
    if (!activo) return;
    det.detect(video).then(function (r) { if (!leido(r)) setTimeout(ciclo, 250); }).catch(function () { setTimeout(ciclo, 500); });
  }
  caja.querySelector("[data-escaner-iniciar]").addEventListener("click", function () {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { decir("No hay acceso a la cámara en este navegador."); return; }
    navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false }).then(function (s) {
      flujo = s; video.srcObject = s; video.play(); activo = true; caja.classList.add("vivo"); decir("Buscando un código…"); ciclo();
    }).catch(function () { decir("No diste permiso para usar la cámara. Puedes leer el código desde una foto."); });
  });
  caja.querySelector("[data-escaner-foto]").addEventListener("change", function (e) {
    var f = e.target.files && e.target.files[0]; if (!f) return;
    createImageBitmap(f).then(function (img) { return det.detect(img); }).then(function (r) { if (!leido(r) && !r.length) decir("No encontramos un código en esa foto."); })
      .catch(function () { decir("No pudimos leer esa imagen."); });
  });
  window.addEventListener("pagehide", parar);
})();
