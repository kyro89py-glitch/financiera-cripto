"""v0.31 · Fuentes de noticias con importación programada y prueba de pasivos (árbol de Merkle con sumas)."""
import json
import random

import pytest

from financiera import db, noticias, operaciones, reservas

from .conftest import cliente, usuario
from .test_v08 import _saldo, _verificar_pedro
from .test_v30_mercados import RSS


# ---------- fuentes de noticias ----------
def test_fuentes_registradas_e_importacion_programada(nav, ctx, monkeypatch):
    descargas = []

    def falsa(url):
        descargas.append(url)
        if "caido" in url:
            raise noticias.ErrorNoticia("No se pudo descargar el canal (URLError).")
        return RSS
    monkeypatch.setattr(noticias, "descargar", falsa)
    c = nav("cum@x.com")
    c.post("/equipo/noticias", {"accion": "fuente", "nombre": "Medio", "url": "https://medio.example/rss", "cada": "60"})
    c.post("/equipo/noticias", {"accion": "fuente", "nombre": "Repetido", "url": "https://medio.example/rss", "cada": "60"})
    c.post("/equipo/noticias", {"accion": "fuente", "nombre": "Inseguro", "url": "http://otro.example/rss", "cada": "60"})
    c.post("/equipo/noticias", {"accion": "fuente", "nombre": "Caído", "url": "https://caido.example/rss", "cada": "30"})
    assert [f["nombre"] for f in noticias.fuentes()] == ["Caído", "Medio"]
    assert nav("op@x.com").post("/equipo/noticias", {"accion": "fuente", "nombre": "X", "url": "https://x.example/rss"}).status_code == 403
    res = dict(noticias.importar_programadas())
    assert res["Medio"] == "2 nuevas, 1 omitidas" and res["Caído"].startswith("error")
    assert db.uno("SELECT COUNT(*) AS n FROM noticias WHERE estado = 'revision' AND fuente = 'Medio'")["n"] == 2
    assert noticias.importar_programadas() == []                                       # todavía no toca
    db.ejecutar("UPDATE fuentes_noticias SET ultima = '2000-01-01T00:00:00Z'")
    for _ in range(4):
        noticias.importar_programadas()
        db.ejecutar("UPDATE fuentes_noticias SET ultima = '2000-01-01T00:00:00Z'")
    caido = db.uno("SELECT * FROM fuentes_noticias WHERE nombre = 'Caído'")
    assert caido["activa"] == 0 and caido["fallos"] == 5                                # a los 5 fallos se pausa y se avisa
    assert db.uno("SELECT 1 FROM notificaciones WHERE texto LIKE '%Se pausó la importación de Caído%'")
    assert db.uno("SELECT fallos FROM fuentes_noticias WHERE nombre = 'Medio'")["fallos"] == 0
    html = c.get("/equipo/noticias").get_data(as_text=True)
    assert "Fuentes con importación programada" in html and "Pausada" in html
    fid = db.uno("SELECT id FROM fuentes_noticias WHERE nombre = 'Medio'")["id"]
    c.post("/equipo/noticias", {"accion": "quitar", "id": fid})
    assert [f["nombre"] for f in noticias.fuentes()] == ["Caído"]
    assert db.uno("SELECT COUNT(*) AS n FROM noticias WHERE fuente = 'Medio'")["n"] == 2   # lo importado se conserva


def test_canal_que_apunta_a_la_red_interna(ctx):
    for url in ("https://127.0.0.1/rss", "https://localhost/rss", "https://10.0.0.5/feed", "https://169.254.169.254/latest"):
        with pytest.raises(noticias.ErrorNoticia, match="red interna"):
            noticias.descargar(url)


# ---------- prueba de pasivos ----------
def test_arbol_con_sumas_y_caminos(ctx):
    rnd = random.Random(7)
    for n in (1, 2, 3, 5, 8, 13):
        hojas = []
        for i in range(n):
            s = {"USD": rnd.randint(1, 10 ** 6), "BTC": rnd.randint(0, 10 ** 8)}
            s = {k: v for k, v in s.items() if v}
            hojas.append((f"n{i}", s))
        niveles = reservas._niveles([(reservas.hash_hoja(nn, s), s) for nn, s in hojas])
        raiz, tot = niveles[-1][0]
        assert tot == {k: sum(s.get(k, 0) for _, s in hojas) for k in tot}
        for i, (nn, s) in enumerate(hojas):
            assert reservas.verificar(nn, s, reservas.camino(niveles, i), raiz, tot)[0]
        if n > 1:  # achicar una hoja o tocar un total se detecta
            nn, s = hojas[0]
            menos = dict(s, USD=s.get("USD", 0) - 1)
            assert not reservas.verificar(nn, menos, reservas.camino(niveles, 0), raiz, tot)[0]
            assert not reservas.verificar(nn, s, reservas.camino(niveles, 0), raiz, dict(tot, USD=tot["USD"] + 1))[0]


def test_corte_y_verificacion_del_cliente(nav, ctx):
    _verificar_pedro()
    laura, u = _saldo(250_000)
    operaciones.operar(laura, "BTC", "compra", 50_000, u)
    pedro = cliente("pedro@x.com")
    operaciones.aprobar(operaciones.solicitar_aporte(pedro, 120_000, "saldo", "T", None), usuario("op@x.com"))
    assert nav("laura@x.com").get("/cliente/prueba-de-pasivos").status_code == 200   # sin corte todavía
    a = nav("admin@x.com")
    assert nav("cum@x.com").post("/admin/prueba-de-pasivos").status_code == 403
    a.post("/admin/prueba-de-pasivos")
    corte = reservas.ultimo()
    assert corte["cuentas"] == 2 and reservas.control(corte)
    assert "Coincide con el libro" in a.get("/admin/prueba-de-pasivos").get_data(as_text=True)
    assert db.uno("SELECT 1 FROM bitacora WHERE accion = 'reservas.corte'")
    n = nav("laura@x.com")
    html = n.get("/cliente/prueba-de-pasivos").get_data(as_text=True)
    assert "prueba-datos" in html and "No es una prueba de reservas completa" in html and "reservas.js" in html
    p = json.loads(n.get(f"/cliente/prueba-de-pasivos/{corte['id']}.json").get_data(as_text=True))
    assert p["saldos"]["USD"] == str(200_000) and "BTC" in p["saldos"]
    assert reservas.verificar(p["nonce"], p["saldos"], p["camino"], p["raiz"], p["totales"]) == (True, "Tu saldo está incluido en el total publicado.")
    pp = json.loads(nav("pedro@x.com").get(f"/cliente/prueba-de-pasivos/{corte['id']}.json").get_data(as_text=True))
    assert pp["nonce"] != p["nonce"] and "laura" not in json.dumps(pp) and pp["raiz"] == p["raiz"]
    assert int(p["totales"]["USD"]) == 200_000 + 120_000
    # la página pública muestra raíz y totales, sin datos de clientes
    pub = nav().get("/prueba-de-pasivos").get_data(as_text=True)
    assert corte["raiz"] in pub and "Laura" not in pub and p["nonce"] not in pub and "pendiente de integración" in pub
    # los cambios posteriores no tocan el corte: la prueba sigue valiendo
    operaciones.operar(laura, "ETH", "compra", 10_000, u)
    p2 = json.loads(n.get(f"/cliente/prueba-de-pasivos/{corte['id']}.json").get_data(as_text=True))
    assert p2 == p and reservas.control(corte)
    assert nav("laura@x.com").get("/cliente/prueba-de-pasivos/999.json").status_code == 404
