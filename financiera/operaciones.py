"""Reglas de negocio de aportes y retiros: solicitud, doble firma, aprobación, rechazo y alertas."""
from flask import current_app

from . import auditoria, cartera, conciliacion, db, ejecucion, notificaciones, precios
from .dinero import fmt_usd, unidades_por, valor_cent
from .tiempo import ahora

ESTADOS_ABIERTOS = ("pendiente", "primera_firma")
RIESGO_MAX = {"conservador": 2, "moderado": 3, "arriesgado": 5}
NOMBRE_TIPO = {"aporte": "aporte", "retiro": "retiro", "comision": "comisión", "compra": "compra", "venta": "venta"}


class ErrorNegocio(Exception):
    pass


def _umbral(clave):
    from . import niveles
    return niveles.cent(clave) if clave in niveles.LIMITES else current_app.config[clave] * 100


def requiere_origen(op):
    return op["tipo"] == "aporte" and op["monto_cent"] >= _umbral("UMBRAL_ORIGEN_FONDOS_USD")


def requiere_doble_firma(op):
    return op["monto_cent"] >= _umbral("UMBRAL_DOBLE_FIRMA_USD")


def fuera_de_perfil(cliente, modelo):
    """True si la cartera tiene más riesgo que el que admite el perfil del cliente (evaluación de idoneidad)."""
    return modelo["riesgo"] > RIESGO_MAX.get(cliente["perfil_riesgo"], 5)


def _en_guaranies(monto_pyg, tipo):
    """(centavos de dólar, cambio aplicado) para un depósito hecho en guaraníes."""
    from . import guarani
    cambio = guarani.cambios()[tipo]
    if not cambio:
        raise ErrorNegocio("Por ahora no hay tipo de cambio cargado para operar en guaraníes. Usa dólares o consúltanos.")
    return guarani.a_usd_cent(monto_pyg, cambio), cambio


METODOS = {
    "transferencia": "Transferencia bancaria",
    "efectivo": "Efectivo en la oficina",
    "usdt": "USDT por red cripto",
}


def metodos(tipo="aporte"):
    """Métodos habilitados en la configuración. La transferencia siempre está; efectivo y USDT solo si hay datos
    cargados (dirección de la oficina o de la billetera), así nunca se ofrece un camino que no existe."""
    cfg = current_app.config
    out = {"transferencia": METODOS["transferencia"]}
    if cfg.get("OFICINA_DIRECCION"):
        out["efectivo"] = METODOS["efectivo"]
    if tipo == "aporte" and cfg.get("DEPOSITO_USDT_DIRECCION"):
        out["usdt"] = METODOS["usdt"]
    if tipo == "retiro" and cfg.get("RETIRO_USDT_REDES"):
        out["usdt"] = METODOS["usdt"]
    return out


def solicitar_aporte(cliente, monto, modelo, referencia, usuario, ts=None, acepta_riesgo=False, monto_pyg=None,
                     metodo="transferencia", solo_validar=False):
    """solo_validar=True hace todos los controles sin registrar nada (para la pantalla de revisión)."""
    if metodo not in metodos("aporte"):
        raise ErrorNegocio("Elige cómo vas a depositar.")
    if metodo == "usdt" and monto_pyg:
        raise ErrorNegocio("Los depósitos en USDT se acreditan en dólares.")
    cambio_pyg = None
    if monto_pyg:
        monto, cambio_pyg = _en_guaranies(monto_pyg, "deposito")
    minimo = _umbral("APORTE_MINIMO_USD")
    if monto < minimo:
        raise ErrorNegocio(f"El aporte mínimo es de {fmt_usd(minimo, 0)}.")
    solo_saldo = modelo in (None, "", "saldo")  # depósito que queda en dólares, para comprar monedas después
    m = None if solo_saldo else db.uno("SELECT * FROM modelos WHERE codigo = ? AND activo = 1", (modelo,))
    if not m and not solo_saldo:
        raise ErrorNegocio("Elige una cartera.")
    modelo = None if solo_saldo else modelo
    fuera = bool(m) and fuera_de_perfil(cliente, m)
    if fuera and not acepta_riesgo:
        raise ErrorNegocio(f"La cartera {m['nombre']} tiene más riesgo que tu perfil {cliente['perfil_riesgo']}. "
                           "Para continuar, confirma que entiendes y aceptas ese riesgo.")
    if solo_validar:
        return {"monto": monto, "cambio_pyg": cambio_pyg, "modelo": m, "fuera": fuera}
    ts = ts or ahora()
    with db.transaccion() as c:
        cur = c.execute(
            "INSERT INTO operaciones (cliente_id, tipo, monto_cent, modelo, referencia, estado, creado, creado_por, fuera_perfil,"
            " monto_pyg, cambio_pyg, metodo) VALUES (?, 'aporte', ?, ?, ?, 'pendiente', ?, ?, ?, ?, ?, ?)",
            (cliente["id"], monto, modelo, (referencia or "").strip()[:80] or None, ts, usuario["id"] if usuario else None,
             1 if fuera else 0, monto_pyg or None, cambio_pyg, metodo),
        )
        opid = cur.lastrowid
        extra = " Confirmó que acepta un riesgo mayor al de su perfil." if fuera else ""
        auditoria.registrar("operacion.solicitada", f"operacion:{opid}",
                            {"texto": f"{cliente['nombre']} solicitó un aporte de {fmt_usd(monto)} "
                                      + (f"a la cartera {m['nombre']}.{extra}" if m else "a su saldo en dólares."),
                             "tipo": "aporte", "monto_cent": monto, "fuera_perfil": fuera}, usuario=usuario, ts=ts)
        _avisar_equipo(f"{cliente['nombre']} solicitó un aporte de {fmt_usd(monto)}.", opid, usuario, ts)
    from . import antilavado
    antilavado.evaluar(cliente["id"])
    return opid


def operar(cliente, activo, lado, monto_cent, usuario, todo=False, ts=None, precios_usar=None, excepto_programada=None):
    """Compra o venta de una moneda por cuenta del cliente, contra su saldo en dólares. Se ejecuta en el momento, sin
    aprobación del equipo, porque no entra ni sale dinero de la casa. Devuelve (id, 'liquidada' | 'incompleta')."""
    ts = ts or ahora()
    if lado not in ("compra", "venta"):
        raise ErrorNegocio("Elige comprar o vender.")
    a = db.uno("SELECT * FROM activos WHERE codigo = ?", (activo,))
    if not a or (lado == "compra" and not a["habilitado"]):
        raise ErrorNegocio("Esa moneda no está disponible.")
    if cliente["kyc_estado"] != "verificado":
        raise ErrorNegocio("Para comprar y vender primero tenemos que verificar tu identidad. Revisa tu perfil.")
    from . import antilavado
    if antilavado.bloqueado(cliente["id"]):
        raise ErrorNegocio("Tu cuenta está en revisión de cumplimiento. Escríbenos desde Ayuda si necesitas más información.")
    if ejecucion.pausada():
        raise ErrorNegocio("Las operaciones están en pausa por un control de seguridad. Vuelve a intentar más tarde.")
    maximo = _umbral("ORDEN_MAXIMA_USD")
    ten = cartera.tenencias(cliente["id"])
    bloq = cartera.bloqueado(cliente["id"], excepto_programada, ten)
    if precios_usar is None:
        try:
            precios.exigir_frescura([activo])
        except precios.ErrorPrecio:
            raise ErrorNegocio(f"El precio de {activo} no está actualizado. Vuelve a intentarlo en unos minutos.") from None
    pr = precios_usar if precios_usar is not None else precios.vigentes()
    cantidad = None
    if lado == "venta":
        tengo = ten.get(activo, 0) - bloq.get(activo, 0)
        if tengo <= 0:
            if bloq.get(activo):
                raise ErrorNegocio(f"Todo tu {activo} está reservado en órdenes programadas. Cancela alguna para vender.")
            raise ErrorNegocio(f"No tienes {activo} para vender.")
        cantidad = tengo if todo else min(tengo, unidades_por(monto_cent, pr[activo]["precio"]))
        if not todo and monto_cent > valor_cent(activo, tengo, pr[activo]["precio"]):
            raise ErrorNegocio(f"Tienes {fmt_usd(valor_cent(activo, tengo, pr[activo]['precio']))} en {activo}"
                               + (" disponibles (el resto está reservado en órdenes)" if bloq.get(activo) else "")
                               + "; no puedes vender más que eso.")
        monto_cent = max(1, valor_cent(activo, cantidad, pr[activo]["precio"]))
    elif bloq.get("USD") and monto_cent > ten.get("USD", 0) - bloq["USD"]:
        raise ErrorNegocio(f"Tienes {fmt_usd(max(ten.get('USD', 0) - bloq['USD'], 0))} disponibles: el resto de tu saldo está "
                           "reservado en órdenes programadas.")
    elif monto_cent > 0 and ten.get(activo, 0) + unidades_por(monto_cent, pr[activo]["precio"]) > 9 * 10 ** 18:
        raise ErrorNegocio("Esa cantidad supera el máximo que podemos registrar para una moneda.")
    if monto_cent <= 0:
        raise ErrorNegocio("Escribe un monto mayor que cero.")
    if monto_cent > maximo:
        raise ErrorNegocio(f"El máximo por orden es de {fmt_usd(maximo, 0)}. Para montos mayores, contáctanos.")
    if lado == "compra":
        _autolimite(cliente, "compras_dia", monto_cent)
    op = {"id": None, "cliente_id": cliente["id"], "tipo": lado, "monto_cent": monto_cent, "activo": activo,
          "cantidad_pedida": cantidad, "modelo": None}
    try:
        plan = ejecucion.planificar(op, cliente, pr)
        with db.transaccion() as c:
            cur = c.execute("INSERT INTO operaciones (cliente_id, tipo, monto_cent, activo, cantidad_pedida, estado, creado, creado_por)"
                            " VALUES (?, ?, ?, ?, ?, 'pendiente', ?, ?)",
                            (cliente["id"], lado, monto_cent, activo, cantidad, ts, usuario["id"] if usuario else None))
            op = c.execute("SELECT * FROM operaciones WHERE id = ?", (cur.lastrowid,)).fetchone()
            ejecucion.registrar_plan(c, op, plan, usuario, ts, usd_reservado=bloq.get("USD", 0) if lado == "compra" else 0)
        resultado = ejecucion.continuar(op["id"], usuario, ts, precios_usar)
    except ejecucion.ErrorEjecucion as e:
        raise ErrorNegocio(str(e)) from None
    if resultado != "liquidada":
        _avisar_equipo(f"La {lado} de {activo} de {cliente['nombre']} (orden #{op['id']}) quedó con la ejecución incompleta.",
                       op["id"], usuario, ts)
    return op["id"], resultado


def convertir(cliente, de, a, monto_cent, usuario, todo=False, ts=None, precios_usar=None):
    """Convierte una moneda en otra en un paso: vende `de` y compra `a` con lo obtenido. Con USD de un lado es una compra
    o una venta simple. Devuelve un texto con el resultado."""
    if de == a:
        raise ErrorNegocio("Elige dos monedas distintas.")
    if de == "USD":
        operar(cliente, a, "compra", monto_cent, usuario, ts=ts, precios_usar=precios_usar)
        return f"Compraste {a} por {fmt_usd(monto_cent)}."
    if a != "USD":  # antes de vender, que la compra posterior no choque con el límite personal del cliente
        estimado = monto_cent
        if todo:
            pr = precios_usar if precios_usar is not None else precios.vigentes()
            disp = cartera.disponible(cliente["id"]).get(de, 0)
            estimado = valor_cent(de, disp, pr[de]["precio"]) if de in pr else 0
        _autolimite(cliente, "compras_dia", estimado)
    opid, r = operar(cliente, de, "venta", monto_cent, usuario, todo=todo, ts=ts, precios_usar=precios_usar)
    if r != "liquidada":
        raise ErrorNegocio(f"La venta de {de} quedó en proceso; la conversión continúa cuando el equipo la complete.")
    obtenido = db.uno("SELECT liquidado_cent FROM operaciones WHERE id = ?", (opid,))["liquidado_cent"]
    if a == "USD":
        return f"Vendiste {de} y recibiste {fmt_usd(obtenido)} en tu saldo."
    try:
        operar(cliente, a, "compra", obtenido, usuario, ts=ts, precios_usar=precios_usar)
    except ErrorNegocio as e:
        raise ErrorNegocio(f"Se vendió {de} por {fmt_usd(obtenido)}, pero no se pudo comprar {a}: {e} "
                           "El dinero quedó en tu saldo en dólares.") from None
    return f"Convertiste {fmt_usd(obtenido)} de {de} a {a}."


def _autolimite(cliente, clave, monto_cent):
    from . import autolimites
    try:
        autolimites.exigir(cliente["id"], clave, monto_cent)
    except autolimites.ErrorAutolimite as e:
        raise ErrorNegocio(str(e)) from None


def _avisar_equipo(texto, opid, usuario, ts):
    notificaciones.notificar_rol(("operador", "admin"), texto, f"/equipo/operaciones/{opid}",
                                 excepto=usuario["id"] if usuario else None, ts=ts)


def reservado_cent(cliente_id, pr=None):
    """Valor en dólares de lo reservado por órdenes programadas."""
    pr = pr or precios.vigentes()
    return sum(u if a == "USD" else (valor_cent(a, u, pr[a]["precio"]) if a in pr else 0)
               for a, u in cartera.bloqueado(cliente_id).items())


def comision_operacion_pct():
    """Comisión por compra o venta que se descuenta en la ejecución (la cobra el exchange o el simulador)."""
    from decimal import Decimal
    from . import exchange
    if exchange.modo() == "binance":
        return Decimal(str(current_app.config.get("COMISION_EXCHANGE_PCT", "0.1")))
    return Decimal(str(current_app.config.get("SIMULADOR_COMISION_PCT", 0)))


def solicitar_retiro(cliente, monto, usuario, ts=None, en_guaranies=False, metodo="transferencia", solo_validar=False, cuenta_id=None):
    if metodo not in metodos("retiro"):
        raise ErrorNegocio("Elige cómo quieres cobrar.")
    if monto <= 0:
        raise ErrorNegocio("Escribe el monto que quieres retirar.")
    cambio_pyg = monto_pyg = None
    if en_guaranies:
        from . import guarani
        cambio_pyg = guarani.cambios()["retiro"]
        if not cambio_pyg:
            raise ErrorNegocio("Por ahora no hay tipo de cambio cargado para retirar en guaraníes. Elige dólares o consúltanos.")
        monto_pyg = guarani.de_usd_cent(monto, cambio_pyg)
    ts = ts or ahora()
    with db.transaccion() as c:
        _, total = cartera.posiciones(cliente["id"])
        pendiente = c.execute(
            "SELECT COALESCE(SUM(monto_cent), 0) AS s FROM operaciones WHERE cliente_id = ? AND tipo = 'retiro'"
            " AND estado IN ('pendiente', 'primera_firma', 'ejecutando')", (cliente["id"],)).fetchone()["s"]
        disponible = total - pendiente - reservado_cent(cliente["id"])
        if monto > disponible:
            raise ErrorNegocio(f"El retiro supera lo disponible en tu cartera ({fmt_usd(max(disponible, 0))}).")
        from . import niveles
        tope = niveles.cent("RETIRO_MAX_DIA_USD")
        if niveles.retirado_hoy(cliente["id"]) + monto > tope:
            raise ErrorNegocio(f"Superas el límite de retiros por día ({fmt_usd(tope)}). Si necesitas retirar más, escríbenos desde Ayuda.")
        _autolimite(cliente, "retiros_dia", monto)
        cuenta = None
        if metodo != "efectivo" and (cuenta_id or current_app.config.get("RETIRO_REQUIERE_CUENTA")):
            from . import cuentas_retiro
            try:
                cuenta = cuentas_retiro.para_retiro(cliente["id"], cuenta_id, metodo, en_guaranies)
            except cuentas_retiro.ErrorCuenta as e:
                raise ErrorNegocio(str(e)) from None
        if solo_validar:
            return {"monto": monto, "monto_pyg": monto_pyg, "cambio_pyg": cambio_pyg, "disponible": disponible, "cuenta": cuenta}
        cur = c.execute(
            "INSERT INTO operaciones (cliente_id, tipo, monto_cent, estado, creado, creado_por, monto_pyg, cambio_pyg, metodo, cuenta_retiro_id)"
            " VALUES (?, 'retiro', ?, 'pendiente', ?, ?, ?, ?, ?, ?)",
            (cliente["id"], monto, ts, usuario["id"] if usuario else None, monto_pyg, cambio_pyg, metodo, cuenta["id"] if cuenta else None))
        opid = cur.lastrowid
        auditoria.registrar("operacion.solicitada", f"operacion:{opid}",
                            {"texto": f"{cliente['nombre']} solicitó un retiro de {fmt_usd(monto)}.",
                             "tipo": "retiro", "monto_cent": monto}, usuario=usuario, ts=ts)
        _avisar_equipo(f"{cliente['nombre']} solicitó un retiro de {fmt_usd(monto)}.", opid, usuario, ts)
    from . import antilavado
    antilavado.evaluar(cliente["id"])
    return opid


def cancelar(opid, cliente, usuario):
    with db.transaccion() as c:
        op = c.execute("SELECT * FROM operaciones WHERE id = ? AND cliente_id = ?", (opid, cliente["id"])).fetchone()
        if not op:
            raise ErrorNegocio("La solicitud no existe.")
        if op["estado"] != "pendiente":
            raise ErrorNegocio("Solo se pueden cancelar solicitudes que nadie empezó a revisar.")
        c.execute("UPDATE operaciones SET estado = 'cancelada', resuelto_ts = ?, resuelto_por = ? WHERE id = ?",
                  (ahora(), usuario["id"], opid))
        auditoria.registrar("operacion.cancelada", f"operacion:{opid}",
                            {"texto": f"{cliente['nombre']} canceló su {op['tipo']} de {fmt_usd(op['monto_cent'])}."},
                            usuario=usuario)


def _activos_afectados(op):
    if op["tipo"] == "aporte":
        return [a for a, _ in cartera.pesos_modelo(op["modelo"])] if op["modelo"] else []
    return [a for a, u in cartera.tenencias(op["cliente_id"]).items() if a != "USD" and u > 0]


def requisitos(op, cli, usuario):
    """Lista de controles para mostrar en la pantalla de la operación: (estado, texto). estado: True, False o None."""
    out = []
    ok = cli["kyc_estado"] == "verificado"
    out.append((ok, "Identidad del cliente verificada" if ok else "La identidad del cliente no está verificada"))
    if requiere_origen(op):
        ok = bool(cli["origen_fondos"])
        out.append((ok, "Origen de los fondos registrado" if ok else
                    f"Falta registrar el origen de los fondos (aportes desde {fmt_usd(_umbral('UMBRAL_ORIGEN_FONDOS_USD'), 0)})"))
    if op["tipo"] == "aporte" and op["fuera_perfil"]:
        out.append((None, "La cartera tiene más riesgo que el perfil del cliente; el cliente lo confirmó al solicitar"))
    if op["tipo"] == "retiro" and op["metodo"] != "efectivo":
        out.append((True, "Cuenta de destino registrada a nombre del cliente") if op["cuenta_retiro_id"] else
                   (None, "Sin cuenta de destino registrada: confirma con el cliente a qué cuenta a su nombre pagar"))
    if requiere_doble_firma(op):
        if op["estado"] == "pendiente":
            out.append((None, f"Requiere dos firmas (montos desde {fmt_usd(_umbral('UMBRAL_DOBLE_FIRMA_USD'), 0)}): tu aprobación sería la primera"))
        elif op["estado"] == "primera_firma":
            otra = usuario["id"] != op["firma1_por"]
            rol = usuario["rol"] in ("cumplimiento", "admin")
            out.append((otra and rol, "Puedes dar la segunda firma" if otra and rol else
                        "La segunda firma tiene que darla otra persona de Cumplimiento o un administrador"))
    if op["estado"] in ESTADOS_ABIERTOS:
        viejos = precios.antiguos(_activos_afectados(op))
        out.append((not viejos, "Precios actualizados" if not viejos else
                    "Hay precios sin cargar o desactualizados: " + ", ".join(a for a, _ in viejos)))
    return out


def aprobar(opid, usuario, ts=None, precios_usar=None):
    """Aprueba una operación. Devuelve 'primera_firma', 'liquidada' o 'incompleta' (algún tramo no se ejecutó)."""
    ts = ts or ahora()
    op = db.uno("SELECT * FROM operaciones WHERE id = ?", (opid,))
    if not op:
        raise ErrorNegocio("La operación no existe.")
    if op["estado"] not in ESTADOS_ABIERTOS:
        raise ErrorNegocio("Esta operación ya fue resuelta." if op["estado"] != "ejecutando" else
                           "Esta operación ya se está ejecutando. Revisa sus tramos y reintenta si hace falta.")
    cli = db.uno("SELECT * FROM clientes WHERE id = ?", (op["cliente_id"],))
    monto, tipo = op["monto_cent"], op["tipo"]
    from . import antilavado
    if antilavado.bloqueado(cli["id"]):
        raise ErrorNegocio("El cliente tiene una posible coincidencia con una lista de sanciones sin resolver. "
                           "Cumplimiento tiene que revisarla antes de aprobar operaciones.")
    if cli["kyc_estado"] != "verificado":
        raise ErrorNegocio(f"No se puede aprobar: la identidad de {cli['nombre']} no está verificada.")
    if requiere_origen(op) and not cli["origen_fondos"]:
        raise ErrorNegocio(f"No se puede aprobar: falta registrar el origen de los fondos de {cli['nombre']}.")
    doble = requiere_doble_firma(op)
    if doble and op["estado"] == "pendiente":
        with db.transaccion() as c:
            n = c.execute("UPDATE operaciones SET estado = 'primera_firma', firma1_por = ?, firma1_ts = ? WHERE id = ?"
                          " AND estado = 'pendiente'", (usuario["id"], ts, opid)).rowcount
            if not n:
                raise ErrorNegocio("La operación cambió mientras la aprobabas; vuelve a abrirla.")
            auditoria.registrar("operacion.primera_firma", f"operacion:{opid}",
                                {"texto": f"Dio la primera firma al {tipo} #{opid} de {cli['nombre']} por {fmt_usd(monto)}.",
                                 "monto_cent": monto}, usuario=usuario, ts=ts)
            notificaciones.notificar_rol(("cumplimiento", "admin"),
                                         f"El {tipo} #{opid} de {cli['nombre']} por {fmt_usd(monto)} espera la segunda firma.",
                                         f"/equipo/operaciones/{opid}", excepto=usuario["id"], ts=ts)
        return "primera_firma"
    if doble:
        if op["firma1_por"] == usuario["id"]:
            raise ErrorNegocio("La segunda firma tiene que darla otra persona.")
        if usuario["rol"] not in ("cumplimiento", "admin"):
            raise ErrorNegocio("La segunda firma corresponde a Cumplimiento o a un administrador.")
    if precios_usar is None:
        try:
            precios.exigir_frescura(_activos_afectados(op))
        except precios.ErrorPrecio as e:
            raise ErrorNegocio(str(e)) from None
    pr = precios_usar if precios_usar is not None else precios.vigentes()
    try:
        plan = ejecucion.planificar(op, cli, pr)  # puede consultar el exchange: fuera de la transacción
        with db.transaccion() as c:
            if c.execute("SELECT estado FROM operaciones WHERE id = ?", (opid,)).fetchone()["estado"] != op["estado"]:
                raise ErrorNegocio("La operación cambió mientras la aprobabas; vuelve a abrirla.")
            ejecucion.registrar_plan(c, op, plan, usuario, ts)
            campo = "firma2" if doble else "firma1"
            c.execute(f"UPDATE operaciones SET {campo}_por = ?, {campo}_ts = ? WHERE id = ?", (usuario["id"], ts, opid))
            auditoria.registrar("operacion.aprobada", f"operacion:{opid}",
                                {"texto": f"Aprobó el {tipo} #{opid} de {cli['nombre']} por {fmt_usd(monto)} y envió "
                                          f"{sum(1 for t in plan if t['estado'] == 'pendiente')} órdenes a ejecutar.",
                                 "monto_cent": monto}, usuario=usuario, ts=ts)
        return ejecucion.continuar(opid, usuario, ts, precios_usar)
    except ejecucion.ErrorEjecucion as e:
        raise ErrorNegocio(str(e)) from None


def rechazar(opid, usuario, motivo, ts=None):
    motivo = (motivo or "").strip()
    if len(motivo) < 5:
        raise ErrorNegocio("Escribe el motivo del rechazo; el cliente lo verá.")
    ts = ts or ahora()
    with db.transaccion() as c:
        op = c.execute("SELECT * FROM operaciones WHERE id = ?", (opid,)).fetchone()
        if not op:
            raise ErrorNegocio("La operación no existe.")
        if op["estado"] not in ESTADOS_ABIERTOS:
            raise ErrorNegocio("Esta operación ya fue resuelta.")
        cli = c.execute("SELECT nombre, usuario_id FROM clientes WHERE id = ?", (op["cliente_id"],)).fetchone()
        c.execute("UPDATE operaciones SET estado = 'rechazada', resuelto_ts = ?, resuelto_por = ?, motivo = ? WHERE id = ?",
                  (ts, usuario["id"], motivo[:300], opid))
        auditoria.registrar("operacion.rechazada", f"operacion:{opid}",
                            {"texto": f"Rechazó el {op['tipo']} #{opid} de {cli['nombre']} por {fmt_usd(op['monto_cent'])}: {motivo[:300]}",
                             "motivo": motivo[:300]}, usuario=usuario, ts=ts)
        if cli["usuario_id"]:
            notificaciones.notificar(cli["usuario_id"],
                                     f"Tu {op['tipo']} #{opid} de {fmt_usd(op['monto_cent'])} fue rechazado: {motivo[:300]}",
                                     "/cliente/movimientos", ts=ts)


def alertas():
    """Alertas de cumplimiento abiertas: (gravedad, texto, enlace_operacion o enlace_cliente)."""
    out = []
    abiertas = db.todos(
        "SELECT o.*, c.nombre, c.kyc_estado, c.origen_fondos FROM operaciones o JOIN clientes c ON c.id = o.cliente_id"
        " WHERE o.estado IN ('pendiente', 'primera_firma') ORDER BY o.creado")
    for o in abiertas:
        if o["kyc_estado"] != "verificado":
            out.append(("alta", f"{o['nombre']}: tiene un {o['tipo']} de {fmt_usd(o['monto_cent'])} pendiente y su identidad no está verificada.", ("op", o["id"])))
        if requiere_origen(o) and not o["origen_fondos"]:
            out.append(("media", f"{o['nombre']}: aporte de {fmt_usd(o['monto_cent'])} sin origen de fondos registrado.", ("op", o["id"])))
        if o["estado"] == "primera_firma":
            out.append(("info", f"{o['nombre']}: {o['tipo']} de {fmt_usd(o['monto_cent'])} espera la segunda firma.", ("op", o["id"])))
        if o["tipo"] == "aporte" and o["fuera_perfil"]:
            out.append(("info", f"{o['nombre']}: eligió una cartera con más riesgo que su perfil y lo confirmó.", ("op", o["id"])))
    for o in ejecucion.incompletas():
        fallidos = db.uno("SELECT COUNT(*) AS n FROM ejecuciones WHERE operacion_id = ? AND estado IN ('fallida', 'enviada')",
                          (o["id"],))["n"]
        out.append(("alta", f"{o['nombre']}: el {NOMBRE_TIPO[o['tipo']]} #{o['id']} quedó con la ejecución incompleta"
                            f"{f' ({fallidos} tramo' + ('s' if fallidos != 1 else '') + ' sin ejecutar)' if fallidos else ''}.",
                    ("op", o["id"])))
    if ejecucion.pausada():
        out.append(("alta", "La ejecución de órdenes está en pausa: no se pueden aprobar operaciones.", ("ejecucion", None)))
    for c in db.todos("SELECT id, nombre, kyc_nota FROM clientes WHERE kyc_estado = 'observado' ORDER BY nombre"):
        out.append(("media", f"{c['nombre']}: verificación observada. {c['kyc_nota'] or ''}".strip(), ("cliente", c["id"])))
    from . import documentos
    n_docs = len(documentos.pendientes_revision())
    if n_docs:
        out.append(("info", f"{n_docs} documento{'s' if n_docs > 1 else ''} del legajo esperan revisión.", ("documentos", None)))
    viejos = precios.antiguos()
    if viejos:
        out.append(("media", "Precios sin cargar o desactualizados: " + ", ".join(a for a, _ in viejos) + ".", ("precios", None)))
    estado, ult = conciliacion.estado()
    if estado == "diferencias":
        out.append(("alta", "La última conciliación de custodia tiene diferencias entre el libro y los saldos reales.", ("conciliacion", None)))
    elif estado == "vencida":
        out.append(("media", "La conciliación de custodia tiene más de un día. Regístrala de nuevo.", ("conciliacion", None)))
    elif estado == "nunca":
        out.append(("media", "Todavía no se registró ninguna conciliación de custodia.", ("conciliacion", None)))
    orden = {"alta": 0, "media": 1, "info": 2}
    return sorted(out, key=lambda x: orden[x[0]])
