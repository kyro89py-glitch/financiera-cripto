"""Centro de ayuda: preguntas frecuentes y consultas con seguimiento."""
from . import auditoria, db, notificaciones
from .tiempo import ahora

CATEGORIAS = {"cuenta": "Mi cuenta y verificación", "depositos": "Depósitos y retiros", "operaciones": "Compras, ventas y órdenes",
              "envios": "Envíos entre clientes", "seguridad": "Seguridad", "otro": "Otro tema"}
ESTADOS = {"abierta": ("warn", "Esperando respuesta"), "respondida": ("ok", "Respondida"), "cerrada": ("", "Cerrada")}
MAX_ABIERTAS = 5

FAQ = [
    ("cuenta", "¿Cómo verifico mi identidad?", "Sube en Perfil › Documentos tu documento de identidad (frente y dorso) y un comprobante de domicilio. El equipo de Cumplimiento los revisa y te avisa. Hasta entonces puedes ver precios, pero no operar."),
    ("cuenta", "¿Qué son los niveles de verificación?", "Nivel 0: cuenta abierta. Nivel 1: identidad verificada, ya puedes depositar, operar, enviar y retirar dentro de los límites. Nivel 2: además activaste la verificación en dos pasos y tienes aprobado un documento de origen de los fondos."),
    ("depositos", "¿Cómo deposito?", "En Billetera › Depositar eliges el método, el monto y envías la solicitud con la referencia de tu transferencia. El equipo confirma que el dinero llegó y lo acredita. Los montos altos necesitan dos aprobaciones."),
    ("depositos", "¿Cuánto tarda un retiro?", "El equipo lo revisa y lo paga a la cuenta registrada a tu nombre. En el detalle del movimiento ves cada paso: solicitado, aprobado y pagado."),
    ("depositos", "¿Puedo operar en guaraníes?", "Puedes depositar y retirar en guaraníes al tipo de cambio que publica la casa para cada caso. Tus saldos se llevan en dólares; la vista en guaraníes de la billetera es solo de referencia."),
    ("operaciones", "¿Qué diferencia hay entre mercado, límite, stop y OCO?", "Mercado: se ejecuta ahora al precio disponible. Límite: se ejecuta sola cuando el precio llega al nivel que elijas. Stop: vende si el precio cae hasta un nivel, para cortar una pérdida. OCO: dos órdenes enlazadas; cuando una se ejecuta, la otra se cancela."),
    ("operaciones", "¿Qué es el saldo reservado?", "Es el dinero o las monedas comprometidos en órdenes abiertas. No se pueden usar para otra cosa hasta que la orden se ejecute o la canceles."),
    ("operaciones", "¿Qué comisiones pago?", "Antes de confirmar cada operación ves el detalle: la comisión de la operación y el importe final. No hay cargos ocultos."),
    ("envios", "¿Cómo envío dinero a otro cliente?", "En Billetera › Enviar escribes su correo o cédula, el monto y confirmas con tu contraseña. Es inmediato, sin costo y no se puede deshacer, así que revisa bien el destinatario."),
    ("seguridad", "¿Cómo protejo mi cuenta?", "Activa la verificación en dos pasos, usa una contraseña que no uses en otro lado y revisa tus sesiones en el Centro de seguridad. Nunca te vamos a pedir tu contraseña ni tus códigos."),
    ("seguridad", "Olvidé mi contraseña", "En la pantalla de ingreso toca «¿Olvidaste tu contraseña?». Te enviamos un enlace de un solo uso que vence en 30 minutos. Si tienes verificación en dos pasos, también te pedimos el código."),
    ("seguridad", "¿Mis criptomonedas están aseguradas?", "No. Las criptomonedas no tienen garantía de depósitos y su precio puede bajar con fuerza. Invierte solo lo que puedas permitirte perder."),
]


class ErrorSoporte(Exception):
    pass


def _texto(t, minimo, maximo, que):
    t = " ".join((t or "").split()) if maximo <= 120 else (t or "").strip()
    if len(t) < minimo:
        raise ErrorSoporte(f"Escribe {que} (al menos {minimo} caracteres).")
    return t[:maximo]


def crear(usuario, cliente, categoria, asunto, texto):
    if categoria not in CATEGORIAS:
        raise ErrorSoporte("Elige un tema.")
    asunto = _texto(asunto, 5, 120, "un asunto")
    texto = _texto(texto, 10, 2000, "tu consulta")
    if db.uno("SELECT COUNT(*) AS n FROM consultas WHERE usuario_id = ? AND estado != 'cerrada'", (usuario["id"],))["n"] >= MAX_ABIERTAS:
        raise ErrorSoporte(f"Ya tienes {MAX_ABIERTAS} consultas en curso. Responde o cierra alguna antes de abrir otra.")
    ts = ahora()
    with db.transaccion() as c:
        cid = c.execute("INSERT INTO consultas (usuario_id, cliente_id, categoria, asunto, creada, actualizada) VALUES (?, ?, ?, ?, ?, ?)",
                        (usuario["id"], cliente["id"] if cliente else None, categoria, asunto, ts, ts)).lastrowid
        c.execute("INSERT INTO consulta_mensajes (consulta_id, autor_id, del_equipo, texto, ts) VALUES (?, ?, 0, ?, ?)",
                  (cid, usuario["id"], texto, ts))
    notificaciones.notificar_rol(("operador", "cumplimiento", "admin"), f"Nueva consulta de {usuario['nombre']}: {asunto}",
                                 f"/equipo/soporte/{cid}", ts=ts)
    return cid


def responder(cid, autor, texto, del_equipo):
    texto = _texto(texto, 2, 2000, "tu mensaje")
    q = db.uno("SELECT * FROM consultas WHERE id = ?", (cid,))
    if not q or (not del_equipo and q["usuario_id"] != autor["id"]):
        raise ErrorSoporte("No encontramos esa consulta.")
    if q["estado"] == "cerrada":
        raise ErrorSoporte("La consulta está cerrada. Abre una nueva si necesitas algo más.")
    ts = ahora()
    with db.transaccion() as c:
        c.execute("INSERT INTO consulta_mensajes (consulta_id, autor_id, del_equipo, texto, ts) VALUES (?, ?, ?, ?, ?)",
                  (cid, autor["id"], 1 if del_equipo else 0, texto, ts))
        c.execute("UPDATE consultas SET estado = ?, actualizada = ? WHERE id = ?", ("respondida" if del_equipo else "abierta", ts, cid))
        if del_equipo:
            c.execute("UPDATE consultas SET primera_respuesta_ts = ? WHERE id = ? AND primera_respuesta_ts IS NULL", (ts, cid))
    if del_equipo:
        notificaciones.notificar(q["usuario_id"], f"Respondimos tu consulta «{q['asunto']}».", f"/cliente/ayuda/{cid}", ts=ts, categoria="cuenta")
        auditoria.registrar("soporte.respuesta", f"consulta:{cid}", {"texto": f"Respondió la consulta #{cid}."}, usuario=autor, ts=ts)
    else:
        notificaciones.notificar_rol(("operador", "cumplimiento", "admin"), f"{autor['nombre']} respondió en la consulta #{cid}.",
                                     f"/equipo/soporte/{cid}", ts=ts)


def cerrar(cid, autor, del_equipo):
    q = db.uno("SELECT * FROM consultas WHERE id = ?", (cid,))
    if not q or (not del_equipo and q["usuario_id"] != autor["id"]):
        raise ErrorSoporte("No encontramos esa consulta.")
    ts = ahora()
    db.ejecutar("UPDATE consultas SET estado = 'cerrada', actualizada = ?, cerrada_ts = ? WHERE id = ?", (ts, ts, cid))


def marcar_visto(cid, del_equipo):
    db.ejecutar(f"UPDATE consultas SET {'visto_equipo' if del_equipo else 'visto_cliente'} = ? WHERE id = ?", (ahora(), cid))


def equipo_en_linea(minutos=5):
    """Hay alguien del equipo que atiende soporte con actividad real (no automática) en los últimos minutos."""
    from datetime import timedelta

    from . import seguridad
    from .tiempo import ahora_dt, iso
    roles = sorted(seguridad.matriz_permisos()["soporte.atender"])
    marcas = ",".join("?" * len(roles))
    return bool(db.uno(f"SELECT 1 FROM sesiones s JOIN usuarios u ON u.id = s.usuario_id WHERE s.cerrada IS NULL AND s.ultima >= ?"
                       f" AND u.activo = 1 AND u.rol IN ({marcas}) LIMIT 1", (iso(ahora_dt() - timedelta(minutes=minutos)), *roles)))


def novedades(q, desde, usuario, para_equipo):
    """Mensajes posteriores a `desde` y estado de la conversación, para actualizar la página sin recargarla."""
    from .formato import f_fecha
    ms = db.todos("SELECT m.*, u.nombre FROM consulta_mensajes m JOIN usuarios u ON u.id = m.autor_id WHERE m.consulta_id = ? AND m.id > ?"
                  " ORDER BY m.id LIMIT 100", (q["id"], desde))
    marcar_visto(q["id"], para_equipo)
    q = db.uno("SELECT * FROM consultas WHERE id = ?", (q["id"],))
    ultimo_mio = db.uno("SELECT ts FROM consulta_mensajes WHERE consulta_id = ? AND del_equipo = ? ORDER BY id DESC LIMIT 1",
                        (q["id"], 1 if para_equipo else 0))
    visto_otro = q["visto_cliente"] if para_equipo else q["visto_equipo"]
    out = {"estado": q["estado"], "estado_txt": ESTADOS[q["estado"]][1], "estado_tono": ESTADOS[q["estado"]][0],
           "visto": bool(ultimo_mio and visto_otro and visto_otro >= ultimo_mio["ts"]),
           "mensajes": [{"id": m["id"], "del_equipo": bool(m["del_equipo"]), "mio": m["autor_id"] == usuario["id"],
                         "autor": (("Equipo · " + m["nombre"]) if para_equipo else "Equipo de soporte") if m["del_equipo"] else m["nombre"],
                         "ts": f_fecha(m["ts"]), "texto": m["texto"]} for m in ms]}
    if not para_equipo:
        out["en_linea"] = equipo_en_linea()
    return out


def del_usuario(usuario_id):
    return db.todos("SELECT * FROM consultas WHERE usuario_id = ? ORDER BY actualizada DESC LIMIT 50", (usuario_id,))


def mensajes(cid):
    return db.todos("SELECT m.*, u.nombre FROM consulta_mensajes m JOIN usuarios u ON u.id = m.autor_id WHERE m.consulta_id = ? ORDER BY m.id", (cid,))


def cola(estado=None):
    # espera_desde: primer mensaje del cliente que todavía no tiene respuesta del equipo (si la consulta espera respuesta)
    sql = ("SELECT q.*, u.nombre, u.email, (SELECT COUNT(*) FROM consulta_mensajes m WHERE m.consulta_id = q.id) AS n,"
           " CASE WHEN q.estado = 'abierta' THEN (SELECT MIN(m.ts) FROM consulta_mensajes m WHERE m.consulta_id = q.id AND m.del_equipo = 0"
           "   AND m.id > COALESCE((SELECT MAX(e.id) FROM consulta_mensajes e WHERE e.consulta_id = q.id AND e.del_equipo = 1), 0)) END AS espera_desde"
           " FROM consultas q JOIN usuarios u ON u.id = q.usuario_id")
    args = ()
    if estado in ESTADOS:
        sql += " WHERE q.estado = ?"
        args = (estado,)
    return db.todos(sql + " ORDER BY CASE q.estado WHEN 'abierta' THEN 0 WHEN 'respondida' THEN 1 ELSE 2 END, q.actualizada DESC LIMIT 200", args)


# ---------- tiempos de respuesta ----------
def objetivo_min():
    """Objetivo de primera respuesta en minutos (SOPORTE_OBJETIVO_MIN). Es una referencia interna, no una promesa al cliente."""
    from flask import current_app
    return int(current_app.config.get("SOPORTE_OBJETIVO_MIN", 240))


def _percentil(valores, p):
    if not valores:
        return None
    v = sorted(valores)
    k = (len(v) - 1) * p
    i = int(k)
    return v[i] if i + 1 >= len(v) else v[i] + (v[i + 1] - v[i]) * (k - i)


def _min_entre(a, b):
    from .tiempo import leer
    return max(0.0, (leer(b) - leer(a)).total_seconds() / 60)


def metricas(dias=30, ts=None):
    """Tiempos reales (minutos de reloj, sin descontar noches ni feriados) de las consultas abiertas en los últimos `dias`."""
    from datetime import timedelta

    from .tiempo import ahora_dt, iso, leer
    fin = leer(ts) if ts else ahora_dt()
    desde = iso(fin - timedelta(days=dias))
    qs = db.todos("SELECT * FROM consultas WHERE creada >= ? ORDER BY creada", (desde,))
    ids = [q["id"] for q in qs]
    msgs = {}
    if ids:
        marcas = ",".join("?" * len(ids))
        for m in db.todos(f"SELECT m.*, u.nombre FROM consulta_mensajes m JOIN usuarios u ON u.id = m.autor_id WHERE m.consulta_id IN ({marcas})"
                          " ORDER BY m.consulta_id, m.id", ids):
            msgs.setdefault(m["consulta_id"], []).append(m)
    primera, resolucion, esperas, por_cat, por_persona = [], [], [], {}, {}
    for q in qs:
        if q["primera_respuesta_ts"]:
            t = _min_entre(q["creada"], q["primera_respuesta_ts"])
            primera.append(t)
            por_cat.setdefault(q["categoria"], []).append(t)
        if q["cerrada_ts"]:
            resolucion.append(_min_entre(q["creada"], q["cerrada_ts"]))
        # cada vez que el cliente escribe y el equipo contesta después: cuánto esperó y quién respondió
        esperando = None
        for m in msgs.get(q["id"], []):
            if not m["del_equipo"]:
                esperando = esperando or m["ts"]
            elif esperando:
                t = _min_entre(esperando, m["ts"])
                esperas.append(t)
                p = por_persona.setdefault(m["autor_id"], {"nombre": m["nombre"], "tiempos": []})
                p["tiempos"].append(t)
                esperando = None
    obj = objetivo_min()
    sin_resp = [q for q in qs if not q["primera_respuesta_ts"] and q["estado"] != "cerrada"]
    abiertas = db.todos("SELECT * FROM consultas WHERE estado = 'abierta'")
    pendientes = [_min_entre(r["espera_desde"], iso(fin)) for r in cola("abierta") if r["espera_desde"]]
    return {
        "dias": dias, "objetivo": obj, "nuevas": len(qs), "cerradas": sum(1 for q in qs if q["cerrada_ts"]),
        "respondidas": len(primera), "sin_respuesta": len(sin_resp), "esperando_ahora": len(abiertas),
        "espera_max_ahora": max(pendientes) if pendientes else None,
        "fuera_objetivo_ahora": sum(1 for t in pendientes if t > obj),
        "primera_mediana": _percentil(primera, .5), "primera_p90": _percentil(primera, .9),
        "dentro_objetivo_pct": round(100 * sum(1 for t in primera if t <= obj) / len(primera)) if primera else None,
        "respuesta_mediana": _percentil(esperas, .5), "resolucion_mediana": _percentil(resolucion, .5),
        "por_categoria": sorted(({"categoria": k, "n": len(v), "mediana": _percentil(v, .5)} for k, v in por_cat.items()),
                                key=lambda x: -x["n"]),
        "por_persona": sorted(({"nombre": p["nombre"], "n": len(p["tiempos"]), "mediana": _percentil(p["tiempos"], .5)}
                               for p in por_persona.values()), key=lambda x: -x["n"]),
    }


MIN_PARA_PUBLICAR = 10


def tiempo_habitual():
    """Mediana de primera respuesta de los últimos 30 días, para mostrar al cliente. None si hay menos de 10 respuestas:
    con pocos datos el número no dice nada y no se muestra."""
    m = metricas(30)
    return m["primera_mediana"] if m["respondidas"] >= MIN_PARA_PUBLICAR else None
