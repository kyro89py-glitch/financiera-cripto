"""Alertas de precio: el usuario pide que le avisen cuando una moneda sube o baja hasta un precio."""
from decimal import Decimal

from . import db, notificaciones, operaciones
from .dinero import fmt_precio
from .tiempo import ahora

MAX_POR_USUARIO = 20


def crear(usuario, activo, precio, vigente):
    if not db.uno("SELECT 1 FROM activos WHERE codigo = ?", (activo,)):
        raise operaciones.ErrorNegocio("Esa moneda no está disponible.")
    if precio <= 0:
        raise operaciones.ErrorNegocio("Escribe un precio mayor que cero.")
    if vigente is None or precio == vigente:
        raise operaciones.ErrorNegocio("Elige un precio distinto del actual.")
    if db.uno("SELECT COUNT(*) AS n FROM alertas_precio WHERE usuario_id = ? AND disparada_ts IS NULL", (usuario["id"],))["n"] >= MAX_POR_USUARIO:
        raise operaciones.ErrorNegocio(f"Puedes tener hasta {MAX_POR_USUARIO} alertas activas.")
    sentido = "sube" if precio > vigente else "baja"
    return db.ejecutar("INSERT INTO alertas_precio (usuario_id, activo, sentido, precio, creado) VALUES (?, ?, ?, ?, ?)",
                       (usuario["id"], activo, sentido, str(precio), ahora())).lastrowid, sentido


def crear_variacion(usuario, activo, umbral, sentido):
    """Alerta cuando la variación de 24 horas llega a +umbral % (sube) o −umbral % (baja)."""
    if not db.uno("SELECT 1 FROM activos WHERE codigo = ?", (activo,)):
        raise operaciones.ErrorNegocio("Esa moneda no está disponible.")
    if sentido not in ("sube", "baja"):
        raise operaciones.ErrorNegocio("Elige si te avisamos cuando suba o cuando baje.")
    if not 0.5 <= umbral <= 90:
        raise operaciones.ErrorNegocio("Elige una variación entre 0,5 % y 90 %.")
    if db.uno("SELECT COUNT(*) AS n FROM alertas_precio WHERE usuario_id = ? AND disparada_ts IS NULL", (usuario["id"],))["n"] >= MAX_POR_USUARIO:
        raise operaciones.ErrorNegocio(f"Puedes tener hasta {MAX_POR_USUARIO} alertas activas.")
    return db.ejecutar("INSERT INTO alertas_precio (usuario_id, activo, sentido, precio, creado, tipo, umbral) VALUES (?, ?, ?, '0', ?, 'variacion', ?)",
                       (usuario["id"], activo, sentido, ahora(), float(umbral))).lastrowid


INDICADORES = {"cruce": "Cruce de medias (MA 7 y MA 25, velas de 1 hora)", "rsi": "RSI 14 (velas de 1 hora)"}
_ultima_revision = [0.0]


def cierres_horarios(activo, horas=240):
    """Último precio de cada hora, de las últimas `horas`, tomado del historial guardado por la plataforma."""
    from datetime import timedelta

    from . import precios
    from .tiempo import ahora_dt, iso
    hist = precios.historial([activo], iso(ahora_dt() - timedelta(hours=horas)))[activo]
    por_hora = {}
    for ts, p in hist:
        por_hora[ts[:13]] = float(p)
    return [por_hora[k] for k in sorted(por_hora)]


def _medias(c, corta=7, larga=25):
    if len(c) < larga:
        return None
    return sum(c[-corta:]) / corta, sum(c[-larga:]) / larga


def _rsi(c, n=14):
    if len(c) < n + 1:
        return None
    sube = baja = 0.0
    for a, b in zip(c[-n - 1:-1], c[-n:]):
        d = b - a
        sube += max(d, 0)
        baja += max(-d, 0)
    if baja == 0:
        return 100.0
    return 100 - 100 / (1 + sube / baja)


def estado_indicador(tipo, cierres):
    if tipo == "cruce":
        m = _medias(cierres)
        return None if m is None else ("encima" if m[0] > m[1] else "debajo")
    r = _rsi(cierres)
    return None if r is None else round(r, 1)


def crear_indicador(usuario, activo, tipo, sentido, umbral=None):
    """Cruce: «sube» = la media corta cruza por encima de la larga (alcista); «baja» = por debajo (bajista).
    RSI: «sube» = llega a `umbral` o más (sobrecompra, por defecto 70); «baja» = llega a `umbral` o menos (sobreventa, 30)."""
    import json as _json
    if not db.uno("SELECT 1 FROM activos WHERE codigo = ?", (activo,)):
        raise operaciones.ErrorNegocio("Esa moneda no está disponible.")
    if tipo not in INDICADORES or sentido not in ("sube", "baja"):
        raise operaciones.ErrorNegocio("Elige un indicador y una condición de la lista.")
    if db.uno("SELECT COUNT(*) AS n FROM alertas_precio WHERE usuario_id = ? AND disparada_ts IS NULL", (usuario["id"],))["n"] >= MAX_POR_USUARIO:
        raise operaciones.ErrorNegocio(f"Puedes tener hasta {MAX_POR_USUARIO} alertas activas.")
    estado = estado_indicador(tipo, cierres_horarios(activo))
    if estado is None:
        raise operaciones.ErrorNegocio(f"Todavía no hay suficiente historial de {activo} para calcular ese indicador.")
    if tipo == "rsi":
        umbral = float(umbral if umbral not in (None, "") else (70 if sentido == "sube" else 30))
        if not 5 <= umbral <= 95:
            raise operaciones.ErrorNegocio("Elige un nivel de RSI entre 5 y 95.")
    params = _json.dumps({"corta": 7, "larga": 25} if tipo == "cruce" else {"n": 14})
    return db.ejecutar("INSERT INTO alertas_precio (usuario_id, activo, sentido, precio, creado, tipo, umbral, params, ref)"
                       " VALUES (?, ?, ?, '0', ?, ?, ?, ?, ?)", (usuario["id"], activo, sentido, ahora(), tipo, umbral, params, str(estado))).lastrowid


def describir(a):
    if a["tipo"] == "cruce":
        return "Cruce alcista de medias 7/25 (1 h)" if a["sentido"] == "sube" else "Cruce bajista de medias 7/25 (1 h)"
    if a["tipo"] == "rsi":
        return f"RSI 14 (1 h) {'≥' if a['sentido'] == 'sube' else '≤'} {a['umbral']:g}"
    if a["tipo"] == "variacion":
        return f"Variación 24 h {'+' if a['sentido'] == 'sube' else '−'}{a['umbral']:g} %".replace(".", ",")
    return f"{'Sube a' if a['sentido'] == 'sube' else 'Baja a'} {fmt_precio(Decimal(a['precio']))}"


def revisar_indicadores(ts=None, forzar=False, cada=300):
    """Evalúa las alertas por indicador como mucho cada `cada` segundos (los indicadores son de velas de 1 hora)."""
    import time as _t
    if not forzar and _t.time() - _ultima_revision[0] < cada:
        return 0
    _ultima_revision[0] = _t.time()
    ts = ts or ahora()
    n, cache = 0, {}
    for a in db.todos("SELECT * FROM alertas_precio WHERE disparada_ts IS NULL AND tipo IN ('cruce', 'rsi')"):
        if a["activo"] not in cache:
            cache[a["activo"]] = cierres_horarios(a["activo"])
        estado = estado_indicador(a["tipo"], cache[a["activo"]])
        if estado is None:
            continue
        disparar = False
        if a["tipo"] == "cruce":
            objetivo = "encima" if a["sentido"] == "sube" else "debajo"
            disparar = a["ref"] != objetivo and estado == objetivo
            texto = (f"{a['activo']}: la media de 7 horas cruzó {'por encima' if objetivo == 'encima' else 'por debajo'} de la de 25 horas "
                     f"({'señal alcista' if objetivo == 'encima' else 'señal bajista'}).")
        else:
            disparar = (a["sentido"] == "sube" and estado >= a["umbral"]) or (a["sentido"] == "baja" and estado <= a["umbral"])
            texto = f"{a['activo']}: el RSI de 14 horas llegó a {estado:g}".replace(".", ",") + \
                f" ({'sobrecompra' if a['sentido'] == 'sube' else 'sobreventa'}; tu alerta: {a['umbral']:g})."
        if disparar:
            db.ejecutar("UPDATE alertas_precio SET disparada_ts = ?, ref = ? WHERE id = ?", (ts, str(estado), a["id"]))
            notificaciones.notificar(a["usuario_id"], texto + " Es un dato técnico, no una recomendación.", f"/trading/{a['activo']}", ts=ts,
                                     categoria="precios")
            n += 1
        elif str(estado) != a["ref"] and a["tipo"] == "cruce":
            db.ejecutar("UPDATE alertas_precio SET ref = ? WHERE id = ?", (str(estado), a["id"]))
    return n


def borrar(aid, usuario):
    db.ejecutar("DELETE FROM alertas_precio WHERE id = ? AND usuario_id = ? AND disparada_ts IS NULL", (aid, usuario["id"]))


def del_usuario(usuario_id, activo=None):
    sql, args = "SELECT * FROM alertas_precio WHERE usuario_id = ? AND disparada_ts IS NULL", [usuario_id]
    if activo:
        sql += " AND activo = ?"
        args.append(activo)
    return db.todos(sql + " ORDER BY activo, id", args)


def revisar(vigentes, ts=None):
    """Dispara las alertas alcanzadas con los precios dados. Cada alerta avisa una sola vez. Devuelve cuántas disparó."""
    ts = ts or ahora()
    n = 0
    for a in db.todos("SELECT * FROM alertas_precio WHERE disparada_ts IS NULL"):
        p = vigentes.get(a["activo"])
        if not p:
            continue
        if a["tipo"] in ("cruce", "rsi"):
            continue  # se revisan aparte, con velas de 1 hora
        if a["tipo"] == "variacion":
            cambio = float(p.get("cambio") or 0)
            if (a["sentido"] == "sube" and cambio >= a["umbral"]) or (a["sentido"] == "baja" and cambio <= -a["umbral"]):
                db.ejecutar("UPDATE alertas_precio SET disparada_ts = ? WHERE id = ?", (ts, a["id"]))
                pct = f"{abs(cambio):.1f}".replace(".", ",")
                umb = f"{a['umbral']:g}".replace(".", ",")
                notificaciones.notificar(a["usuario_id"], f"{a['activo']} {'sube' if cambio >= 0 else 'baja'} {pct} % en 24 horas"
                                         f" (tu alerta de variación: {umb} %).", f"/mercado/{a['activo']}", ts=ts, categoria="precios")
                n += 1
            continue
        objetivo, actual = Decimal(a["precio"]), Decimal(p["precio"])
        if (a["sentido"] == "sube" and actual >= objetivo) or (a["sentido"] == "baja" and actual <= objetivo):
            db.ejecutar("UPDATE alertas_precio SET disparada_ts = ? WHERE id = ?", (ts, a["id"]))
            notificaciones.notificar(a["usuario_id"], f"{a['activo']} {'subió' if a['sentido'] == 'sube' else 'bajó'} a "
                                     f"{fmt_precio(actual)} (tu alerta de precio: {fmt_precio(objetivo)}).", f"/mercado/{a['activo']}", ts=ts,
                                     categoria="precios")
            n += 1
    return n
