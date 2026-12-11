"""v0.32 · Tiempos de respuesta del soporte."""
from datetime import timedelta

from financiera import db, soporte
from financiera.formato import f_duracion
from financiera.tiempo import ahora_dt, iso

from .conftest import cliente, usuario


def _consulta(u, cli, hace_min, respuestas=(), cerrar_en=None, categoria="cuenta"):
    """Consulta creada hace `hace_min` minutos; respuestas = [(minutos después, del_equipo, autor)]."""
    cid = soporte.crear(u, cli, categoria, "Consulta de prueba", "Texto de la consulta de prueba.")
    base = ahora_dt() - timedelta(minutes=hace_min)
    db.ejecutar("UPDATE consultas SET creada = ?, actualizada = ? WHERE id = ?", (iso(base), iso(base), cid))
    db.ejecutar("UPDATE consulta_mensajes SET ts = ? WHERE consulta_id = ?", (iso(base), cid))
    for despues, equipo, autor in respuestas:
        soporte.responder(cid, autor, "Respuesta de prueba", equipo)
        ts = iso(base + timedelta(minutes=despues))
        mid = db.uno("SELECT MAX(id) AS m FROM consulta_mensajes WHERE consulta_id = ?", (cid,))["m"]
        db.ejecutar("UPDATE consulta_mensajes SET ts = ? WHERE id = ?", (ts, mid))
    primera = db.uno("SELECT MIN(ts) AS t FROM consulta_mensajes WHERE consulta_id = ? AND del_equipo = 1", (cid,))["t"]
    db.ejecutar("UPDATE consultas SET primera_respuesta_ts = ? WHERE id = ?", (primera, cid))
    if cerrar_en is not None:
        soporte.cerrar(cid, usuario("op@x.com"), True)
        db.ejecutar("UPDATE consultas SET cerrada_ts = ? WHERE id = ?", (iso(base + timedelta(minutes=cerrar_en)), cid))
    return cid


def test_metricas_de_tiempos(ctx):
    laura, u = cliente("laura@x.com"), usuario("laura@x.com")
    op, cum = usuario("op@x.com"), usuario("cum@x.com")
    _consulta(u, laura, 600, [(30, True, op)], cerrar_en=120)
    _consulta(u, laura, 500, [(90, True, cum), (100, False, u), (160, True, op)], categoria="depositos")
    _consulta(u, laura, 400, [(300, True, op)])
    _consulta(u, laura, 20)                                                     # todavía esperando
    m = soporte.metricas(30)
    assert m["nuevas"] == 4 and m["respondidas"] == 3 and m["sin_respuesta"] == 1 and m["cerradas"] == 1
    assert round(m["primera_mediana"]) == 90 and m["dentro_objetivo_pct"] == 67          # 30 y 90 dentro de 240; 300 fuera
    assert round(m["respuesta_mediana"]) == 75                                           # esperas: 30, 90, 60, 300
    assert round(m["resolucion_mediana"]) == 120
    assert m["esperando_ahora"] == 1 and 19 <= m["espera_max_ahora"] <= 21 and m["fuera_objetivo_ahora"] == 0
    personas = {p["nombre"]: p for p in m["por_persona"]}
    assert personas["Oscar Operador"]["n"] == 3 and personas["Carla Cumplimiento"]["n"] == 1
    assert {c["categoria"] for c in m["por_categoria"]} == {"cuenta", "depositos"}


def test_pantallas_y_cliente_solo_ve_el_tiempo_con_datos_suficientes(nav, ctx):
    laura, u, op = cliente("laura@x.com"), usuario("laura@x.com"), usuario("op@x.com")
    _consulta(u, laura, 300, [(45, True, op)])
    _consulta(u, laura, 300)
    db.ejecutar("UPDATE consultas SET estado = 'abierta'")
    e = nav("op@x.com")
    html = e.get("/equipo/soporte").get_data(as_text=True)
    assert "Espera respuesta hace 5 h" in html and "pasó el objetivo" in html
    html = e.get("/equipo/soporte/tiempos?dias=7").get_data(as_text=True)
    assert "Primera respuesta · mediana" in html and "45 min" in html and "Oscar Operador" in html
    assert nav("laura@x.com").get("/equipo/soporte/tiempos").status_code in (302, 403)
    assert "respondimos la primera vez" not in nav("laura@x.com").get("/cliente/ayuda").get_data(as_text=True)
    for _ in range(soporte.MIN_PARA_PUBLICAR):
        _consulta(u, laura, 200, [(20, True, op)], cerrar_en=30)
    assert "respondimos la primera vez en 20 min" in nav("laura@x.com").get("/cliente/ayuda").get_data(as_text=True)


def test_la_respuesta_registra_la_primera_y_el_cierre(ctx):
    laura, u, op = cliente("laura@x.com"), usuario("laura@x.com"), usuario("op@x.com")
    cid = soporte.crear(u, laura, "cuenta", "Asunto válido", "Texto de la consulta.")
    soporte.responder(cid, u, "Más datos", False)
    assert db.uno("SELECT primera_respuesta_ts FROM consultas WHERE id = ?", (cid,))["primera_respuesta_ts"] is None
    soporte.responder(cid, op, "Hola", True)
    p1 = db.uno("SELECT primera_respuesta_ts FROM consultas WHERE id = ?", (cid,))["primera_respuesta_ts"]
    soporte.responder(cid, op, "Otra", True)
    assert db.uno("SELECT primera_respuesta_ts FROM consultas WHERE id = ?", (cid,))["primera_respuesta_ts"] == p1
    soporte.cerrar(cid, u, False)
    assert db.uno("SELECT cerrada_ts FROM consultas WHERE id = ?", (cid,))["cerrada_ts"]


def test_formato_de_duracion():
    assert [f_duracion(x) for x in (None, 0, 0.4, 45, 60, 125, 1440, 1500, 3000)] == \
        ["—", "0 min", "1 min", "45 min", "1 h", "2 h 5 min", "1 d", "1 d 1 h", "2 d 2 h"]
