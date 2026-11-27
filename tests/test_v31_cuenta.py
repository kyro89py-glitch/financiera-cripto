"""v0.31 · Límites personales, certificado anual y soporte en vivo."""
import json

import pytest

from financiera import autolimites, comprobantes, db, operaciones, transferencias

from .conftest import cliente, usuario
from .test_v08 import _saldo, _verificar_pedro


def _vencer_pendientes():
    db.ejecutar("UPDATE autolimites SET aplica = '2000-01-01T00:00:00Z' WHERE aplica IS NOT NULL")


def test_limite_personal_de_compras(nav, ctx):
    laura, u = _saldo(500_000)
    n = nav("laura@x.com")
    n.post("/cliente/limites", {"compras_dia": "100"})
    assert autolimites.leer(laura["id"])["compras_dia"]["valor"] == 10_000                  # bajar rige en el acto
    with pytest.raises(operaciones.ErrorNegocio, match="límite personal de compras por día"):
        operaciones.operar(laura, "BTC", "compra", 15_000, u)
    operaciones.operar(laura, "BTC", "compra", 8_000, u)
    with pytest.raises(operaciones.ErrorNegocio, match="te quedan US\\$ 20,00"):
        operaciones.operar(laura, "ETH", "compra", 3_000, u)
    operaciones.operar(laura, "BTC", "venta", 2_000, u)                                      # vender no tiene tope
    with pytest.raises(operaciones.ErrorNegocio, match="límite personal"):                   # la conversión no vende si la compra no entra
        operaciones.convertir(laura, "BTC", "ETH", 5_000, u)
    # subirlo espera 24 horas y se avisa
    n.post("/cliente/limites", {"compras_dia": "1000"})
    a = autolimites.leer(laura["id"])["compras_dia"]
    assert a["valor"] == 10_000 and a["pendiente"] and a["nuevo"] == 100_000
    html = n.get("/cliente/perfil").get_data(as_text=True)
    assert "Sube a US$ 1.000" in html and "Cancelar cambio" in html
    with pytest.raises(operaciones.ErrorNegocio):
        operaciones.operar(laura, "BTC", "compra", 5_000, u)
    assert db.uno("SELECT 1 FROM notificaciones WHERE usuario_id = ? AND texto LIKE '%rige en 24 horas%'", (u["id"],))
    _vencer_pendientes()
    operaciones.operar(laura, "BTC", "compra", 5_000, u)
    assert autolimites.leer(laura["id"])["compras_dia"]["valor"] == 100_000
    # quitarlo también espera; cancelar deja todo como estaba
    n.post("/cliente/limites", {"compras_dia": ""})
    assert autolimites.leer(laura["id"])["compras_dia"]["quitar"]
    n.post("/cliente/limites", {"cancelar": "compras_dia"})
    a = autolimites.leer(laura["id"])["compras_dia"]
    assert a["valor"] == 100_000 and not a["pendiente"]
    n.post("/cliente/limites", {"compras_dia": "abc"})
    assert autolimites.leer(laura["id"])["compras_dia"]["valor"] == 100_000
    acciones = [json.loads(r["detalle"])["texto"] for r in db.todos("SELECT detalle FROM bitacora WHERE accion = 'autolimite.cambiado'")]
    assert len(acciones) == 4 and any("Canceló" in t for t in acciones)


def test_limite_personal_de_envios_y_retiros(nav, ctx):
    _verificar_pedro()
    laura, u = _saldo(500_000)
    nav("laura@x.com").post("/cliente/limites", {"envios_dia": "50", "retiros_dia": "200"})
    with pytest.raises(transferencias.ErrorEnvio, match="límite personal de envíos"):
        transferencias.preparar(laura, "pedro@x.com", "USD", 6_000)
    assert transferencias.preparar(laura, "pedro@x.com", "USD", 5_000)["valor"] == 5_000
    operaciones.solicitar_retiro(laura, 15_000, u)
    with pytest.raises(operaciones.ErrorNegocio, match="límite personal de retiros"):
        operaciones.solicitar_retiro(laura, 6_000, u)
    # el límite de otro cliente no afecta
    assert autolimites.leer(cliente("pedro@x.com")["id"])["envios_dia"]["valor"] is None


def test_certificado_anual(nav, ctx, monkeypatch):
    from datetime import timedelta

    from financiera import cartera
    laura, u = _saldo(300_000)
    operaciones.operar(laura, "BTC", "compra", 100_000, u)
    operaciones.operar(laura, "BTC", "venta", 40_000, u)
    real = cartera.ahora_dt
    monkeypatch.setattr(cartera, "ahora_dt", lambda: real() + timedelta(hours=1))   # el año en curso se corta a la hora en punto
    n = nav("laura@x.com")
    r = n.get("/cliente/certificado")
    assert r.status_code == 302
    html = n.get(r.headers["Location"]).get_data(as_text=True)
    assert "Certificado de operaciones" in html and "CI 1" in html and "Operaciones del simulador" in html
    assert "BTC" in html and "Resultado realizado" in html and "no es un comprobante fiscal" in html
    assert n.get("/cliente/certificado/1999").status_code == 404
    emitidos = db.todos("SELECT detalle FROM bitacora WHERE accion = 'certificado.emitido'")
    assert len(emitidos) == 1
    n.get(r.headers["Location"])                                                            # recargar no duplica la emisión
    assert db.uno("SELECT COUNT(*) AS n FROM bitacora WHERE accion = 'certificado.emitido'")["n"] == 1
    d = json.loads(emitidos[0]["detalle"])
    assert d["codigo"] in html and d["huella"] in html
    # el equipo lo verifica; una huella cambiada no pasa
    assert comprobantes.verificar(d["codigo"], d["huella"])[0] == "valido"
    assert comprobantes.verificar(d["codigo"], "0000-0000-0000-0000")[0] == "no_coincide"
    v = nav("op@x.com").post("/equipo/verificar-comprobante", {"codigo": d["codigo"], "huella": d["huella"]}).get_data(as_text=True)
    assert "Certificado válido" in v
    # otro cliente no ve el de Laura y el equipo no lo emite desde el área de clientes
    assert nav("op@x.com").get(r.headers["Location"]).status_code in (302, 403)


def test_soporte_en_vivo(nav, ctx):
    n = nav("laura@x.com")
    n.post("/cliente/ayuda", {"categoria": "cuenta", "asunto": "No veo mi depósito", "texto": "Hice la transferencia ayer a la mañana."})
    q = db.uno("SELECT * FROM consultas ORDER BY id DESC LIMIT 1")
    html = n.get(f"/cliente/ayuda/{q['id']}").get_data(as_text=True)
    assert 'data-sondeo="/cliente/ayuda/' in html and "soporte.js" in html
    ultimo = db.uno("SELECT MAX(id) AS m FROM consulta_mensajes")["m"]
    j = n.get(f"/cliente/ayuda/{q['id']}/novedades.json?desde={ultimo}", headers={"X-Sondeo": "1"}).get_json()
    assert j["mensajes"] == [] and j["estado"] == "abierta" and j["visto"] is False and j["en_linea"] is False
    op = nav("op@x.com")
    op.get(f"/equipo/soporte/{q['id']}")                                                    # el equipo abre la conversación
    j = n.get(f"/cliente/ayuda/{q['id']}/novedades.json?desde={ultimo}").get_json()
    assert j["visto"] is True and j["en_linea"] is True
    r = op.post(f"/equipo/soporte/{q['id']}", {"texto": "Ya lo estamos revisando."}, headers={"X-Requested-With": "fetch"})
    assert r.get_json() == {"ok": True}
    j = n.get(f"/cliente/ayuda/{q['id']}/novedades.json?desde={ultimo}").get_json()
    assert [m["texto"] for m in j["mensajes"]] == ["Ya lo estamos revisando."]
    assert j["mensajes"][0]["autor"] == "Equipo de soporte" and j["estado"] == "respondida"
    r = n.post(f"/cliente/ayuda/{q['id']}", {"texto": ""}, headers={"X-Requested-With": "fetch"})
    assert r.status_code == 400 and "mensaje" in r.get_json()["error"]
    assert n.post(f"/cliente/ayuda/{q['id']}", {"texto": "Gracias"}, headers={"X-Requested-With": "fetch"}).get_json() == {"ok": True}
    je = op.get(f"/equipo/soporte/{q['id']}/novedades.json?desde=0").get_json()
    assert [m["mio"] for m in je["mensajes"]] == [False, True, False] and je["mensajes"][1]["autor"].startswith("Equipo · ")
    # nadie ve conversaciones ajenas
    assert nav("pedro@x.com").get(f"/cliente/ayuda/{q['id']}/novedades.json").status_code == 404
    assert n.get(f"/equipo/soporte/{q['id']}/novedades.json").status_code in (302, 403)


def test_consultas_automaticas_no_renuevan_la_sesion(nav, ctx):
    n = nav("laura@x.com")
    with n.c.session_transaction() as s:
        s["ult"] = s["ult"] - 600
        antes = s["ult"]
    n.get("/mercado/precios.json", headers={"X-Sondeo": "1"})
    with n.c.session_transaction() as s:
        assert s["ult"] == antes
    n.get("/cliente/")
    with n.c.session_transaction() as s:
        assert s["ult"] > antes
    ctx.config["INACTIVIDAD_MIN"] = 1
    with n.c.session_transaction() as s:
        s["ult"] = s["ult"] - 120
    n.get("/mercado/precios.json", headers={"X-Sondeo": "1"})                               # el sondeo no la salva
    assert n.get("/cliente/").status_code == 302
