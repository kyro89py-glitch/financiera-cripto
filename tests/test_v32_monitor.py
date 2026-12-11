"""v0.32 · Estado del sistema: chequeos internos, errores guardados y avisos solo cuando algo empeora."""
from datetime import timedelta

from financiera import db, monitor
from financiera.tiempo import ahora_dt, iso


def _por(lista):
    return {c["clave"]: c for c in lista}


def test_chequeos_basicos(ctx):
    c = _por(monitor.chequeos())
    assert c["base"]["estado"] == "ok" and c["precios"]["estado"] == "ok" and c["bitacora"]["estado"] == "ok"
    assert c["respaldos"]["estado"] == "aviso" and c["respaldos"]["valor"] == "nunca"           # en pruebas: aviso, en producción: falla
    assert c["correo"]["valor"].startswith("sin configurar") and c["cifrado"]["estado"] == "aviso"
    assert c["equipo_2fa"]["estado"] == "aviso" and c["errores"]["estado"] == "ok"
    db.ejecutar("UPDATE precios SET ts = '2000-01-01T00:00:00Z'")
    assert _por(monitor.chequeos())["precios"]["estado"] == "falla"


def test_aviso_solo_al_empeorar_y_al_normalizarse(ctx):
    def avisos():
        return db.uno("SELECT COUNT(*) AS n FROM notificaciones WHERE enlace = '/admin/estado'")["n"]
    monitor.vigilar()
    base = avisos()
    assert base >= 1                                                                            # los avisos iniciales (respaldos, cifrado…)
    monitor.vigilar()
    assert avisos() == base                                                                     # nada cambió: no se repite
    viejo = db.uno("SELECT MAX(ts) AS ts FROM precios")["ts"]
    db.ejecutar("UPDATE precios SET ts = '2000-01-01T00:00:00Z'")
    monitor.vigilar()
    assert avisos() == base + 1 and db.uno("SELECT 1 FROM notificaciones WHERE texto LIKE 'Falla: Precios en vivo%'")
    monitor.vigilar()
    assert avisos() == base + 1
    db.ejecutar("UPDATE precios SET ts = ?", (viejo,))
    monitor.vigilar()
    assert db.uno("SELECT 1 FROM notificaciones WHERE texto = 'Se normalizó: Precios en vivo.'")


def test_colas_atrasadas(ctx):
    viejo = iso(ahora_dt() - timedelta(days=3))
    db.ejecutar("INSERT INTO autorizaciones (accion, detalle, resumen, motivo, solicitada_por, solicitada, vence) VALUES "
                "('limites', '{}', 'x', 'prueba', 1, ?, ?)", (viejo, iso(ahora_dt() + timedelta(days=1))))
    c = _por(monitor.chequeos(con_bitacora=False))
    assert c["autorizaciones"]["estado"] == "aviso" and c["autorizaciones"]["valor"].startswith("1 ")
    assert "bitacora" not in c                                                 # sin revisión completa guardada todavía
    monitor.vigilar(con_bitacora=True)
    assert _por(monitor.chequeos(con_bitacora=False))["bitacora"]["detalle"].startswith("Revisada completa")


def test_errores_se_guardan_sin_datos_personales(nav, ctx):
    @ctx.route("/_falla_prueba")
    def _falla():
        raise ZeroDivisionError("detalle interno")
    ctx.config["PROPAGATE_EXCEPTIONS"] = False
    r = nav("laura@x.com").c.get("/_falla_prueba")
    assert r.status_code == 500
    e = db.uno("SELECT * FROM errores")
    assert e["tipo"] == "ZeroDivisionError" and e["ruta"] == "/_falla_prueba" and e["rid"] and "detalle interno" not in str(dict(e))
    assert _por(monitor.chequeos(con_bitacora=False))["errores"]["estado"] == "aviso"


def test_pantalla(nav, ctx):
    a = nav("admin@x.com")
    html = a.get("/admin/estado").get_data(as_text=True)
    assert "Estado del sistema" in html and "Precios en vivo" in html and "Errores recientes" in html
    a.post("/admin/estado")
    assert db.uno("SELECT 1 FROM bitacora WHERE accion = 'monitor.revisado'")
    assert nav("cum@x.com").get("/admin/estado").status_code == 200                              # Cumplimiento lo ve
    assert nav("op@x.com").get("/admin/estado").status_code == 403
    assert nav("laura@x.com").get("/admin/estado").status_code in (302, 403)
