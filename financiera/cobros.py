"""Cobros entre clientes: código QR para recibir, pedidos de dinero y agenda de destinatarios.

Un QR o un pedido nunca mueven dinero por sí solos: quien paga siempre pasa por el envío normal (revisión, contraseña,
límites y controles). Un pedido solo queda «pagado» cuando el envío que lo paga se ejecutó de verdad."""
from datetime import timedelta
from urllib.parse import urlencode

from flask import current_app, request, url_for

from . import auditoria, cuenta, db, notificaciones
from .dinero import fmt_usd
from .tiempo import ahora, ahora_dt, iso

VIGENCIA_DIAS = 7
MAX_PENDIENTES = 20
ESTADOS = {"pendiente": ("warn", "Pendiente"), "pagada": ("ok", "Pagada"), "rechazada": ("bad", "Rechazada"),
           "cancelada": ("", "Cancelada"), "vencida": ("", "Vencida")}


class ErrorCobro(Exception):
    pass


def referencia(usuario):
    """Cómo se identifica a quien cobra en el QR: su @usuario si tiene, o su identificador de cuenta."""
    return "@" + usuario["usuario"] if usuario["usuario"] else cuenta.codigo(usuario["id"])


def enlace_pago(usuario, monto_cent=None, concepto=None):
    base = current_app.config.get("URL_PUBLICA") or request.host_url.rstrip("/")
    q = {}
    if monto_cent:
        q["m"] = f"{monto_cent / 100:.2f}"
    if concepto:
        q["c"] = concepto[:60]
    return base + url_for("auth.pagar", ref=referencia(usuario)) + ("?" + urlencode(q) if q else "")


def vencer():
    db.ejecutar("UPDATE solicitudes_pago SET estado = 'vencida', resuelta = ? WHERE estado = 'pendiente' AND vence <= ?", (ahora(), ahora()))


def pedir(cliente, usuario, destino_texto, monto_cent, concepto):
    from . import transferencias as tr
    if cliente["kyc_estado"] != "verificado":
        raise ErrorCobro("Para pedir dinero primero tenemos que verificar tu identidad.")
    destino = tr.buscar(destino_texto, cliente["id"])
    if not destino:
        raise ErrorCobro("No encontramos a ningún otro cliente con ese @usuario, identificador, correo o documento.")
    if not 100 <= monto_cent <= tr.limite_dia():
        raise ErrorCobro(f"El monto tiene que estar entre US$ 1 y {fmt_usd(tr.limite_dia())}.")
    concepto = " ".join((concepto or "").split())[:120]
    if len(concepto) < 3:
        raise ErrorCobro("Escribe el concepto: la otra persona necesita saber qué te paga.")
    vencer()
    if db.uno("SELECT COUNT(*) AS n FROM solicitudes_pago WHERE de_cliente = ? AND estado = 'pendiente'", (cliente["id"],))["n"] >= MAX_PENDIENTES:
        raise ErrorCobro(f"Tienes {MAX_PENDIENTES} pedidos pendientes. Espera a que se resuelvan o cancela alguno.")
    if db.uno("SELECT 1 FROM solicitudes_pago WHERE de_cliente = ? AND a_cliente = ? AND monto_cent = ? AND estado = 'pendiente'",
              (cliente["id"], destino["id"], monto_cent)):
        raise ErrorCobro("Ya le pediste ese mismo monto a esa persona y todavía está pendiente.")
    ts = ahora()
    sid = db.ejecutar("INSERT INTO solicitudes_pago (de_cliente, a_cliente, monto_cent, concepto, creada, vence) VALUES (?, ?, ?, ?, ?, ?)",
                      (cliente["id"], destino["id"], monto_cent, concepto, ts, iso(ahora_dt() + timedelta(days=VIGENCIA_DIAS)))).lastrowid
    auditoria.registrar("cobro.pedido", f"cobro:{sid}", {"texto": f"Pidió {fmt_usd(monto_cent)} a {tr.ocultar(destino['nombre'])} por «{concepto}»."},
                        usuario=usuario, ts=ts)
    if destino["usuario_id"]:
        notificaciones.notificar(destino["usuario_id"], f"{tr.ocultar(cliente['nombre'])} te pide {fmt_usd(monto_cent)} por «{concepto}».",
                                 f"/cliente/cobros/{sid}", ts=ts, categoria="operaciones")
    return sid


def obtener(sid, cliente_id):
    vencer()
    s = db.uno("SELECT s.*, d.nombre AS de_nombre, d.usuario_id AS de_uid, a.nombre AS a_nombre, a.usuario_id AS a_uid"
               " FROM solicitudes_pago s JOIN clientes d ON d.id = s.de_cliente JOIN clientes a ON a.id = s.a_cliente WHERE s.id = ?", (sid,))
    if not s or cliente_id not in (s["de_cliente"], s["a_cliente"]):
        return None
    return s


def resolver(sid, cliente, usuario, accion):
    from . import transferencias as tr
    s = obtener(sid, cliente["id"])
    if not s or s["estado"] != "pendiente":
        raise ErrorCobro("Ese pedido ya no está pendiente.")
    if accion == "rechazar" and s["a_cliente"] == cliente["id"]:
        estado, texto, avisar, msg = "rechazada", "Rechazó el pedido", s["de_uid"], f"{tr.ocultar(cliente['nombre'])} rechazó tu pedido de {fmt_usd(s['monto_cent'])}."
    elif accion == "cancelar" and s["de_cliente"] == cliente["id"]:
        estado, texto, avisar, msg = "cancelada", "Canceló su pedido", s["a_uid"], f"{tr.ocultar(cliente['nombre'])} canceló el pedido de {fmt_usd(s['monto_cent'])}."
    else:
        raise ErrorCobro("No puedes hacer eso con este pedido.")
    ts = ahora()
    if db.ejecutar("UPDATE solicitudes_pago SET estado = ?, resuelta = ? WHERE id = ? AND estado = 'pendiente'", (estado, ts, sid)).rowcount != 1:
        raise ErrorCobro("Ese pedido ya no está pendiente.")
    auditoria.registrar(f"cobro.{estado}", f"cobro:{sid}", {"texto": f"{texto} de {fmt_usd(s['monto_cent'])}."}, usuario=usuario, ts=ts)
    if avisar:
        notificaciones.notificar(avisar, msg, f"/cliente/cobros/{sid}", ts=ts, categoria="operaciones")


def para_pagar(sid, cliente):
    """Valida que el pedido se puede pagar ahora y devuelve los datos para precargar el envío."""
    s = obtener(sid, cliente["id"])
    if not s or s["a_cliente"] != cliente["id"] or s["estado"] != "pendiente":
        raise ErrorCobro("Ese pedido ya no se puede pagar.")
    return s


def marcar_pagada(sid, cliente, destino_id, valor_cent, tid):
    """Se llama después de un envío ejecutado: solo marca el pedido si el envío coincide exactamente."""
    s = obtener(sid, cliente["id"])
    if not s or s["estado"] != "pendiente" or s["a_cliente"] != cliente["id"] or s["de_cliente"] != destino_id or s["monto_cent"] != valor_cent:
        return False
    ts = ahora()
    if db.ejecutar("UPDATE solicitudes_pago SET estado = 'pagada', resuelta = ?, transferencia_id = ? WHERE id = ? AND estado = 'pendiente'",
                   (ts, tid, sid)).rowcount != 1:
        return False
    auditoria.registrar("cobro.pagado", f"cobro:{sid}", {"texto": f"Pagó el pedido de {fmt_usd(s['monto_cent'])} con el envío EN-{tid:06d}."}, ts=ts)
    if s["de_uid"]:
        notificaciones.notificar(s["de_uid"], f"Te pagaron el pedido de {fmt_usd(s['monto_cent'])} por «{s['concepto']}».",
                                 f"/cliente/cobros/{sid}", ts=ts, categoria="operaciones")
    return True


def lista(cliente_id, limite=50):
    vencer()
    return db.todos("SELECT s.*, d.nombre AS de_nombre, a.nombre AS a_nombre FROM solicitudes_pago s JOIN clientes d ON d.id = s.de_cliente"
                    " JOIN clientes a ON a.id = s.a_cliente WHERE s.de_cliente = ? OR s.a_cliente = ?"
                    " ORDER BY s.estado = 'pendiente' DESC, s.id DESC LIMIT ?", (cliente_id, cliente_id, limite))


def pendientes_de_pago(cliente_id):
    vencer()
    return db.uno("SELECT COUNT(*) AS n FROM solicitudes_pago WHERE a_cliente = ? AND estado = 'pendiente'", (cliente_id,))["n"]


# ---------- agenda de destinatarios ----------
def guardar_contacto(cliente, destino_texto, alias):
    from . import transferencias as tr
    destino = tr.buscar(destino_texto, cliente["id"])
    if not destino:
        raise ErrorCobro("No encontramos a ese cliente.")
    alias = " ".join((alias or "").split())[:40]
    if len(alias) < 2:
        raise ErrorCobro("Ponle un nombre al contacto (al menos 2 letras).")
    if db.uno("SELECT COUNT(*) AS n FROM contactos WHERE cliente_id = ?", (cliente["id"],))["n"] >= 100 and \
            not db.uno("SELECT 1 FROM contactos WHERE cliente_id = ? AND destino_id = ?", (cliente["id"], destino["id"])):
        raise ErrorCobro("Tu agenda llegó a 100 contactos.")
    db.ejecutar("INSERT INTO contactos (cliente_id, destino_id, alias, creado) VALUES (?, ?, ?, ?)"
                " ON CONFLICT (cliente_id, destino_id) DO UPDATE SET alias = excluded.alias", (cliente["id"], destino["id"], alias, ahora()))
    return destino


def borrar_contacto(cliente_id, kid):
    db.ejecutar("DELETE FROM contactos WHERE id = ? AND cliente_id = ?", (kid, cliente_id))


def agenda(cliente_id):
    """Contactos con el dato que se usa para enviarles (su @usuario o su identificador), nunca su correo ni su documento."""
    out = []
    for r in db.todos("SELECT k.id, k.alias, c.nombre, c.usuario_id, u.usuario FROM contactos k JOIN clientes c ON c.id = k.destino_id"
                      " LEFT JOIN usuarios u ON u.id = c.usuario_id WHERE k.cliente_id = ? ORDER BY k.alias COLLATE NOCASE", (cliente_id,)):
        ref = ("@" + r["usuario"]) if r["usuario"] else (cuenta.codigo(r["usuario_id"]) if r["usuario_id"] else None)
        if ref:
            out.append({"id": r["id"], "alias": r["alias"], "ref": ref, "nombre": r["nombre"]})
    return out
