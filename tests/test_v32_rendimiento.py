"""v0.32 · Rendimiento y robustez con volumen: sumas de unidades sin desbordar, valuación en lote igual a la puntual."""
import random

from financiera import cartera, conciliacion, db, reservas
from financiera.tiempo import ahora

from .conftest import cliente
from .test_v08 import _saldo

GRANDE = 9 * 10 ** 18          # cerca del máximo de un entero de SQLite (9,22 × 10^18)


def test_sumas_de_toda_la_casa_no_desbordan(nav, ctx):
    """Tres clientes con mucho SHIB: la suma pasa el máximo de 64 bits. Antes, /admin/precios y el panel daban error 500."""
    ids = [cliente("laura@x.com")["id"], cliente("pedro@x.com")["id"]]
    ids.append(db.ejecutar("INSERT INTO clientes (nombre, documento, tipo, perfil_riesgo, modelo, creado) VALUES "
                           "('Tercera', 'CI 3', 'persona', 'moderado', 'equilibrio', ?)", (ahora(),)).lastrowid)
    for cid in ids:
        db.ejecutar("INSERT INTO libro (cliente_id, activo, cantidad, concepto, ts) VALUES (?, 'SHIB', ?, 'compra', ?)", (cid, GRANDE, ahora()))
    db.ejecutar("INSERT INTO libro (cliente_id, activo, cantidad, concepto, ts) VALUES (?, 'SHIB', ?, 'compra', ?)", (ids[0], -12345, ahora()))
    exacto = 3 * GRANDE - 12345
    assert conciliacion.saldos_libro()["SHIB"] == exacto
    assert "SHIB" in cartera.activos_en_custodia()
    assert cartera.tenencias(ids[0])["SHIB"] == GRANDE - 12345
    casa = cartera.resumen_casa()
    assert casa["total"] > 0 and any(a["activo"] == "SHIB" for a in casa["activos"])
    assert cartera.serie_casa(7, 5)[-1][1] == casa["total"]
    corte = reservas.ultimo() or db.uno("SELECT * FROM reservas_cortes WHERE id = ?", (reservas.crear_corte(),))
    assert reservas.control(corte) and int(__import__("json").loads(corte["totales"])["SHIB"]) == exacto
    from financiera import respaldos
    assert respaldos._resumen(db.conexion())["saldos"]["SHIB"] == exacto
    a = nav("admin@x.com")
    for url in ("/admin/precios", "/admin/panel", "/admin/ejecucion", "/equipo/", "/equipo/conciliacion", "/mercado/SHIB"):
        assert a.get(url).status_code == 200, url


def test_valuador_da_lo_mismo_que_valor_en(ctx):
    laura, u = _saldo(500_000)
    from financiera import operaciones
    for i in range(12):
        operaciones.operar(laura, ("BTC", "ETH", "SOL")[i % 3], "compra" if i < 9 else "venta", 5_000 + i * 700 if i < 9 else 2_000, u)
    v = cartera.Valuador(laura["id"])
    momentos = [r["ts"] for r in db.todos("SELECT ts FROM libro WHERE cliente_id = ?", (laura["id"],))]
    momentos += ["2000-01-01T00:00:00Z", "2100-01-01T00:00:00Z", ahora()]
    for ts in random.Random(1).sample(momentos, len(momentos)):
        assert v.total(ts) == cartera.valor_en(laura["id"], ts)[0], ts
    assert v.tenencias(ahora()) == cartera.tenencias(laura["id"])


def test_lectura_rapida_de_fechas():
    from datetime import datetime, timezone

    from financiera.tiempo import FORMATO, leer
    for s in ("2026-12-11T15:04:05Z", "2000-01-01T00:00:00Z", "2099-12-31T23:59:59Z"):
        assert leer(s) == datetime.strptime(s, FORMATO).replace(tzinfo=timezone.utc)
    for malo in ("2026-13-01T00:00:00Z", "2026-12-11 15:04:05Z", "ayer"):
        try:
            leer(malo)
            raise AssertionError(malo)
        except ValueError:
            pass
