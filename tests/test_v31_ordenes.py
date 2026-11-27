"""v0.31 · Stop dinámico, vencimiento de órdenes programadas y alertas por indicadores."""
from datetime import timedelta
from decimal import Decimal

import pytest

from financiera import alertas, db, operaciones, precios, programadas
from financiera.tiempo import ahora_dt, iso

from .conftest import cliente, usuario


def _fondear(ctx):
    cli = cliente("laura@x.com")
    opid = operaciones.solicitar_aporte(cli, 500000, None, "T-ord", None)
    operaciones.aprobar(opid, usuario("op@x.com"))
    return cliente("laura@x.com")


def _precio(activo, p):
    precios.registrar(activo, Decimal(str(p)), Decimal("0"), "pruebas")
    return precios.vigentes()


def test_stop_dinamico_de_venta_sigue_al_maximo(ctx):
    cli = _fondear(ctx)
    u = usuario("laura@x.com")
    _precio("ETH", 1000)
    operaciones.operar(cli, "ETH", "compra", 100000, u)
    oid = programadas.crear_trailing(cli, "ETH", "venta", "10", 50000, u)
    o = db.uno("SELECT * FROM programadas WHERE id = ?", (oid,))
    assert Decimal(o["precio"]) == Decimal("900") and o["origen"] == "trailing"
    assert programadas.nombre(o) == "Stop dinámico de venta (10 %)"
    programadas.revisar(_precio("ETH", 1200))                                  # sube: el stop sube
    o = db.uno("SELECT * FROM programadas WHERE id = ?", (oid,))
    assert Decimal(o["precio"]) == Decimal("1080") and Decimal(o["extremo"]) == Decimal("1200") and o["estado"] == "abierta"
    programadas.revisar(_precio("ETH", 1100))                                  # baja un poco: el stop no baja
    assert Decimal(db.uno("SELECT precio FROM programadas WHERE id = ?", (oid,))["precio"]) == Decimal("1080")
    assert programadas.revisar(_precio("ETH", 1075)) == (1, 0)                 # cae 10 % desde el máximo: vende
    assert db.uno("SELECT estado FROM programadas WHERE id = ?", (oid,))["estado"] == "ejecutada"


def test_stop_dinamico_de_compra_sigue_al_minimo(ctx):
    cli = _fondear(ctx)
    u = usuario("laura@x.com")
    _precio("SOL", 100)
    oid = programadas.crear_trailing(cli, "SOL", "compra", "5", 20000, u)
    programadas.revisar(_precio("SOL", 80))
    assert Decimal(db.uno("SELECT precio FROM programadas WHERE id = ?", (oid,))["precio"]) == Decimal("84")
    assert programadas.revisar(_precio("SOL", 83)) == (0, 0)
    assert programadas.revisar(_precio("SOL", 84.5)) == (1, 0)


def test_validaciones_y_ruta(nav, ctx):
    cli = _fondear(ctx)
    u = usuario("laura@x.com")
    for malo in ("0,1", "60", "abc"):
        with pytest.raises(operaciones.ErrorNegocio):
            programadas.crear_trailing(cli, "BTC", "compra", malo, 20000, u)
    n = nav("laura@x.com")
    n.post("/cliente/programadas", {"activo": "BTC", "lado": "compra", "tipo": "trailing", "trailing_pct": "3", "monto": "50", "vence": "7", "idem": "t1"})
    o = db.uno("SELECT * FROM programadas WHERE origen = 'trailing'")
    assert o and o["vence"] and o["vence"][:10] == iso(ahora_dt() + timedelta(days=7))[:10]
    h = n.get("/trading/BTC").get_data(as_text=True)
    assert "Stop dinámico de compra (3 %)" in h and "sigue el mínimo" in h and "vence" in h
    n.post("/cliente/programadas", {"activo": "BTC", "lado": "compra", "tipo": "limite", "precio": "1", "monto": "50", "vence": "13", "idem": "t2"})
    assert db.uno("SELECT COUNT(*) AS n FROM programadas")["n"] == 1                       # vencimiento fuera de la lista


def test_vencimiento_libera_y_avisa(ctx):
    cli = _fondear(ctx)
    u = usuario("laura@x.com")
    vig = _precio("BTC", 50000)
    oid = programadas.crear(cli, "BTC", "compra", Decimal("40000"), 30000, u, vence=iso(ahora_dt() + timedelta(days=1)))
    a, b = programadas.crear_oco(cli, "BTC", "compra", Decimal("45000"), Decimal("55000"), 20000, u, vence=iso(ahora_dt() + timedelta(days=1)))
    from financiera import cartera
    assert cartera.disponible(cli["id"])["USD"] < 500000 - 30000
    db.ejecutar("UPDATE programadas SET vence = '2000-01-01T00:00:00Z'")
    programadas.revisar(vig)
    est = {r["id"]: (r["estado"], r["nota"]) for r in db.todos("SELECT id, estado, nota FROM programadas")}
    assert all(e == ("cancelada", "Venció sin activarse") for e in est.values())
    assert cartera.disponible(cli["id"])["USD"] == 500000
    avisos = db.todos("SELECT texto FROM notificaciones WHERE usuario_id = ? AND texto LIKE 'Venció tu orden%'", (u["id"],))
    assert len(avisos) == 2                                                               # una por la orden y una por la OCO


def _historia(activo, valores):
    db.ejecutar("DELETE FROM precios_historial WHERE activo = ?", (activo,))
    base = ahora_dt() - timedelta(hours=len(valores))
    for i, v in enumerate(valores):
        db.ejecutar("INSERT INTO precios_historial (activo, precio, ts) VALUES (?, ?, ?)", (activo, str(v), iso(base + timedelta(hours=i, minutes=5))))


def test_indicadores_calculos():
    c = [float(x) for x in range(1, 31)]
    assert alertas._medias(c) == (sum(c[-7:]) / 7, sum(c[-25:]) / 25)
    assert alertas._rsi(c) == 100.0                                                   # solo subas
    assert alertas._rsi([10, 11, 10] * 6)                                              # mixto: valor entre 0 y 100
    assert alertas._medias([1.0] * 10) is None and alertas._rsi([1.0] * 5) is None


def test_alerta_cruce_alcista(nav, ctx):
    u = usuario("laura@x.com")
    _historia("ADA", [100 - i for i in range(40)])                                    # tendencia bajista: corta debajo
    aid = alertas.crear_indicador(u, "ADA", "cruce", "sube")
    assert db.uno("SELECT ref FROM alertas_precio WHERE id = ?", (aid,))["ref"] == "debajo"
    assert alertas.revisar_indicadores(forzar=True) == 0
    _historia("ADA", [100 - i for i in range(40)] + [60 + i * 6 for i in range(12)])  # rebote fuerte: la corta cruza arriba
    assert alertas.revisar_indicadores(forzar=True) == 1
    t = db.uno("SELECT texto FROM notificaciones WHERE usuario_id = ? ORDER BY id DESC LIMIT 1", (u["id"],))["texto"]
    assert "cruzó por encima" in t and "no una recomendación" in t
    assert alertas.revisar_indicadores(forzar=True) == 0                              # avisa una sola vez


def test_alerta_rsi_y_validaciones(nav, ctx):
    u = usuario("laura@x.com")
    _historia("DOT", [50 + (i % 2) for i in range(30)])
    with pytest.raises(operaciones.ErrorNegocio):
        alertas.crear_indicador(u, "DOT", "rsi", "sube", 99)
    with pytest.raises(operaciones.ErrorNegocio):
        alertas.crear_indicador(u, "DOT", "macd", "sube")
    _historia("XRP", [1, 2])
    with pytest.raises(operaciones.ErrorNegocio, match="historial"):
        alertas.crear_indicador(u, "XRP", "rsi", "baja")
    n = nav("laura@x.com")
    n.post("/cliente/alertas", {"activo": "DOT", "ind": "rsi:sube", "umbral": "70"})
    a = db.uno("SELECT * FROM alertas_precio WHERE tipo = 'rsi'")
    assert a and a["umbral"] == 70 and alertas.describir(a) == "RSI 14 (1 h) ≥ 70"
    assert "RSI 14 (1 h)" in n.get("/mercado/DOT").get_data(as_text=True)
    _historia("DOT", [50 + i for i in range(30)])                                     # sube sin parar: RSI 100
    assert alertas.revisar_indicadores(forzar=True) == 1
