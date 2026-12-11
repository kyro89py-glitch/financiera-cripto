"""Tenencias, valuación y ejecución de compras y ventas sobre el libro contable."""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from . import db, precios as precios_mod
from .dinero import valor_cent
from .tiempo import ahora, ahora_dt, iso, leer

COLOR_USD = "#94A3B8"


class ErrorCartera(Exception):
    pass


def info_activos():
    return {a["codigo"]: a for a in db.todos("SELECT * FROM activos ORDER BY orden")}


def bloqueado(cliente_id, excepto_programada=None, ten=None):
    """Saldo reservado por órdenes programadas abiertas por un monto fijo: {activo: unidades}. Una compra reserva los
    dólares; una venta, la cantidad equivalente al precio elegido. «Vender todo» no reserva: vende lo que haya."""
    from .dinero import unidades_por
    ten = ten if ten is not None else tenencias(cliente_id)
    out, grupos = defaultdict(int), {}
    for o in db.todos("SELECT * FROM programadas WHERE cliente_id = ? AND estado = 'abierta'", (cliente_id,)):
        if o["id"] == excepto_programada or o["todo"]:
            continue
        if o["lado"] == "compra":
            activo, u = "USD", o["monto_cent"]
        else:
            activo, u = o["activo"], o["cantidad"] if o["cantidad"] else unidades_por(o["monto_cent"], Decimal(o["precio"]))
        if o["grupo"]:
            # Una OCO reserva una sola vez: lo que pida la pata más exigente, porque solo una se va a ejecutar.
            grupos[(o["grupo"], activo)] = max(grupos.get((o["grupo"], activo), 0), u)
        else:
            out[activo] += u
    for (_, activo), u in grupos.items():
        out[activo] += u
    return {a: min(u, max(ten.get(a, 0), 0)) for a, u in out.items() if u}


def disponible(cliente_id, excepto_programada=None, ten=None):
    """Tenencias menos lo reservado: lo que se puede usar ya para comprar, vender, enviar o convertir."""
    ten = ten if ten is not None else tenencias(cliente_id)
    bloq = bloqueado(cliente_id, excepto_programada, ten)
    return {a: u - bloq.get(a, 0) for a, u in ten.items()}


def activos_en_custodia():
    """Monedas que algún cliente tiene hoy."""
    return [f["activo"] for f in db.todos(f"SELECT activo, {db.suma_unidades()} FROM libro WHERE activo != 'USD' GROUP BY activo"
                                          " ORDER BY activo") if db.unir(f) > 0]


def tenencias(cliente_id):
    filas = db.todos(f"SELECT activo, {db.suma_unidades()} FROM libro WHERE cliente_id = ? GROUP BY activo", (cliente_id,))
    return {f["activo"]: db.unir(f) for f in filas if db.unir(f)}


def posiciones(cliente_id, precios=None, ten=None):
    """Devuelve (filas, total_cent). Cada fila: activo, nombre, color, unidades, valor, peso, precio, cambio."""
    precios = precios if precios is not None else precios_mod.vigentes()
    ten = ten if ten is not None else tenencias(cliente_id)
    info = info_activos()
    filas, total = [], 0
    for a, u in ten.items():
        if not u:
            continue
        if a == "USD":
            filas.append({"activo": "USD", "nombre": "Saldo en dólares", "color": COLOR_USD, "unidades": u,
                          "valor": u, "precio": None, "cambio": None})
            total += u
            continue
        p = precios.get(a)
        v = valor_cent(a, u, p["precio"]) if p else 0
        filas.append({"activo": a, "nombre": info[a]["nombre"] if a in info else a,
                      "color": info[a]["color"] if a in info else COLOR_USD, "unidades": u, "valor": v,
                      "precio": p["precio"] if p else None, "cambio": p.get("cambio") if p else None})
        total += v
    filas.sort(key=lambda f: -f["valor"])
    for f in filas:
        f["peso"] = (f["valor"] / total) if total else 0
    return filas, total


def aportado_neto(cliente_id):
    """Dinero neto que entró a la cuenta: depósitos menos retiros, más lo recibido de otros clientes menos lo enviado
    (valuado en el momento de cada envío)."""
    f = db.uno("SELECT COALESCE(SUM(cantidad), 0) AS s FROM libro WHERE cliente_id = ? AND activo = 'USD'"
               " AND concepto IN ('deposito', 'pago_retiro')", (cliente_id,))
    t = db.uno("SELECT COALESCE(SUM(CASE WHEN a_cliente = ? THEN valor_cent ELSE -valor_cent END), 0) AS s FROM transferencias"
               " WHERE a_cliente = ? OR de_cliente = ?", (cliente_id, cliente_id, cliente_id))
    return f["s"] + t["s"]


def serie_tenencias(ten, dias=7, puntos=29):
    """Valor de las tenencias actuales a lo largo de los últimos días, con los precios de cada momento."""
    fin = ahora_dt()
    ini = fin - timedelta(days=dias)
    cripto = [a for a, u in ten.items() if a != "USD" and u]
    hist = precios_mod.historial(cripto, iso(ini))
    vig = precios_mod.vigentes()
    ptr = defaultdict(int)
    out = []
    for k in range(puntos):
        t = iso(ini + (fin - ini) * k / (puntos - 1))
        total = ten.get("USD", 0)
        for a in cripto:
            h = hist.get(a) or []
            while ptr[a] + 1 < len(h) and h[ptr[a] + 1][0] <= t:
                ptr[a] += 1
            p = h[ptr[a]][1] if h else (vig[a]["precio"] if a in vig else None)
            if p is not None:
                total += valor_cent(a, ten[a], p)
        out.append((t, total))
    return out


def grafico(serie, ancho=320, alto=120):
    if len(serie) < 2:
        return None
    vals = [v for _, v in serie]
    mn, mx = min(vals), max(vals)
    rango = (mx - mn) or 1
    pts = " ".join(f"{i / (len(vals) - 1) * ancho:.1f},{alto - 8 - (v - mn) / rango * (alto - 20):.1f}"
                   for i, v in enumerate(vals))
    return {"puntos": pts, "area": f"0,{alto} {pts} {ancho},{alto}", "ancho": ancho, "alto": alto,
            "min": mn, "max": mx, "sube": vals[-1] >= vals[0], "inicio": vals[0], "fin": vals[-1]}


def pesos_modelo(codigo):
    return [(f["activo"], f["peso_pb"]) for f in
            db.todos("SELECT activo, peso_pb FROM modelo_pesos WHERE modelo = ? ORDER BY peso_pb DESC, activo", (codigo,))]


def modelos():
    out = []
    for m in db.todos("SELECT * FROM modelos WHERE activo = 1 ORDER BY orden"):
        d = dict(m)
        d["pesos"] = pesos_modelo(m["codigo"])
        out.append(d)
    return out


def resumen_casa(precios=None):
    """Valor gestionado por activo, por cliente y por cartera modelo."""
    precios = precios if precios is not None else precios_mod.vigentes()
    info = info_activos()
    por_cliente = defaultdict(int)
    por_activo = defaultdict(int)
    for f in db.todos(f"SELECT cliente_id, activo, {db.suma_unidades()} FROM libro GROUP BY cliente_id, activo"):
        u = db.unir(f)
        if not u:
            continue
        if f["activo"] == "USD":
            v = u
        else:
            p = precios.get(f["activo"])
            v = valor_cent(f["activo"], u, p["precio"]) if p else 0
        por_cliente[f["cliente_id"]] += v
        por_activo[f["activo"]] += v
    total = sum(por_activo.values())
    activos_l = [{"activo": a, "nombre": info[a]["nombre"] if a in info else "Saldo en dólares",
                  "color": info[a]["color"] if a in info else COLOR_USD, "valor": v,
                  "peso": v / total if total else 0} for a, v in por_activo.items() if v]
    activos_l.sort(key=lambda x: -x["valor"])
    clientes = {c["id"]: c for c in db.todos("SELECT id, nombre, modelo FROM clientes")}
    por_modelo = defaultdict(int)
    for cid, v in por_cliente.items():
        por_modelo[clientes[cid]["modelo"]] += v
    return {"total": total, "activos": activos_l, "por_cliente": dict(por_cliente), "por_modelo": dict(por_modelo)}


# ---------- valuación en el pasado y estados de cuenta ----------
def tenencias_hasta(cliente_id, ts):
    filas = db.todos(f"SELECT activo, {db.suma_unidades()} FROM libro WHERE cliente_id = ? AND ts <= ? GROUP BY activo",
                     (cliente_id, ts))
    return {f["activo"]: db.unir(f) for f in filas if db.unir(f)}


def precio_en(activo, ts):
    f = db.uno("SELECT precio FROM precios_historial WHERE activo = ? AND ts <= ? ORDER BY ts DESC, id DESC LIMIT 1", (activo, ts))
    if not f:
        f = db.uno("SELECT precio FROM precios_historial WHERE activo = ? ORDER BY ts, id LIMIT 1", (activo,))
    if not f:
        f = db.uno("SELECT precio FROM precios WHERE activo = ?", (activo,))
    return Decimal(f["precio"]) if f else None


def valor_en(cliente_id, ts):
    """(total_cent, filas) del cliente en un momento dado, con los precios de ese momento."""
    ten = tenencias_hasta(cliente_id, ts)
    pr = {a: {"precio": precio_en(a, ts)} for a in ten if a != "USD"}
    pr = {a: p for a, p in pr.items() if p["precio"] is not None}
    filas, total = posiciones(cliente_id, pr, ten)
    return total, filas


class Valuador:
    """Valúa la cartera de un cliente en muchos momentos con pocas consultas: lee su libro una vez y la historia de
    precios de cada activo una vez, y responde cada momento en memoria. Da el mismo total que valor_en (mismas reglas
    de precio: el último registrado hasta ese momento; si no hay, el primero; si no hay historia, el vigente)."""

    def __init__(self, cliente_id):
        self.libro = db.todos("SELECT ts, activo, cantidad FROM libro WHERE cliente_id = ? ORDER BY ts, id", (cliente_id,))
        self._ts = [f["ts"] for f in self.libro]
        self._series = {}
        self._cache = {}
        # tenencias acumuladas cada PASO asientos: cada consulta suma como mucho PASO asientos desde el punto anterior
        self._puntos, ten = [{}], defaultdict(int)
        for i, f in enumerate(self.libro, 1):
            ten[f["activo"]] += f["cantidad"]
            if i % self.PASO == 0:
                self._puntos.append(dict(ten))

    PASO = 128

    def _serie(self, activo):
        if activo not in self._series:
            filas = db.todos("SELECT ts, precio FROM precios_historial WHERE activo = ? ORDER BY ts, id", (activo,))
            if filas:
                self._series[activo] = ([f["ts"] for f in filas], [Decimal(f["precio"]) for f in filas])
            else:
                f = db.uno("SELECT precio FROM precios WHERE activo = ?", (activo,))
                self._series[activo] = ([], [Decimal(f["precio"])] if f else [])
        return self._series[activo]

    def precio(self, activo, ts):
        from bisect import bisect_right
        tss, prs = self._serie(activo)
        if not prs:
            return None
        if not tss:
            return prs[0]
        i = bisect_right(tss, ts) - 1
        return prs[i] if i >= 0 else prs[0]

    def tenencias(self, ts):
        from bisect import bisect_right
        n = bisect_right(self._ts, ts)
        k = n // self.PASO
        ten = defaultdict(int, self._puntos[k])
        for f in self.libro[k * self.PASO:n]:
            ten[f["activo"]] += f["cantidad"]
        return {a: u for a, u in ten.items() if u}

    def total(self, ts):
        if ts not in self._cache:
            total = 0
            for a, u in self.tenencias(ts).items():
                if a == "USD":
                    total += u
                    continue
                p = self.precio(a, ts)
                total += valor_cent(a, u, p) if p is not None else 0
            self._cache[ts] = total
        return self._cache[ts]


def periodos_cliente(cliente):
    """Meses desde el alta del cliente hasta hoy, del más reciente al más antiguo, como 'AAAA-MM'."""
    from .formato import zona
    ini = leer(cliente["creado"]).astimezone(zona())
    fin = ahora_dt().astimezone(zona())
    out, a, m = [], fin.year, fin.month
    while (a, m) >= (ini.year, ini.month) and len(out) < 120:
        out.append(f"{a:04d}-{m:02d}")
        a, m = (a, m - 1) if m > 1 else (a - 1, 12)
    return out


def limites_periodo(periodo):
    """Inicio y fin (UTC, ISO) de un mes en la zona horaria del negocio. El fin nunca es posterior a ahora."""
    from datetime import datetime
    from .formato import zona
    a, m = (int(x) for x in periodo.split("-"))
    ini = datetime(a, m, 1, tzinfo=zona())
    fin = datetime(a + (m == 12), m % 12 + 1, 1, tzinfo=zona())
    fin_iso = min(iso(fin), ahora())
    return iso(ini), fin_iso, fin_iso < iso(fin)


def estado_cuenta(cliente, periodo):
    ini, fin, en_curso = limites_periodo(periodo)
    v_ini, _ = valor_en(cliente["id"], ini)
    v_fin, filas = valor_en(cliente["id"], fin)
    ops = db.todos("SELECT * FROM operaciones WHERE cliente_id = ? AND estado = 'liquidada' AND resuelto_ts > ? AND resuelto_ts <= ?"
                   " ORDER BY resuelto_ts, id", (cliente["id"], ini, fin))
    ordenes = {}
    for o in db.todos("SELECT * FROM ordenes WHERE cliente_id = ? AND ts > ? AND ts <= ? ORDER BY id", (cliente["id"], ini, fin)):
        ordenes.setdefault(o["operacion_id"], []).append(o)
    aportes = sum(o["liquidado_cent"] for o in ops if o["tipo"] == "aporte")
    retiros = sum(o["liquidado_cent"] for o in ops if o["tipo"] == "retiro")
    comisiones = sum(o["liquidado_cent"] for o in ops if o["tipo"] == "comision")
    from .transferencias import en_periodo
    recibido, enviado = en_periodo(cliente["id"], ini, fin)
    mercado = v_fin - v_ini - aportes + retiros + comisiones - recibido + enviado
    return {"periodo": periodo, "inicio": ini, "fin": fin, "en_curso": en_curso, "valor_inicial": v_ini, "valor_final": v_fin,
            "aportes": aportes, "retiros": retiros, "comisiones": comisiones, "mercado": mercado, "ops": ops,
            "recibido": recibido, "enviado": enviado,
            "transferencias": db.todos("SELECT t.*, d.nombre AS de_nombre, a.nombre AS a_nombre FROM transferencias t"
                                       " JOIN clientes d ON d.id = t.de_cliente JOIN clientes a ON a.id = t.a_cliente"
                                       " WHERE (t.a_cliente = ? OR t.de_cliente = ?) AND t.ts > ? AND t.ts <= ? ORDER BY t.ts",
                                       (cliente["id"], cliente["id"], ini, fin)),
            "ordenes": ordenes, "posiciones": filas}


def anios_cliente(cliente):
    from .formato import zona
    ini = leer(cliente["creado"]).astimezone(zona()).year
    return list(range(ahora_dt().astimezone(zona()).year, ini - 1, -1))


def certificado(cliente, anio):
    """Resumen anual de la cuenta para presentar a terceros: valores al inicio y al cierre, depósitos, retiros, envíos,
    comisiones y, por moneda, compras, ventas y resultado realizado (costo promedio). Todo sale del libro de la plataforma."""
    from datetime import datetime
    from .formato import zona
    from .transferencias import en_periodo
    ini = iso(datetime(anio, 1, 1, tzinfo=zona()))
    fin_anio = iso(datetime(anio + 1, 1, 1, tzinfo=zona()))
    # año en curso: cifras a la última hora en punto, así el certificado (y su huella) no cambia en cada recarga
    fin = min(fin_anio, iso(ahora_dt().replace(minute=0, second=0, microsecond=0)))
    cid = cliente["id"]
    v_ini, _ = valor_en(cid, ini)
    v_fin, filas = valor_en(cid, fin)
    ops = db.todos("SELECT tipo, liquidado_cent FROM operaciones WHERE cliente_id = ? AND estado = 'liquidada' AND tipo IN ('aporte', 'retiro', 'comision')"
                   " AND resuelto_ts > ? AND resuelto_ts <= ?", (cid, ini, fin))
    suma = lambda t: sum(o["liquidado_cent"] for o in ops if o["tipo"] == t)  # noqa: E731
    recibido, enviado = en_periodo(cid, ini, fin)
    por = {}
    for o in db.todos("SELECT activo, lado, cantidad, importe_cent, venue FROM ordenes WHERE cliente_id = ? AND ts > ? AND ts <= ?", (cid, ini, fin)):
        e = por.setdefault(o["activo"], {"activo": o["activo"], "n_compras": 0, "n_ventas": 0, "u_compradas": 0, "u_vendidas": 0,
                                         "compras": 0, "ventas": 0, "realizado": 0})
        k = "compras" if o["lado"] == "compra" else "ventas"
        e["n_" + k] += 1
        e["u_compradas" if k == "compras" else "u_vendidas"] += o["cantidad"]
        e[k] += o["importe_cent"]
    for a, k in costos(cid, desde=ini, hasta=fin).items():
        if a in por:
            por[a]["realizado"] = k["realizado"]
    venues = {r["venue"] for r in db.todos("SELECT DISTINCT venue FROM ordenes WHERE cliente_id = ? AND ts > ? AND ts <= ?", (cid, ini, fin))}
    aportes, retiros, comisiones = suma("aporte"), suma("retiro"), suma("comision")
    return {"anio": anio, "inicio": ini, "fin": fin, "en_curso": fin < fin_anio, "valor_inicial": v_ini, "valor_final": v_fin,
            "aportes": aportes, "retiros": retiros, "comisiones": comisiones, "recibido": recibido, "enviado": enviado,
            "mercado": v_fin - v_ini - aportes + retiros + comisiones - recibido + enviado,
            "monedas": sorted(por.values(), key=lambda e: -(e["compras"] + e["ventas"])), "posiciones": filas,
            "realizado": sum(e["realizado"] for e in por.values()), "venues": venues,
            "n_depositos": sum(1 for o in ops if o["tipo"] == "aporte"), "n_retiros": sum(1 for o in ops if o["tipo"] == "retiro")}


def serie_casa(dias=7, puntos=29):
    """Valor total gestionado a lo largo del tiempo: tenencias de cada momento por precios de cada momento."""
    fin = ahora_dt()
    ini = fin - timedelta(days=dias)
    # saldos al inicio = saldos de hoy (suma por el índice de saldos) menos lo asentado en el período; después se recorren
    # solo los asientos del período (antes se leía el libro entero en cada pedido)
    movs = db.todos("SELECT activo, cantidad, ts FROM libro WHERE ts > ? ORDER BY ts, id", (iso(ini),))
    ten = defaultdict(int, {f["activo"]: db.unir(f) for f in db.todos(f"SELECT activo, {db.suma_unidades()} FROM libro GROUP BY activo")})
    for m in movs:
        ten[m["activo"]] -= m["cantidad"]
    cripto = sorted(({a for a in ten} | {m["activo"] for m in movs}) - {"USD"})
    hist = precios_mod.historial(cripto, iso(ini))
    vig = precios_mod.vigentes()
    ptr, j, out = defaultdict(int), 0, []
    for k in range(puntos):
        t = iso(ini + (fin - ini) * k / (puntos - 1))
        while j < len(movs) and movs[j]["ts"] <= t:
            ten[movs[j]["activo"]] += movs[j]["cantidad"]
            j += 1
        total = ten.get("USD", 0)
        for a in cripto:
            if not ten.get(a):
                continue
            h = hist.get(a) or []
            while ptr[a] + 1 < len(h) and h[ptr[a] + 1][0] <= t:
                ptr[a] += 1
            p = h[ptr[a]][1] if h else (vig[a]["precio"] if a in vig else None)
            if p is not None:
                total += valor_cent(a, ten[a], p)
        out.append((t, total))
    return out


def rendimiento(cliente_id, total_actual=None):
    """Rentabilidad ponderada por tiempo: mide cómo rindió el dinero invertido sin que la distorsionen los aportes y
    retiros (encadena el resultado de cada tramo entre un movimiento y el siguiente). Las comisiones la reducen.
    Devuelve None si el cliente nunca invirtió."""
    filas = db.todos("SELECT tipo, liquidado_cent, resuelto_ts FROM operaciones WHERE cliente_id = ? AND estado = 'liquidada'"
                     " AND tipo IN ('aporte', 'retiro') ORDER BY resuelto_ts, id", (cliente_id,))
    if not filas and not db.uno("SELECT 1 FROM transferencias WHERE a_cliente = ?", (cliente_id,)):
        return None
    flujos = {}
    for f in filas:
        flujos[f["resuelto_ts"]] = flujos.get(f["resuelto_ts"], 0) + (f["liquidado_cent"] if f["tipo"] == "aporte" else -f["liquidado_cent"])
    for t in db.todos("SELECT ts, valor_cent, a_cliente FROM transferencias WHERE a_cliente = ? OR de_cliente = ?", (cliente_id, cliente_id)):
        flujos[t["ts"]] = flujos.get(t["ts"], 0) + (t["valor_cent"] if t["a_cliente"] == cliente_id else -t["valor_cent"])
    flujos = dict(sorted(flujos.items()))
    factor, previo = Decimal(1), 0
    val = Valuador(cliente_id)
    for ts, neto in flujos.items():
        despues = val.total(ts)
        if previo > 0:
            factor *= Decimal(max(despues - neto, 0)) / Decimal(previo)
        previo = despues
    if total_actual is None:
        _, total_actual = posiciones(cliente_id)
    if previo > 0:
        factor *= Decimal(total_actual) / Decimal(previo)
    desde = next(iter(flujos))
    vig = precios_mod.vigentes()
    btc0 = val.precio("BTC", desde)
    btc = float((vig["BTC"]["precio"] / btc0 - 1) * 100) if btc0 and "BTC" in vig else None
    from .tiempo import leer
    return {"twr": float((factor - 1) * 100), "desde": desde, "btc": btc, "dias": max(1, (ahora_dt() - leer(desde)).days)}


def desvio(filas, total, modelo):
    """Compara el peso actual de cada activo con el de la cartera modelo. Devuelve (filas, mayor_desvio_en_puntos)."""
    objetivo = {a: pb / 100 for a, pb in pesos_modelo(modelo)}
    actual = {f["activo"]: f for f in filas}
    info = info_activos()
    out = []
    for a in list(objetivo) + [x for x in actual if x not in objetivo]:
        f = actual.get(a)
        act = f["valor"] / total * 100 if f and total else 0.0
        obj = objetivo.get(a, 0.0)
        if act < 0.05 and not obj:
            continue
        out.append({"activo": a, "nombre": "Dólares sin invertir" if a == "USD" else info[a]["nombre"],
                    "color": f["color"] if f else info[a]["color"], "actual": act, "objetivo": obj, "dif": act - obj})
    return out, max((abs(x["dif"]) for x in out), default=0.0)


def costos(cliente_id, desde=None, hasta=None):
    """Costo y resultado por moneda con el método de costo promedio: cada compra (y cada moneda recibida de otro
    cliente, a su valor de ese momento) suma al costo; cada venta descarga el costo promedio y genera resultado realizado.
    Con desde/hasta (ISO) se recorre la historia hasta «hasta» y solo se suma el realizado de las ventas posteriores a «desde».
    Devuelve {activo: {"costo": centavos del saldo actual, "realizado": centavos}}."""
    eventos = []
    for o in db.todos("SELECT activo, lado, cantidad, importe_cent, ts, id FROM ordenes WHERE cliente_id = ?", (cliente_id,)):
        eventos.append((o["ts"], 0, o["id"], o["activo"], o["lado"], o["cantidad"], o["importe_cent"]))
    for t in db.todos("SELECT * FROM transferencias WHERE (a_cliente = ? OR de_cliente = ?) AND activo != 'USD'", (cliente_id, cliente_id)):
        eventos.append((t["ts"], 1, t["id"], t["activo"], "entra" if t["a_cliente"] == cliente_id else "sale", t["cantidad"], t["valor_cent"]))
    out = {}
    for ts, _, _, activo, lado, cant, importe in sorted(eventos):
        if hasta is not None and ts > hasta:
            break
        e = out.setdefault(activo, {"cantidad": 0, "costo": 0, "realizado": 0})
        if lado in ("compra", "entra"):
            e["cantidad"] += cant
            e["costo"] += importe
        elif e["cantidad"] > 0:
            fr = min(1.0, cant / e["cantidad"])
            base = round(e["costo"] * fr)
            if lado == "venta" and (desde is None or ts > desde):
                e["realizado"] += importe - base
            e["costo"] -= base
            e["cantidad"] = max(0, e["cantidad"] - cant)
    return out


RANGOS_PATRIMONIO = {"7D": (7, 84), "1M": (30, 90), "3M": (90, 90), "1A": (365, 122)}


def serie_patrimonio(cliente_id, dias, puntos):
    """Patrimonio real del cliente en el tiempo: lo que tenía en cada momento (según el libro) por los precios de ese
    momento. Incluye depósitos y retiros, a diferencia de serie_tenencias. Devuelve [(ts, valor_cent)]."""
    fin = ahora_dt()
    primero = db.uno("SELECT MIN(ts) AS ts FROM libro WHERE cliente_id = ?", (cliente_id,))["ts"]
    if not primero:
        return []
    from flask import g

    from .tiempo import leer
    ini = max(fin - timedelta(days=dias), leer(primero) - timedelta(hours=1)) if dias else leer(primero) - timedelta(hours=1)
    # el libro y la historia de precios se leen una vez por pedido aunque se pidan varios rangos (7 días, 1 mes…)
    memo = g.setdefault("_patrimonio", {})
    if cliente_id not in memo:
        asientos = db.todos("SELECT ts, activo, cantidad FROM libro WHERE cliente_id = ? ORDER BY ts, id", (cliente_id,))
        activos = sorted({a["activo"] for a in asientos if a["activo"] != "USD"})
        desde_todo = iso(leer(primero) - timedelta(hours=1) - timedelta(days=2))
        memo[cliente_id] = (asientos, activos, precios_mod.historial(activos, desde_todo) if activos else {})
    asientos, activos, hist = memo[cliente_id]
    ten, i, ptr, out = defaultdict(int), 0, defaultdict(int), []
    for k in range(puntos):
        t = iso(ini + (fin - ini) * k / (puntos - 1))
        while i < len(asientos) and asientos[i]["ts"] <= t:
            ten[asientos[i]["activo"]] += asientos[i]["cantidad"]
            i += 1
        total = ten.get("USD", 0)
        for a in activos:
            if not ten.get(a):
                continue
            h = hist.get(a) or []
            while ptr[a] + 1 < len(h) and h[ptr[a] + 1][0] <= t:
                ptr[a] += 1
            p = h[ptr[a]][1] if h else precio_en(a, t)
            if p is not None:
                total += valor_cent(a, ten[a], p)
        out.append((t, total))
    return out


def indicadores(cliente_id, filas, total, ten=None):
    """Indicadores del panel de inicio, todos calculados con datos propios (nada se inventa):
    resultado de mercado en 24 h, exposición a cripto, mayor posición y volatilidad anualizada de 30 días de la
    composición actual."""
    import math
    ten = ten if ten is not None else tenencias(cliente_id)
    vig = precios_mod.vigentes()
    hace24 = iso(ahora_dt() - timedelta(hours=24))
    estables = {a["codigo"] for a in db.todos("SELECT codigo FROM activos WHERE estable = 1")}
    mercado24 = 0
    for a, u in ten.items():
        if a == "USD" or not u or a not in vig:
            continue
        p0 = precio_en(a, hace24)
        if p0:
            mercado24 += valor_cent(a, u, vig[a]["precio"]) - valor_cent(a, u, p0)
    cripto = sum(f["valor"] for f in filas if f["activo"] != "USD" and f["activo"] not in estables)
    mayor = max((f for f in filas if f["valor"] > 0), key=lambda f: f["valor"], default=None)
    vol = None
    pesos = {f["activo"]: f["valor"] / total for f in filas if total and f["activo"] not in ("USD", *estables) and f["valor"] > 0}
    if pesos:
        dias = [iso(ahora_dt() - timedelta(days=d)) for d in range(30, -1, -1)]
        series = {a: [precio_en(a, t) for t in dias] for a in pesos}
        rets = []
        for k in range(1, len(dias)):
            r = 0.0
            for a, w in pesos.items():
                p0, p1 = series[a][k - 1], series[a][k]
                if p0 and p1:
                    r += w * (float(p1) / float(p0) - 1)
            rets.append(r)
        if len(rets) > 2:
            media = sum(rets) / len(rets)
            vol = math.sqrt(sum((x - media) ** 2 for x in rets) / (len(rets) - 1)) * math.sqrt(365) * 100
    return {"mercado24": mercado24, "base24": total - mercado24,
            "exposicion": cripto / total * 100 if total else 0,
            "mayor": (mayor["activo"], mayor["valor"] / total * 100) if mayor and total else None,
            "volatilidad": vol}
