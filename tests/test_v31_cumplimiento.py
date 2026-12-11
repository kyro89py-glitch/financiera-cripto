"""v0.31 · Reglas antilavado y permisos editables con control dual, expediente para el ROS y barrido de autorización de rutas."""
import re
from datetime import timedelta

import pytest

from financiera import antilavado as aml
from financiera import db, seguridad
from financiera.tiempo import ahora_dt, iso

from .conftest import cliente, usuario


def _ultima():
    return db.uno("SELECT * FROM autorizaciones ORDER BY id DESC LIMIT 1")


def _aportes(cid, montos):
    t = ahora_dt() - timedelta(days=2)
    for i, m in enumerate(montos):
        db.ejecutar("INSERT INTO operaciones (cliente_id, tipo, monto_cent, estado, creado) VALUES (?, 'aporte', ?, 'liquidada', ?)",
                    (cid, m, iso(t + timedelta(hours=i))))


def test_reglas_aml_cambian_solo_con_autorizacion(nav, ctx):
    pedro = cliente("pedro@x.com")
    _aportes(pedro["id"], [600_000, 600_000])                  # 2 depósitos de US$ 6.000: con la regla de 3 no alcanza
    aml.evaluar(pedro["id"])
    assert not db.uno("SELECT 1 FROM alertas_aml WHERE regla = 'fraccionamiento'")
    assert nav("op@x.com").get("/equipo/antilavado/reglas").status_code == 403
    c = nav("cum@x.com")
    html = c.get("/equipo/antilavado/reglas").get_data(as_text=True)
    assert "Fraccionamiento: cantidad de depósitos" in html and 'value="3"' in html
    c.post("/equipo/antilavado/reglas", {"frac_cantidad": "1", "motivo": "Prueba de límites"})   # fuera de rango
    assert db.uno("SELECT COUNT(*) AS n FROM autorizaciones")["n"] == 0
    c.post("/equipo/antilavado/reglas", {"frac_cantidad": "2", "frac_dias": "7", "motivo": "Evaluación de riesgo anual"})
    p = _ultima()
    assert p["accion"] == "reglas_aml" and p["estado"] == "pendiente" and "de 3 a 2" in p["resumen"] and "frac_dias" not in p["detalle"]
    assert aml.parametro("frac_cantidad") == 3
    c.post("/equipo/autorizaciones", {"id": p["id"], "decision": "aprobar"})          # quien pide no aprueba
    assert _ultima()["estado"] == "pendiente"
    nav("admin@x.com").post("/equipo/autorizaciones", {"id": p["id"], "decision": "aprobar"})
    assert _ultima()["estado"] == "ejecutada" and aml.parametro("frac_cantidad") == 2
    assert db.uno("SELECT 1 FROM bitacora WHERE accion = 'aml.regla_cambiada'")
    aml.evaluar(pedro["id"])
    assert db.uno("SELECT 1 FROM alertas_aml WHERE regla = 'fraccionamiento' AND cliente_id = ?", (pedro["id"],))
    assert "2 o más depósitos en 7 días" in c.get("/equipo/antilavado").get_data(as_text=True)


def test_expediente_para_el_reporte(nav, ctx):
    pedro = cliente("pedro@x.com")
    _aportes(pedro["id"], [2_000_000])
    aml.evaluar(pedro["id"])
    a = db.uno("SELECT * FROM alertas_aml WHERE regla = 'monto_alto'")
    url = f"/equipo/antilavado/alertas/{a['id']}/expediente"
    assert nav("op@x.com").get(url).status_code == 403
    assert nav("laura@x.com").get(url).status_code in (302, 403)
    c = nav("cum@x.com")
    assert f'href="{url}"' in c.get("/equipo/antilavado").get_data(as_text=True)
    html = c.get(url).get_data(as_text=True)
    assert "Borrador interno" in html and "SEPRELAD" in html and "CI 2" in html and "pedro@x.com" in html and "20.000" in html
    assert db.uno("SELECT 1 FROM bitacora WHERE accion = 'aml.expediente'")
    assert c.get("/equipo/antilavado/alertas/9999/expediente").status_code == 404


def test_matriz_de_permisos_editable_con_control_dual(nav, ctx):
    o = nav("op@x.com")
    assert o.get("/equipo/conciliacion").status_code == 403
    assert 'type="checkbox"' not in nav("cum@x.com").get("/admin/permisos").get_data(as_text=True)   # Cumplimiento solo ve
    assert nav("cum@x.com").post("/admin/permisos", {"motivo": "No debería"}).status_code == 403
    a = nav("admin@x.com")
    html = a.get("/admin/permisos").get_data(as_text=True)
    assert 'name="cumplimiento.ver|operador"' in html and 'name="permisos.editar|operador"' not in html
    form = {f"{p}|{r}": "1" for p, rs in seguridad.PERMISOS.items() for r in rs if r != "admin"}
    form["cumplimiento.ver|operador"] = "1"
    form["motivo"] = "Operaciones también ve cumplimiento"
    a.post("/admin/permisos", form)
    p = _ultima()
    assert p["accion"] == "permisos" and "cumplimiento.ver: +operador" in p["resumen"]
    assert o.get("/equipo/conciliacion").status_code == 403                    # todavía no
    nav("cum@x.com").post("/equipo/autorizaciones", {"id": p["id"], "decision": "aprobar"})
    assert _ultima()["estado"] == "ejecutada"
    assert o.get("/equipo/conciliacion").status_code == 200
    assert "modificado" in a.get("/admin/permisos").get_data(as_text=True)
    assert db.uno("SELECT 1 FROM bitacora WHERE accion = 'permisos.cambiados'")
    # quitar todo: Administración conserva sus permisos y los fijos no cambian
    a.post("/admin/permisos", {"motivo": "Quitar todo para probar"})
    nav("cum@x.com").post("/equipo/autorizaciones", {"id": _ultima()["id"], "decision": "aprobar"})
    assert _ultima()["estado"] == "ejecutada"
    assert o.get("/equipo/").status_code == 403 and a.get("/equipo/conciliacion").status_code == 200
    assert seguridad.puede("autorizaciones.resolver", usuario("cum@x.com"))


def test_permisos_fijos_no_se_cambian(ctx):
    from financiera import autorizaciones as aut
    with ctx.test_request_context():
        from flask import g
        g.usuario = usuario("admin@x.com")
        with pytest.raises(aut.ErrorAutorizacion, match="no se puede cambiar"):
            aut.solicitar("permisos", {"matriz": {"autorizaciones.resolver": ["admin"]}}, "Quitar a Cumplimiento", usuario("admin@x.com"))
        with pytest.raises(aut.ErrorAutorizacion):
            aut.solicitar("permisos", {"matriz": {"inventado": ["admin"]}}, "Permiso que no existe", usuario("admin@x.com"))


# ---------- barrido de autorización: ninguna ruta da error y cada área queda cerrada para quien no corresponde ----------
def _rutas(app):
    out = []
    for r in app.url_map.iter_rules():
        if "GET" not in r.methods or r.endpoint == "static":
            continue
        url = r.rule
        for a in r.arguments:
            valor = "BTC" if a in ("codigo", "activo", "moneda", "par") else "x" if a in ("ref", "slug", "nombre", "archivo", "usuario") else "1"
            url = re.sub(rf"<(?:[^:<>]+:)?{a}>", valor, url)
        out.append((r.endpoint, url))
    return out


@pytest.mark.parametrize("quien", [None, "laura@x.com", "op@x.com", "cum@x.com", "admin@x.com"])
def test_barrido_de_rutas(nav, ctx, quien):
    n = nav(quien) if quien else nav()
    for ep, url in _rutas(ctx):
        if ep in ("auth.salir",):
            continue
        r = n.get(url)
        assert r.status_code < 500, (quien, url, r.status_code)
        privado = url.startswith(("/equipo", "/admin"))
        if quien is None and (privado or url.startswith(("/cliente", "/cuenta"))):
            assert r.status_code in (302, 401, 403, 404), (url, r.status_code)
        if quien == "laura@x.com" and privado:
            assert r.status_code in (302, 403, 404), (url, r.status_code)
        if quien in ("op@x.com", "cum@x.com") and url.startswith("/admin") and r.status_code == 200:
            assert ep in ("admin.panel", "admin.permisos", "admin.reporte", "admin.ejecucion", "admin.estado") and quien == "cum@x.com", (quien, url)
