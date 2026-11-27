"""v0.31 · Cobros con QR, pedidos de dinero y agenda de destinatarios."""
import pytest

from financiera import cobros, db, qr

from .conftest import CLAVE, cliente, usuario
from .test_v08 import _saldo, _verificar_pedro


def _decodificar(texto):
    cv2 = pytest.importorskip("cv2")
    import numpy as np
    m = qr.matriz(texto)
    n, e = len(m), 6
    img = np.full(((n + 8) * e, (n + 8) * e), 255, np.uint8)
    for y, f in enumerate(m):
        for x, c in enumerate(f):
            if c:
                img[(y + 4) * e:(y + 5) * e, (x + 4) * e:(x + 5) * e] = 0
    return cv2.QRCodeDetector().detectAndDecode(img)[0]


@pytest.mark.parametrize("texto", ["a", "https://f.example/pagar/@lucia.f?m=12.50&c=Empanadas", "Ñ" * 30, "x" * 150, "z" * 213])
def test_qr_se_lee(texto):
    assert _decodificar(texto) == texto


def test_qr_demasiado_largo():
    with pytest.raises(qr.ErrorQR):
        qr.matriz("x" * 214)
    assert qr.svg("hola").startswith("<svg") and 'aria-label="Código QR"' in qr.svg("hola")


def test_pantalla_de_cobro_y_enlace(nav, ctx):
    n = nav("laura@x.com")
    n.post("/cuenta/datos", {"accion": "usuario", "usuario": "laurita"})
    h = n.get("/cliente/cobrar?m=12,50&c=Empanadas").get_data(as_text=True)
    assert "<svg class=\"qr\"" in h and "@laurita" in h and "/pagar/@laurita?m=12.50&amp;c=Empanadas" in h
    assert "laura@x.com" not in h.split('class="qr-marco"')[1].split("</div>")[0]
    assert _decodificar("http://localhost/pagar/@laurita?m=12.50&c=Empanadas")
    r = n.get("/cliente/cobrar/qr.svg?m=5")
    assert r.mimetype == "image/svg+xml" and b"<svg" in r.data
    assert "entre US$ 1" in n.get("/cliente/cobrar?m=0,5").get_data(as_text=True)
    # quien escanea: abre el envío precargado, sin mover nada
    p = nav("pedro@x.com")
    r = p.get("/pagar/@laurita?m=12.50&c=Empanadas")
    assert r.status_code == 302 and "/cliente/enviar?" in r.headers["Location"]
    h = p.get(r.headers["Location"]).get_data(as_text=True)
    assert 'value="@laurita"' in h and 'value="12,50"' in h and 'value="Empanadas"' in h
    assert db.uno("SELECT COUNT(*) AS n FROM transferencias")["n"] == 0
    # sin sesión: después de ingresar vuelve al mismo enlace con el monto
    r = nav().get("/pagar/@laurita?m=12.50")
    assert "siguiente=/pagar/@laurita?m%3D12.50" in r.headers["Location"].replace("%40", "@") or "m%3D12.50" in r.headers["Location"]
    assert nav("op@x.com").get("/pagar/@laurita").status_code == 302


def test_pedido_de_dinero_completo(nav, ctx):
    laura, u = _saldo()
    _verificar_pedro()
    p = nav("pedro@x.com")
    p.post("/cuenta/datos", {"accion": "usuario", "usuario": "pedrito"})
    p.post("/cliente/cobrar", {"destino": "laura@x.com", "monto": "20", "concepto": "Entradas del cine"})
    s = db.uno("SELECT * FROM solicitudes_pago")
    assert s["estado"] == "pendiente" and s["monto_cent"] == 2000 and s["a_cliente"] == laura["id"]
    p.post("/cliente/cobrar", {"destino": "laura@x.com", "monto": "20", "concepto": "Entradas del cine"})     # duplicado
    p.post("/cliente/cobrar", {"destino": "laura@x.com", "monto": "20", "concepto": "x"})                    # sin concepto
    assert db.uno("SELECT COUNT(*) AS n FROM solicitudes_pago")["n"] == 1
    n = nav("laura@x.com")
    assert db.uno("SELECT COUNT(*) AS n FROM notificaciones WHERE usuario_id = ? AND texto LIKE '%te pide US$ 20%'", (u["id"],))["n"] == 1
    h = n.get(f"/cliente/cobros/{s['id']}").get_data(as_text=True)
    assert "Entradas del cine" in h and "Pagar US$ 20,00" in h
    assert nav("cum@x.com").get(f"/cliente/cobros/{s['id']}").status_code in (302, 403, 404)
    h = n.get(f"/cliente/enviar?cobro={s['id']}").get_data(as_text=True)
    assert 'value="@pedrito"' in h and 'value="20,00"' in h and 'name="cobro"' in h and "Estás pagando el pedido" in h
    # otro monto o destinatario con el pedido: no
    r = n.post("/cliente/enviar", {"accion": "revisar", "destino": "@pedrito", "activo": "USD", "monto": "19", "cobro": s["id"], "idem": "c1"})
    assert "por el monto pedido" in r.get_data(as_text=True)
    r = n.post("/cliente/enviar", {"accion": "confirmar", "destino": "@pedrito", "activo": "USD", "monto": "20", "cobro": s["id"],
                                   "clave": CLAVE, "idem": "c2", "nota": "Entradas del cine"})
    assert r.status_code == 302
    s = db.uno("SELECT * FROM solicitudes_pago")
    assert s["estado"] == "pagada" and s["transferencia_id"]
    assert db.uno("SELECT valor_cent FROM transferencias WHERE id = ?", (s["transferencia_id"],))["valor_cent"] == 2000
    assert "Te pagaron el pedido" in db.uno("SELECT texto FROM notificaciones WHERE usuario_id = ? ORDER BY id DESC LIMIT 1",
                                            (usuario("pedro@x.com")["id"],))["texto"]
    r = n.get(f"/cliente/enviar?cobro={s['id']}")                                    # ya pagado: no se vuelve a pagar
    assert "ya no se puede pagar" in r.get_data(as_text=True)


def test_rechazar_cancelar_y_vencer(nav, ctx):
    laura, _ = _saldo()
    _verificar_pedro()
    p, n = nav("pedro@x.com"), nav("laura@x.com")
    p.post("/cliente/cobrar", {"destino": "laura@x.com", "monto": "5", "concepto": "Café"})
    p.post("/cliente/cobrar", {"destino": "laura@x.com", "monto": "6", "concepto": "Pan"})
    p.post("/cliente/cobrar", {"destino": "laura@x.com", "monto": "7", "concepto": "Leche"})
    a, b, c = [r["id"] for r in db.todos("SELECT id FROM solicitudes_pago ORDER BY id")]
    p.post(f"/cliente/cobros/{a}", {"accion": "rechazar"})            # quien cobra no puede rechazar
    n.post(f"/cliente/cobros/{a}", {"accion": "cancelar"})            # quien paga no puede cancelar
    assert db.uno("SELECT estado FROM solicitudes_pago WHERE id = ?", (a,))["estado"] == "pendiente"
    n.post(f"/cliente/cobros/{a}", {"accion": "rechazar"})
    p.post(f"/cliente/cobros/{b}", {"accion": "cancelar"})
    db.ejecutar("UPDATE solicitudes_pago SET vence = '2000-01-01T00:00:00Z' WHERE id = ?", (c,))
    estados = {r["id"]: r["estado"] for r in cobros.lista(cliente("laura@x.com")["id"])}
    assert estados == {a: "rechazada", b: "cancelada", c: "vencida"}


def test_agenda_de_contactos(nav, ctx):
    _saldo()
    _verificar_pedro()
    nav("pedro@x.com").post("/cuenta/datos", {"accion": "usuario", "usuario": "pedrito"})
    n = nav("laura@x.com")
    n.post("/cliente/contactos", {"destino": "pedro@x.com", "alias": "Pedro del trabajo"})
    n.post("/cliente/contactos", {"destino": "@pedrito", "alias": "Pedrito"})               # actualiza el alias
    n.post("/cliente/contactos", {"destino": "@nadie", "alias": "X"})
    ag = cobros.agenda(cliente("laura@x.com")["id"])
    assert [(k["alias"], k["ref"]) for k in ag] == [("Pedrito", "@pedrito")]
    h = n.get("/cliente/transferencias").get_data(as_text=True)
    assert "Tu agenda" in h and "Pedrito" in h and "pedro@x.com" not in h
    assert "Pedrito" in n.get("/cliente/enviar").get_data(as_text=True)
    assert cobros.agenda(cliente("pedro@x.com")["id"]) == []                                   # cada uno ve la suya
    nav("pedro@x.com").post("/cliente/contactos", {"accion": "borrar", "id": ag[0]["id"]})    # no puede borrar ajenos
    assert len(cobros.agenda(cliente("laura@x.com")["id"])) == 1
    n.post("/cliente/contactos", {"accion": "borrar", "id": ag[0]["id"]})
    assert cobros.agenda(cliente("laura@x.com")["id"]) == []


def test_escaner_habilita_camara_solo_ahi(nav):
    n = nav("laura@x.com")
    assert "camera=(self)" in n.get("/cliente/escanear").headers["Permissions-Policy"]
    assert "camera=()" in n.get("/cliente/cobrar").headers["Permissions-Policy"]
