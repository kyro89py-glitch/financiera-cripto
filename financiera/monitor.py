"""Estado del sistema: chequeos internos con semáforo y avisos a Administración cuando algo empeora.

Complementa a /salud (pensado para un monitor externo) con lo que solo se ve desde adentro: colas que se atrasan,
aprobaciones que esperan, respaldos, cifrado, disco y errores recientes. `vigilar()` corre sola junto con el servicio de
precios en vivo (o con `flask vigilar` desde un programador de tareas) y avisa una sola vez por cada cambio a peor."""
import json
import os
import shutil
from datetime import timedelta

import click
from flask import current_app, g, request
from flask.cli import with_appcontext

from . import db
from .tiempo import ahora, ahora_dt, iso, leer

ORDEN = {"ok": 0, "aviso": 1, "falla": 2}


def _hace(dt_txt):
    return (ahora_dt() - leer(dt_txt)).total_seconds() / 60 if dt_txt else None


def _c(clave, titulo, estado, valor, detalle="", accion=None):
    return {"clave": clave, "titulo": titulo, "estado": estado, "valor": valor, "detalle": detalle, "accion": accion}


def chequeos(con_bitacora=True):
    """Lista de chequeos. Cada uno: clave, título, estado (ok | aviso | falla), valor y qué hacer."""
    cfg = current_app.config
    prod = cfg["ENTORNO"] == "produccion"
    out = []
    from .formato import f_duracion

    # base de datos y disco
    ruta = cfg["DATABASE"]
    try:
        # la revisión de integridad recorre toda la base: solo en la revisión completa (cada 6 horas o «Revisar ahora»)
        ok = db.uno("PRAGMA quick_check")[0] == "ok" if con_bitacora else db.uno("SELECT COUNT(*) FROM sqlite_master")[0] > 0
        tam = os.path.getsize(ruta) / 1e6 if os.path.exists(ruta) else 0
        out.append(_c("base", "Base de datos", "ok" if ok else "falla", f"{tam:,.1f} MB".replace(",", "."),
                      ("Integridad revisada ahora." if con_bitacora else "La integridad se revisa en la revisión completa.") if ok else
                      "La revisión rápida encontró problemas de integridad.", None if ok else "Restaura el último respaldo probado."))
    except Exception as e:  # noqa: BLE001
        out.append(_c("base", "Base de datos", "falla", "sin respuesta", type(e).__name__))
    try:
        d = shutil.disk_usage(os.path.dirname(os.path.abspath(ruta)))
        libre_pct, libre_gb = 100 * d.free / d.total, d.free / 1e9
        est = "falla" if libre_gb < 0.5 or libre_pct < 5 else "aviso" if libre_gb < 2 or libre_pct < 10 else "ok"
        out.append(_c("disco", "Disco del servidor", est, f"{libre_gb:,.1f} GB libres ({libre_pct:.0f} %)".replace(",", "."),
                      accion=None if est == "ok" else "Libera espacio o amplía el disco: sin espacio la base deja de guardar."))
    except OSError:
        pass

    # precios y ejecución
    from . import ejecucion
    ult = db.uno("SELECT MAX(ts) AS ts FROM precios")["ts"]
    edad = _hace(ult)
    maximo = cfg["PRECIO_MAX_MINUTOS"]
    est = "falla" if edad is None or edad > maximo else "ok"
    out.append(_c("precios", "Precios en vivo", est, "sin precios" if edad is None else f"hace {f_duracion(edad)}",
                  f"Máximo permitido: {f_duracion(maximo)}.", None if est == "ok" else
                  "Revisa el servicio de precios en vivo. Mientras tanto no se ejecutan operaciones."))
    inc = len(ejecucion.incompletas())
    pausada = ejecucion.pausada()
    out.append(_c("ejecucion", "Ejecución de órdenes", "aviso" if pausada or inc else "ok",
                  ("pausada" if pausada else "activa") + (f" · {inc} incompleta{'s' if inc != 1 else ''}" if inc else ""),
                  accion="Revisa las operaciones incompletas y reintenta." if inc else None))

    # colas del equipo
    dia = iso(ahora_dt() - timedelta(hours=24))
    n = db.uno("SELECT COUNT(*) AS n FROM operaciones WHERE estado IN ('pendiente', 'primera_firma') AND creado < ?", (dia,))["n"]
    out.append(_c("operaciones", "Operaciones esperando aprobación", "aviso" if n else "ok", f"{n} con más de 24 h",
                  accion="Equipo › Operaciones." if n else None))
    n = db.uno("SELECT COUNT(*) AS n FROM autorizaciones WHERE estado = 'pendiente' AND solicitada < ?",
               (iso(ahora_dt() - timedelta(hours=48)),))["n"]
    out.append(_c("autorizaciones", "Autorizaciones del control dual", "aviso" if n else "ok", f"{n} con más de 48 h",
                  accion="Equipo › Autorizaciones." if n else None))
    n = db.uno("SELECT COUNT(*) AS n FROM alertas_aml WHERE estado = 'abierta' AND creada < ?", (iso(ahora_dt() - timedelta(days=7)),))["n"]
    out.append(_c("antilavado", "Alertas antilavado", "aviso" if n else "ok", f"{n} abiertas hace más de 7 días",
                  accion="Equipo › Antilavado." if n else None))
    from . import soporte
    m = soporte.metricas(30)
    out.append(_c("soporte", "Consultas de soporte", "aviso" if m["fuera_objetivo_ahora"] else "ok",
                  f"{m['esperando_ahora']} esperando · {m['fuera_objetivo_ahora']} pasaron el objetivo",
                  accion="Equipo › Soporte." if m["fuera_objetivo_ahora"] else None))

    # envíos salientes
    if cfg.get("SMTP_HOST"):
        viejos = db.uno("SELECT COUNT(*) AS n FROM correos WHERE estado = 'pendiente' AND creado < ?", (iso(ahora_dt() - timedelta(minutes=30)),))["n"]
        err = db.uno("SELECT COUNT(*) AS n FROM correos WHERE estado = 'error' AND creado >= ?", (dia,))["n"]
        out.append(_c("correo", "Correo", "aviso" if viejos or err else "ok", f"{viejos} atrasados · {err} con error en 24 h",
                      accion="Revisa la configuración del servidor de correo." if viejos or err else None))
    else:
        n = db.uno("SELECT COUNT(*) AS n FROM correos WHERE estado = 'pendiente'")["n"]
        out.append(_c("correo", "Correo", "aviso" if prod else "ok", "sin configurar" + (f" · {n} en espera" if n else ""),
                      "Pendiente de proveedor: los correos quedan guardados y no se envían.", "Configura SMTP_HOST." if prod else None))
    n = db.uno("SELECT COUNT(*) AS n FROM push_cola WHERE enviado IS NULL AND creado < ?", (iso(ahora_dt() - timedelta(minutes=15)),))["n"]
    out.append(_c("push", "Notificaciones push", "aviso" if n else "ok", f"{n} atrasadas",
                  "Necesitan salida a internet desde el servidor." if n else "",
                  "Revisa que el servicio de precios en vivo esté corriendo y tenga salida a internet." if n else None))
    n = db.uno("SELECT COUNT(*) AS n FROM fuentes_noticias WHERE activa = 0 AND fallos >= 5")["n"]
    out.append(_c("noticias", "Fuentes de noticias", "aviso" if n else "ok", f"{n} pausadas por fallos",
                  accion="Equipo › Noticias › Fuentes." if n else None))

    # respaldos, cifrado, bitácora y pasivos
    r = db.uno("SELECT * FROM respaldos ORDER BY id DESC LIMIT 1")
    h = _hace(r["creado"]) / 60 if r else None
    if r is None:
        est, val = ("falla" if prod else "aviso"), "nunca"
    else:
        est = "falla" if h > 50 or not r["prueba_ok"] else "aviso" if h > 26 else "ok"
        val = f"hace {f_duracion(h * 60)}" + ("" if r["prueba_ok"] else " · la prueba de restauración falló")
    out.append(_c("respaldos", "Respaldos", est, val, "Se espera uno por día, con la restauración probada.",
                  None if est == "ok" else "Corre «flask respaldo crear» y revisa el programador de tareas."))
    derivada = not cfg.get("CLAVE_CIFRADO")
    out.append(_c("cifrado", "Clave de cifrado", ("falla" if prod else "aviso") if derivada else "ok",
                  "derivada de SECRET_KEY" if derivada else "propia", "Los datos sensibles se cifran con esta clave.",
                  "Genera una con «flask cifrado generar-clave»." if derivada else None))
    sin2fa = db.uno("SELECT COUNT(*) AS n FROM usuarios WHERE rol != 'cliente' AND activo = 1 AND totp_secreto IS NULL")["n"]
    out.append(_c("equipo_2fa", "Equipo sin verificación en dos pasos", ("falla" if prod else "aviso") if sin2fa else "ok", str(sin2fa),
                  accion="Cada persona del equipo la activa en Cuenta › Seguridad." if sin2fa else None))
    if con_bitacora:
        from . import auditoria
        b = auditoria.verificar()
        out.append(_c("bitacora", "Bitácora encadenada", "ok" if b["ok"] else "falla",
                      f"{b['registros']:,} registros".replace(",", ".") + ("" if b["ok"] else f" · se rompe en el #{b['fallo']}"),
                      f"Revisada completa {ahora()[:16].replace('T', ' ')} UTC.",
                      accion=None if b["ok"] else "Alguien modificó registros: avisa a Cumplimiento y conserva el respaldo."))
    else:
        guardada = db.uno("SELECT valor FROM ajustes WHERE clave = 'monitor.bitacora'")
        if guardada:
            out.append(json.loads(guardada["valor"]))
    c = db.uno("SELECT ts FROM reservas_cortes ORDER BY id DESC LIMIT 1")
    if c:
        dias = _hace(c["ts"]) / 1440
        out.append(_c("pasivos", "Prueba de pasivos", "aviso" if dias > 35 else "ok", f"último corte hace {int(dias)} días",
                      accion="Administración › Prueba de pasivos." if dias > 35 else None))

    # errores del servidor
    n = db.uno("SELECT COUNT(*) AS n FROM errores WHERE ts >= ?", (dia,))["n"]
    out.append(_c("errores", "Errores del servidor", "falla" if n >= 20 else "aviso" if n else "ok", f"{n} en 24 h",
                  accion="Revisa la lista de errores y el registro del servidor." if n else None))
    return out


def resumen(lista):
    peor = max((ORDEN[c["estado"]] for c in lista), default=0)
    return {0: "ok", 1: "aviso", 2: "falla"}[peor]


def vigilar(con_bitacora=False):
    """Revisa y avisa a Administración solo cuando un chequeo empeora (o se recupera de una falla). Devuelve la lista."""
    from . import notificaciones
    lista = chequeos(con_bitacora=con_bitacora)
    fila = db.uno("SELECT valor FROM ajustes WHERE clave = 'monitor.estado'")
    antes = json.loads(fila["valor"]) if fila else {}
    ahora_ = {c["clave"]: c["estado"] for c in lista}
    for c in lista:
        previo = antes.get(c["clave"], "ok")
        if ORDEN[c["estado"]] > ORDEN[previo]:
            notificaciones.notificar_rol(("admin",), f"{'Falla' if c['estado'] == 'falla' else 'Atención'}: {c['titulo']} — {c['valor']}."
                                         + (f" {c['accion']}" if c["accion"] else ""), "/admin/estado")
        elif previo == "falla" and c["estado"] == "ok":
            notificaciones.notificar_rol(("admin",), f"Se normalizó: {c['titulo']}.", "/admin/estado")
    if not con_bitacora and "bitacora" in antes:
        ahora_["bitacora"] = antes["bitacora"]
    b = next((c for c in lista if c["clave"] == "bitacora"), None)
    if con_bitacora and b:
        db.ejecutar("INSERT INTO ajustes (clave, valor, ts) VALUES ('monitor.bitacora', ?, ?) ON CONFLICT (clave) DO UPDATE SET"
                    " valor = excluded.valor, ts = excluded.ts", (json.dumps(b, ensure_ascii=False), ahora()))
    db.ejecutar("INSERT INTO ajustes (clave, valor, ts) VALUES ('monitor.estado', ?, ?) ON CONFLICT (clave) DO UPDATE SET valor = excluded.valor,"
                " ts = excluded.ts", (json.dumps(ahora_), ahora()))
    return lista


def registrar_error(exc):
    """Guarda un error del servidor sin datos personales (para el estado del sistema). Nunca levanta."""
    try:
        u = g.get("usuario")
        db.ejecutar("INSERT INTO errores (ts, rid, metodo, ruta, tipo, usuario_id) VALUES (?, ?, ?, ?, ?, ?)",
                    (ahora(), g.get("rid"), request.method, request.path[:200], type(exc).__name__[:80], u["id"] if u else None))
        db.ejecutar("DELETE FROM errores WHERE ts < ?", (iso(ahora_dt() - timedelta(days=30)),))
    except Exception:  # noqa: BLE001,S110  registrar un error nunca debe provocar otro
        pass


def recientes(limite=50):
    return db.todos("SELECT * FROM errores ORDER BY id DESC LIMIT ?", (limite,))


@click.command("vigilar")
@with_appcontext
def cmd_vigilar():
    """Revisa el estado del sistema (incluida la bitácora) y avisa a Administración si algo empeoró."""
    lista = vigilar(con_bitacora=True)
    for c in lista:
        click.echo(f"[{c['estado']:5}] {c['titulo']}: {c['valor']}")
    if resumen(lista) == "falla":
        raise SystemExit(2)
