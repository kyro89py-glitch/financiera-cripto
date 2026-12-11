"""Panel del equipo: resumen, operaciones, clientes y cumplimiento."""
import csv
import io
from decimal import Decimal

from flask import Blueprint, Response, abort, current_app, flash, g, jsonify, redirect, render_template, request, url_for

from datetime import timedelta

from . import (auditoria, cartera, comisiones, conciliacion, cuentas, db, documentos, ejecucion, exchange, graficos, operaciones,
               precios, seguridad)
from .dinero import fmt_num
from .formato import ESTADOS, TIPOS_OP, f_fecha, zona
from .tiempo import ahora_dt, iso, leer

bp = Blueprint("equipo", __name__, url_prefix="/equipo")

PALETA = ["#1D3FE0", "#F5A524", "#22B8A0", "#A66BFA", "#E3567A", "#7F93B0", "#E3B81F", "#3CA0E8", "#5BBF6A", "#C9423A"]


@bp.before_request
def _guardia():
    r = seguridad.exigir_sesion()
    if r:
        return r
    if not seguridad.puede("equipo.ver"):
        abort(403)
    return None


def _cliente_o_404(cid):
    c = db.uno("SELECT c.*, u.email, u.activo AS usuario_activo FROM clientes c LEFT JOIN usuarios u ON u.id = c.usuario_id"
               " WHERE c.id = ?", (cid,))
    if not c:
        abort(404)
    return c


@bp.get("/")
def resumen():
    pr = precios.vigentes()
    casa = cartera.resumen_casa(pr)
    vista = request.args.get("vista", "activo")
    clientes = db.todos("SELECT id, nombre, modelo, kyc_estado FROM clientes ORDER BY nombre")
    modelos = {m["codigo"]: m for m in db.todos("SELECT * FROM modelos")}
    abiertas = db.todos("SELECT * FROM operaciones WHERE estado IN ('pendiente', 'primera_firma', 'ejecutando')")
    neto = sum(o["monto_cent"] if o["tipo"] == "aporte" else -o["monto_cent"] for o in abiertas)
    if vista == "modelo":
        grupos = [{"label": modelos[k]["nombre"], "value": v, "col": modelos[k]["color"]} for k, v in casa["por_modelo"].items()]
    elif vista == "cliente":
        nombres = {c["id"]: c["nombre"] for c in clientes}
        grupos = [{"label": nombres[k], "value": v, "col": PALETA[i % len(PALETA)]}
                  for i, (k, v) in enumerate(sorted(casa["por_cliente"].items(), key=lambda x: -x[1]))]
    else:
        vista = "activo"
        grupos = [{"label": a["activo"] if a["activo"] != "USD" else "Saldo USD", "value": a["valor"], "col": a["color"]}
                  for a in casa["activos"]]
    top = sorted(((casa["por_cliente"].get(c["id"], 0), c) for c in clientes), key=lambda x: -x[0])[:6]
    serie = cartera.serie_casa()
    graf = graficos.linea(serie) if casa["total"] else None
    hoy = ahora_dt().astimezone(zona()).date()
    dias = [hoy - timedelta(days=13 - i) for i in range(14)]
    flujo = {d: [0, 0] for d in dias}
    for o in db.todos("SELECT tipo, liquidado_cent, resuelto_ts FROM operaciones WHERE estado = 'liquidada' AND tipo IN ('aporte', 'retiro')"
                      " AND resuelto_ts >= ?", (iso(ahora_dt() - timedelta(days=15)),)):
        d = leer(o["resuelto_ts"]).astimezone(zona()).date()
        if d in flujo:
            flujo[d][0 if o["tipo"] == "aporte" else 1] += o["liquidado_cent"]
    barras = graficos.barras([(f"{d.isoformat()}T12:00:00Z", a, r) for d, (a, r) in flujo.items()])
    entradas = sum(a for a, _ in flujo.values())
    salidas = sum(r for _, r in flujo.values())
    mas_antigua = min((o["creado"] for o in abiertas), default=None)
    ult_comision = (comisiones.resumen_periodos(1) or [None])[0]
    return render_template("equipo/resumen.html", casa=casa, vista=vista, datos3d={"titulo": "Activos bajo gestión", "grupos": grupos},
                           clientes=clientes, abiertas=abiertas, neto=neto, top=top, alertas=operaciones.alertas()[:6],
                           con_saldo=sum(1 for v in casa["por_cliente"].values() if v > 0), graf=graf, barras=barras,
                           entradas=entradas, salidas=salidas, mas_antigua=mas_antigua, ult_comision=ult_comision,
                           conc=conciliacion.estado())


@bp.get("/operaciones", endpoint="operaciones")
def operaciones_lista():
    filtro = request.args.get("ver", "abiertas")
    condiciones = {"abiertas": "o.estado IN ('pendiente', 'primera_firma', 'ejecutando')", "liquidadas": "o.estado = 'liquidada'",
                   "rechazadas": "o.estado IN ('rechazada', 'cancelada')", "todas": "1 = 1"}
    if filtro not in condiciones:
        filtro = "abiertas"
    orden = "o.creado ASC" if filtro == "abiertas" else "o.creado DESC"
    ops = db.todos(
        "SELECT o.*, c.nombre, c.documento, c.kyc_estado, c.origen_fondos FROM operaciones o JOIN clientes c ON c.id = o.cliente_id"
        f" WHERE {condiciones[filtro]} ORDER BY {orden}, o.id LIMIT 300")
    return render_template("equipo/operaciones.html", ops=ops, filtro=filtro,
                           requiere_origen=operaciones.requiere_origen, requiere_doble=operaciones.requiere_doble_firma)



@bp.route("/operaciones/<int:opid>", methods=["GET"])
def operacion(opid):
    op = db.uno("SELECT * FROM operaciones WHERE id = ?", (opid,))
    if not op:
        abort(404)
    cli = _cliente_o_404(op["cliente_id"])
    usuarios = {u["id"]: u for u in db.todos("SELECT id, nombre, rol FROM usuarios")}
    ordenes = db.todos("SELECT * FROM ordenes WHERE operacion_id = ? ORDER BY id", (opid,))
    asientos = db.todos("SELECT * FROM libro WHERE operacion_id = ? ORDER BY id", (opid,))
    pr = precios.vigentes()
    plan = []
    if op["estado"] in operaciones.ESTADOS_ABIERTOS and op["tipo"] == "aporte" and op["modelo"]:
        for a, pb in cartera.pesos_modelo(op["modelo"]):
            usd = op["monto_cent"] * pb // 10000
            p = pr.get(a)
            plan.append({"activo": a, "pb": pb, "usd": usd, "precio": p["precio"] if p else None,
                         "unidades": (Decimal(usd) / 100 / p["precio"]) if p else None})
    _, valor = cartera.posiciones(cli["id"], pr)
    modelo = db.uno("SELECT * FROM modelos WHERE codigo = ?", (op["modelo"],)) if op["modelo"] else None
    from . import cuentas_retiro
    cuenta = cuentas_retiro.obtener(cli["id"], op["cuenta_retiro_id"]) if op["cuenta_retiro_id"] else None
    return render_template("equipo/operacion.html", op=op, cli=cli, usuarios=usuarios, ordenes=ordenes, asientos=asientos,
                           cuenta=cuenta, numero_completo=g.get("numero_cuenta"),
                           requisitos=operaciones.requisitos(op, cli, g.usuario), plan=plan, valor=valor, modelo=modelo,
                           doble=operaciones.requiere_doble_firma(op), tramos=ejecucion.tramos(opid),
                           estados_tramo=ejecucion.ESTADOS_TRAMO, pausada=ejecucion.pausada(), modo=exchange.modo())


@bp.post("/operaciones/<int:opid>/cuenta")
@seguridad.requiere("operaciones.aprobar")
def operacion_cuenta(opid):
    """Muestra el número completo de la cuenta de destino para hacer el pago. Queda en la bitácora."""
    from . import cuentas_retiro
    op = db.uno("SELECT * FROM operaciones WHERE id = ? AND tipo = 'retiro'", (opid,))
    if not op or not op["cuenta_retiro_id"]:
        abort(404)
    g.numero_cuenta = cuentas_retiro.numero_completo(op["cuenta_retiro_id"], g.usuario, opid)
    return operacion(opid)


@bp.post("/operaciones/<int:opid>/reintentar", endpoint="reintentar")
@seguridad.requiere("operaciones.aprobar")
def reintentar(opid):
    try:
        r = ejecucion.reintentar(opid, g.usuario)
        flash("Ejecución completada y operación liquidada." if r == "liquidada" else
              "La ejecución sigue incompleta. Revisa la nota de cada tramo.", "ok" if r == "liquidada" else "error")
    except ejecucion.ErrorEjecucion as e:
        flash(str(e), "error")
    return redirect(url_for("equipo.operacion", opid=opid))


@bp.post("/operaciones/<int:opid>/aprobar")
@seguridad.requiere("operaciones.aprobar")
def aprobar(opid):
    try:
        r = operaciones.aprobar(opid, g.usuario)
        if r == "incompleta":
            flash(f"Operación #{opid} aprobada, pero la ejecución quedó incompleta. Revisa los tramos y reintenta.", "error")
        else:
            flash("Primera firma registrada. Falta la segunda firma de Cumplimiento." if r == "primera_firma"
                  else f"Operación #{opid} aprobada y liquidada.", "ok")
    except operaciones.ErrorNegocio as e:
        flash(str(e), "error")
    return redirect(url_for("equipo.operacion", opid=opid))


@bp.post("/operaciones/<int:opid>/rechazar")
@seguridad.requiere("operaciones.aprobar")
def rechazar(opid):
    try:
        operaciones.rechazar(opid, g.usuario, request.form.get("motivo"))
        flash(f"Operación #{opid} rechazada.", "ok")
    except operaciones.ErrorNegocio as e:
        flash(str(e), "error")
    return redirect(url_for("equipo.operacion", opid=opid))


@bp.get("/clientes")
def clientes():
    q = (request.args.get("q") or "").strip()
    sql = ("SELECT c.*, u.email FROM clientes c LEFT JOIN usuarios u ON u.id = c.usuario_id")
    args = ()
    if q:
        sql += " WHERE c.nombre LIKE ? OR c.documento LIKE ? OR u.email LIKE ?"
        args = (f"%{q}%",) * 3
    filas = db.todos(sql + " ORDER BY c.nombre LIMIT 500", args)
    casa = cartera.resumen_casa()
    modelos = {m["codigo"]: m["nombre"] for m in db.todos("SELECT codigo, nombre FROM modelos")}
    return render_template("equipo/clientes.html", filas=filas, q=q, valores=casa["por_cliente"], modelos=modelos)


@bp.route("/clientes/nuevo", methods=["GET", "POST"])
@seguridad.requiere("clientes.crear")
def cliente_nuevo():
    error = None
    form = {k: "" for k in ("nombre", "documento", "tipo", "telefono", "email", "perfil_riesgo", "modelo")}
    form.update(tipo="persona", perfil_riesgo="moderado", modelo="equilibrio")
    if request.method == "POST":
        form = {k: (request.form.get(k) or "").strip() for k in form}
        try:
            cid, clave = cuentas.crear_cliente(form, creador=g.usuario)
            cli = _cliente_o_404(cid)
            return render_template("equipo/clave_temporal.html", cli=cli, clave=clave, nuevo=True)
        except cuentas.ErrorDatos as e:
            error = str(e)
    return render_template("equipo/cliente_nuevo.html", form=form, error=error, modelos=cartera.modelos())


@bp.route("/autorizaciones", methods=["GET", "POST"])
def autorizaciones():
    """Acciones críticas pedidas por el equipo: las aprueba o rechaza otra persona con permiso; quien pidió puede cancelar."""
    from . import autorizaciones as aut
    if request.method == "POST":
        f = request.form
        try:
            if f.get("decision") == "cancelar":
                aut.cancelar(f.get("id", type=int), g.usuario)
                flash("Pedido cancelado.", "ok")
            else:
                r = aut.resolver(f.get("id", type=int), f.get("decision") == "aprobar", f.get("nota"), g.usuario)
                flash(("Autorizado. " + r) if r else "Rechazado. Se avisó a quien lo pidió.", "ok")
        except aut.ErrorAutorizacion as e:
            flash(str(e), "error")
        return redirect(url_for("equipo.autorizaciones"))
    import json as _json
    lista = [dict(a) | {"det": _json.loads(a["detalle"])} for a in aut.lista()]
    return render_template("equipo/autorizaciones.html", lista=lista, estados=aut.ESTADOS, acciones=aut.ACCIONES,
                           puede_resolver=seguridad.puede("autorizaciones.resolver"), vigencia=aut.VIGENCIA_H)


@bp.route("/incidencias", methods=["GET", "POST"])
@seguridad.requiere("incidencias.gestionar")
def incidencias():
    from . import incidencias as inc
    if request.method == "POST":
        try:
            iid = inc.crear(request.form.to_dict(), g.usuario)
            flash("Incidencia registrada.", "ok")
            return redirect(url_for("equipo.incidencia", iid=iid))
        except inc.ErrorIncidencia as e:
            flash(str(e), "error")
            return redirect(url_for("equipo.incidencias", nueva=1))
    estado = request.args.get("estado") if request.args.get("estado") in (*inc.ESTADOS, "activas", "todas") else "activas"
    sev = request.args.get("sev") if request.args.get("sev") in inc.SEVERIDADES else None
    conteo = {r["estado"]: r["n"] for r in db.todos("SELECT estado, COUNT(*) AS n FROM incidencias GROUP BY estado")}
    return render_template("equipo/incidencias.html", lista=inc.listar(None if estado == "todas" else estado, sev), estado=estado, sev=sev,
                           conteo=conteo, categorias=inc.CATEGORIAS, severidades=inc.SEVERIDADES, estados=inc.ESTADOS,
                           equipo=db.todos("SELECT id, nombre, rol FROM usuarios WHERE rol != 'cliente' AND activo = 1 ORDER BY nombre"),
                           cliente_pre=request.args.get("cliente") or "")


@bp.route("/incidencias/<int:iid>", methods=["GET", "POST"])
@seguridad.requiere("incidencias.gestionar")
def incidencia(iid):
    from . import incidencias as inc
    if request.method == "POST":
        try:
            inc.actualizar(iid, request.form.to_dict(), g.usuario)
            flash("Incidencia actualizada.", "ok")
        except inc.ErrorIncidencia as e:
            flash(str(e), "error")
        return redirect(url_for("equipo.incidencia", iid=iid))
    i, notas = inc.detalle(iid)
    if not i:
        abort(404)
    return render_template("equipo/incidencia.html", i=i, notas=notas, categorias=inc.CATEGORIAS, severidades=inc.SEVERIDADES, estados=inc.ESTADOS,
                           equipo=db.todos("SELECT id, nombre, rol FROM usuarios WHERE rol != 'cliente' AND activo = 1 ORDER BY nombre"))


@bp.post("/clientes/<int:cid>/datos-sensibles")
@seguridad.requiere("clientes.datos_sensibles")
def cliente_datos_sensibles(cid):
    """Muestra una vez los datos personales completos y deja registrado quién los vio, cuándo y por qué."""
    motivo = " ".join((request.form.get("motivo") or "").split())[:200]
    if len(motivo) < 5:
        flash("Indica el motivo de la consulta: queda en la bitácora.", "error")
        return redirect(url_for("equipo.cliente", cid=cid) + "#identidad")
    cli = _cliente_o_404(cid)
    auditoria.registrar("cliente.datos_vistos", f"cliente:{cid}", {"texto": f"Consultó los datos personales completos de {cli['nombre']}. Motivo: {motivo}"})
    return cliente(cid, revelar=True)


@bp.get("/clientes/<int:cid>")
def cliente(cid, revelar=False):
    cli = _cliente_o_404(cid)
    filas, total = cartera.posiciones(cid)
    ops = db.todos("SELECT * FROM operaciones WHERE cliente_id = ? ORDER BY creado DESC LIMIT 50", (cid,))
    usuarios = {u["id"]: u for u in db.todos("SELECT id, nombre FROM usuarios")}
    modelo = db.uno("SELECT * FROM modelos WHERE codigo = ?", (cli["modelo"],))
    acepto = db.uno("SELECT terminos_version, terminos_ts FROM usuarios WHERE id = ?", (cli["usuario_id"],)) if cli["usuario_id"] else None
    from . import cuenta as cuenta_mod
    from . import incidencias as inc
    from . import niveles
    from .transferencias import del_cliente as envios
    u = db.uno("SELECT * FROM usuarios WHERE id = ?", (cli["usuario_id"],)) if cli["usuario_id"] else None
    ident = None
    if u:
        enmascarar = (lambda t: t) if revelar else (lambda t: (t[:2] + "•" * max(0, len(t) - 4) + t[-2:]) if t and len(t) > 4 else ("••••" if t else None))
        ident = {"codigo": cuenta_mod.codigo(u["id"]), "usuario": u["usuario"], "estado": u["estado_cuenta"], "dos_pasos": bool(u["totp_secreto"]),
                 "ultimo": u["ultimo_ingreso"], "alta": u["creado"], "telefono": enmascarar(u["telefono"]), "direccion": enmascarar(u["direccion"]),
                 "ciudad": u["ciudad"], "pais": u["pais"], "nacimiento": u["nacimiento"] if revelar else ("••••-••-••" if u["nacimiento"] else None),
                 "sesiones": db.uno("SELECT COUNT(*) AS n FROM sesiones WHERE usuario_id = ? AND cerrada IS NULL", (u["id"],))["n"],
                 "nivel": niveles.nivel(cli, u) if hasattr(niveles, "nivel") else None}
    actividad = db.todos("SELECT ts, accion, detalle, ip, actor FROM bitacora WHERE usuario_id = ? OR objeto IN (?, ?) ORDER BY id DESC LIMIT 25",
                         (cli["usuario_id"] or -1, f"cliente:{cid}", f"usuario:{cli['usuario_id']}"))
    solicitudes = db.todos("SELECT * FROM solicitudes_cuenta WHERE usuario_id = ? ORDER BY id DESC LIMIT 10", (cli["usuario_id"] or -1,))
    return render_template("equipo/cliente.html", cli=cli, filas=filas, total=total, ops=ops, usuarios=usuarios, envios=envios(cid, 30),
                           ident=ident, revelar=revelar, actividad=actividad, solicitudes=solicitudes,
                           incidencias_cli=inc.listar(None, None, cid, 10), estados_inc=inc.ESTADOS, sev_inc=inc.SEVERIDADES,
                           modelo=modelo, aportado=cartera.aportado_neto(cid), legajo=documentos.legajo(cli),
                           tipos=documentos.TIPOS[cli["tipo"]], estados_doc=documentos.ESTADOS, acepto=acepto,
                           faltan=documentos.faltantes(cli), periodos=cartera.periodos_cliente(cli))


@bp.post("/clientes/<int:cid>/kyc")
@seguridad.requiere("clientes.kyc")
def cliente_kyc(cid):
    _cliente_o_404(cid)
    try:
        cuentas.marcar_kyc(cid, request.form.get("estado"), request.form.get("nota"), g.usuario)
        flash("Verificación actualizada.", "ok")
    except cuentas.ErrorDatos as e:
        flash(str(e), "error")
    return redirect(url_for("equipo.cliente", cid=cid))


@bp.post("/clientes/<int:cid>/origen-fondos")
@seguridad.requiere("clientes.origen")
def cliente_origen(cid):
    _cliente_o_404(cid)
    try:
        cuentas.registrar_origen(cid, request.form.get("origen"), g.usuario)
        flash("Origen de fondos registrado.", "ok")
    except cuentas.ErrorDatos as e:
        flash(str(e), "error")
    return redirect(url_for("equipo.cliente", cid=cid))


@bp.post("/clientes/<int:cid>/clave")
@seguridad.requiere("clientes.clave")
def cliente_clave(cid):
    cli = _cliente_o_404(cid)
    if not cli["usuario_id"]:
        abort(400)
    clave = seguridad.clave_temporal()
    with db.transaccion() as c:
        c.execute("UPDATE usuarios SET clave_hash = ?, debe_cambiar_clave = 1, sesion_ver = sesion_ver + 1, fallos = 0,"
                  " bloqueado_hasta = NULL WHERE id = ?", (seguridad.hash_clave(clave), cli["usuario_id"]))
        auditoria.registrar("cliente.clave", f"cliente:{cid}",
                            {"texto": f"Generó una contraseña temporal para {cli['nombre']}."})
    return render_template("equipo/clave_temporal.html", cli=cli, clave=clave, nuevo=False)


@bp.get("/cumplimiento")
@seguridad.requiere("cumplimiento.ver")
def cumplimiento():
    pendientes = db.todos("SELECT * FROM clientes WHERE kyc_estado != 'verificado' ORDER BY creado")
    return render_template("equipo/cumplimiento.html", alertas=operaciones.alertas(), cadena=auditoria.verificar(),
                           pendientes=pendientes)


@bp.route("/noticias", methods=["GET", "POST"])
@seguridad.requiere("contenido.publicar")
def noticias():
    """Noticias y acontecimientos: carga manual con fuente y fecha, importación de canales RSS/Atom y revisión antes de publicar."""
    from . import noticias as nm
    if request.method == "POST":
        f = request.form
        try:
            if f.get("accion") == "crear":
                nm.crear(f.to_dict() | {"activos": f.getlist("activos")}, g.usuario)
                flash("Publicada. Ya la ven los clientes en Mercados.", "ok")
            elif f.get("accion") == "estado":
                nm.cambiar_estado(f.get("id", type=int), f.get("estado"), g.usuario)
                flash("Estado actualizado.", "ok")
            elif f.get("accion") == "importar":
                fuente = " ".join((f.get("fuente") or "").split())
                if len(fuente) < 2:
                    raise nm.ErrorNoticia("Indica el nombre del medio.")
                try:
                    datos = nm.descargar(f.get("url"))
                except nm.ErrorNoticia:
                    raise
                except Exception as e:  # noqa: BLE001  red, certificado, tiempo de espera
                    raise nm.ErrorNoticia(f"No se pudo descargar el canal ({type(e).__name__}). Revisa la dirección o la conexión del servidor.") from None
                nuevos, omitidos = nm.importar(datos, fuente, g.usuario)
                flash(f"{nuevos} noticias nuevas quedaron en revisión ({omitidos} omitidas por repetidas o incompletas).", "ok")
            elif f.get("accion") == "fuente":
                nm.agregar_fuente(f.get("nombre"), f.get("url"), f.get("cada"), g.usuario)
                flash("Fuente registrada: se importa sola con la frecuencia elegida. Lo importado queda en revisión.", "ok")
            elif f.get("accion") in ("quitar", "pausar", "activar"):
                nm.cambiar_fuente(f.get("id", type=int), f.get("accion"), g.usuario)
                flash("Fuente actualizada.", "ok")
            elif f.get("accion") == "importar_fuente":
                fila = db.uno("SELECT * FROM fuentes_noticias WHERE id = ?", (f.get("id", type=int),))
                if not fila:
                    raise nm.ErrorNoticia("No existe esa fuente.")
                nuevos, omitidos = nm.importar_fuente(fila, g.usuario)
                flash(f"{fila['nombre']}: {nuevos} nuevas en revisión, {omitidos} omitidas.", "ok")
        except nm.ErrorNoticia as e:
            flash(str(e), "error")
        return redirect(url_for("equipo.noticias", estado=request.args.get("estado")))
    estado = request.args.get("estado") if request.args.get("estado") in nm.ESTADOS else None
    conteo = {r["estado"]: r["n"] for r in db.todos("SELECT estado, COUNT(*) AS n FROM noticias GROUP BY estado")}
    return render_template("equipo/noticias.html", lista=nm.todas(estado), estado=estado, estados=nm.ESTADOS, tipos=nm.TIPOS,
                           importancia=nm.IMPORTANCIA, conteo=conteo, activos=db.todos("SELECT codigo FROM activos WHERE habilitado = 1 ORDER BY codigo"),
                           fuentes=nm.fuentes(), frecuencias=nm.FRECUENCIAS)


@bp.route("/solicitudes", methods=["GET", "POST"])
@seguridad.requiere("cuenta.solicitudes")
def solicitudes():
    """Correcciones de datos verificados y cierres de cuenta: los resuelve una persona distinta de quien los pidió."""
    import json

    from . import cuenta
    if request.method == "POST":
        try:
            cuenta.resolver_solicitud(request.form.get("id", type=int), request.form.get("decision") == "aprobar",
                                      request.form.get("nota"), g.usuario)
            flash("Solicitud resuelta. La persona recibió un aviso.", "ok")
        except cuenta.ErrorCuenta as e:
            flash(str(e), "error")
        return redirect(url_for("equipo.solicitudes"))
    filas = db.todos("SELECT s.*, u.nombre, u.email, u.nacimiento, c.id AS cliente_id, c.documento, r.nombre AS revisor FROM solicitudes_cuenta s"
                     " JOIN usuarios u ON u.id = s.usuario_id LEFT JOIN clientes c ON c.usuario_id = u.id"
                     " LEFT JOIN usuarios r ON r.id = s.resuelta_por ORDER BY s.estado = 'abierta' DESC, s.id DESC LIMIT 200")
    lista = []
    for f in filas:
        d = dict(f)
        d["det"] = json.loads(f["detalle"])
        cli = db.uno("SELECT * FROM clientes WHERE id = ?", (f["cliente_id"],)) if f["cliente_id"] else None
        d["bloqueos"] = cuenta.pendientes_para_cerrar(cli) if f["tipo"] == "cierre" and f["estado"] == "abierta" else []
        lista.append(d)
    return render_template("equipo/solicitudes.html", lista=lista, campos=cuenta.CAMPOS_VERIFICADOS, estados=cuenta.ESTADOS_SOLICITUD)


@bp.get("/bitacora")
@seguridad.requiere("cumplimiento.ver")
def bitacora():
    q = (request.args.get("q") or "").strip()
    pagina = max(1, request.args.get("p", 1, type=int))
    sql, args = "SELECT * FROM bitacora", ()
    if q:
        sql += " WHERE actor LIKE ? OR accion LIKE ? OR detalle LIKE ?"
        args = (f"%{q}%",) * 3
    filas = db.todos(sql + " ORDER BY id DESC LIMIT 51 OFFSET ?", args + ((pagina - 1) * 50,))
    return render_template("equipo/bitacora.html", filas=filas[:50], hay_mas=len(filas) > 50, pagina=pagina, q=q,
                           texto=auditoria.texto)


@bp.get("/reportes/criptoactivos.csv")
@seguridad.requiere("reportes.exportar")
def reporte_criptoactivos():
    """Resumen anual por cliente (compras, ventas y tenencia al cierre), como base para las declaraciones informativas."""
    try:
        anio = int(request.args.get("anio") or ahora_dt().astimezone(zona()).year)
    except ValueError:
        abort(400)
    ini, fin = f"{anio}-01-01T03:00:00Z", f"{anio + 1}-01-01T03:00:00Z"
    corte = min(fin, iso(ahora_dt()))
    salida = io.StringIO()
    w = csv.writer(salida, delimiter=";")
    w.writerow(["Año", "Cliente", "Documento", "Tipo", "Compras (USD)", "Ventas (USD)", "Cantidad de órdenes",
                "Depósitos (USD)", "Retiros (USD)", "Tenencia al cierre (USD)", "Detalle de tenencia"])
    for c in db.todos("SELECT * FROM clientes ORDER BY nombre"):
        o = db.uno("SELECT COALESCE(SUM(CASE WHEN lado = 'compra' THEN importe_cent END), 0) AS compras,"
                   " COALESCE(SUM(CASE WHEN lado = 'venta' THEN importe_cent END), 0) AS ventas, COUNT(*) AS n"
                   " FROM ordenes WHERE cliente_id = ? AND ts >= ? AND ts < ?", (c["id"], ini, fin))
        f = db.uno("SELECT COALESCE(SUM(CASE WHEN tipo = 'aporte' THEN liquidado_cent END), 0) AS dep,"
                   " COALESCE(SUM(CASE WHEN tipo = 'retiro' THEN liquidado_cent END), 0) AS ret FROM operaciones"
                   " WHERE cliente_id = ? AND estado = 'liquidada' AND resuelto_ts >= ? AND resuelto_ts < ?", (c["id"], ini, fin))
        total, filas = cartera.valor_en(c["id"], corte)
        if not (o["n"] or f["dep"] or f["ret"] or total):
            continue
        detalle = ", ".join(f"{x['activo']} {fmt_num(Decimal(x['unidades']) / (100 if x['activo'] == 'USD' else 10 ** 8), 2 if x['activo'] == 'USD' else 8)}"
                            for x in filas)
        w.writerow([anio, c["nombre"], c["documento"], c["tipo"]] + [fmt_num(Decimal(v) / 100, 2) for v in (o["compras"], o["ventas"])]
                   + [o["n"]] + [fmt_num(Decimal(v) / 100, 2) for v in (f["dep"], f["ret"], total)] + [detalle])
    auditoria.registrar("reporte.criptoactivos", "reportes", {"texto": f"Exportó el resumen anual de criptoactivos de {anio}."},
                        usuario=g.usuario)
    return Response("\ufeff" + salida.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="criptoactivos-{anio}.csv"'})


@bp.get("/reportes/operaciones.csv")
@seguridad.requiere("reportes.exportar")
def reporte_operaciones():
    desde = request.args.get("desde") or "2000-01-01"
    hasta = request.args.get("hasta") or "2999-12-31"
    filas = db.todos(
        "SELECT o.*, c.nombre, c.documento, c.tipo AS tipo_cliente FROM operaciones o JOIN clientes c ON c.id = o.cliente_id"
        " WHERE substr(o.creado, 1, 10) BETWEEN ? AND ? ORDER BY o.creado", (desde, hasta))
    buf = io.StringIO()
    buf.write("﻿")
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Operación", "Fecha", "Cliente", "Documento", "Tipo de cliente", "Tipo", "Estado", "Monto USD",
                "Liquidado USD", "Referencia", "Motivo"])
    for o in filas:
        w.writerow([o["id"], f_fecha(o["creado"]), o["nombre"], o["documento"], o["tipo_cliente"], TIPOS_OP[o["tipo"]],
                    ESTADOS[o["estado"]][1], fmt_num(Decimal(o["monto_cent"]) / 100),
                    fmt_num(Decimal(o["liquidado_cent"]) / 100) if o["liquidado_cent"] is not None else "",
                    o["referencia"] or "", o["motivo"] or ""])
    auditoria.registrar("reporte.exportado", "operaciones",
                        {"texto": f"Exportó el reporte de operaciones del {desde} al {hasta} ({len(filas)} filas)."})
    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="operaciones-{desde}-{hasta}.csv"'})


@bp.post("/clientes/<int:cid>/documentos")
@seguridad.requiere("documentos.subir")
def cliente_documento(cid):
    cli = _cliente_o_404(cid)
    archivo = request.files.get("archivo")
    try:
        if not archivo or not archivo.filename:
            raise documentos.ErrorDocumento("Elige un archivo.")
        documentos.guardar(cli, request.form.get("tipo"), archivo.filename, archivo.read(), g.usuario)
        flash("Documento agregado al legajo.", "ok")
    except documentos.ErrorDocumento as e:
        flash(str(e), "error")
    return redirect(url_for("equipo.cliente", cid=cid) + "#legajo")


@bp.post("/documentos/<int:did>/revisar")
@seguridad.requiere("documentos.revisar")
def documento_revisar(did):
    d = db.uno("SELECT cliente_id FROM documentos WHERE id = ?", (did,))
    if not d:
        abort(404)
    try:
        documentos.revisar(did, request.form.get("estado"), request.form.get("nota"), g.usuario)
        flash("Revisión guardada.", "ok")
    except documentos.ErrorDocumento as e:
        flash(str(e), "error")
    destino = request.form.get("volver")
    if destino == "cola":
        return redirect(url_for("equipo.documentos"))
    return redirect(url_for("equipo.cliente", cid=d["cliente_id"]) + "#legajo")


@bp.get("/documentos", endpoint="documentos")
@seguridad.requiere("cumplimiento.ver")
def documentos_cola():
    return render_template("equipo/documentos.html", pendientes=documentos.pendientes_revision(),
                           nombre_tipo=documentos.nombre_tipo)



@bp.route("/conciliacion", methods=["GET", "POST"], endpoint="conciliacion")
@seguridad.requiere("cumplimiento.ver")
def conciliacion_ver():
    error = None
    valores = {}
    if request.method == "POST":
        if not seguridad.puede("conciliacion.registrar"):
            abort(403)
        valores = {a: request.form.get(f"real_{a}", "") for a in conciliacion.activos_a_conciliar()}
        try:
            conciliacion.registrar(valores, request.form.get("nota"), g.usuario)
            flash("Conciliación registrada.", "ok")
            return redirect(url_for("equipo.conciliacion"))
        except conciliacion.ErrorConciliacion as e:
            error = str(e)
    elif request.args.get("desde") == "exchange" and exchange.modo() == "binance":
        try:
            valores = conciliacion.valores_exchange()
            flash("Saldos de Binance cargados en el formulario. Completa el saldo bancario en dólares, revisa y registra.", "ok")
        except exchange.ErrorExchange as e:
            error = f"No se pudieron traer los saldos de Binance: {e}"
    info = cartera.info_activos()
    return render_template("equipo/conciliacion.html", libro=conciliacion.saldos_libro(), activos=conciliacion.activos_a_conciliar(),
                           info=info, historial=conciliacion.historial(), estado=conciliacion.estado(), error=error, valores=valores,
                           modo=exchange.modo())



@bp.get("/clientes/<int:cid>/estado-de-cuenta/<periodo>", endpoint="estado_mensual")
def estado_mensual(cid, periodo):
    cli = _cliente_o_404(cid)
    periodos = cartera.periodos_cliente(cli)
    if periodo not in periodos:
        abort(404)
    return render_template("estado_cuenta.html", cli=cli, ec=cartera.estado_cuenta(cli, periodo), periodos=periodos,
                           url_periodo=lambda p: url_for("equipo.estado_mensual", cid=cid, periodo=p),
                           url_csv=None, volver=url_for("equipo.cliente", cid=cid))


# ---------- antilavado (S-06) ----------
@bp.route("/antilavado", methods=["GET", "POST"])
@seguridad.requiere("cumplimiento.ver")
def antilavado():
    from . import antilavado as aml
    if request.method == "POST":
        if not seguridad.puede("antilavado.resolver"):
            abort(403)
        try:
            aml.resolver(request.form.get("alerta", type=int), request.form.get("estado"), request.form.get("nota"), g.usuario)
            flash("Alerta resuelta y registrada en la bitácora.", "ok")
        except ValueError as e:
            flash(str(e), "error")
        return redirect(url_for("equipo.antilavado"))
    listas = db.todos("SELECT lista, COUNT(*) AS n, MAX(cargada) AS cargada FROM listas_sanciones GROUP BY lista")
    from . import niveles as niv
    return render_template("equipo/antilavado.html", abiertas=aml.abiertas(), resueltas=aml.resueltas(30), reglas=aml.REGLAS,
                           niveles=aml.NIVELES, listas=listas, umbral=niv.valor("UMBRAL_AML_USD"),
                           par={k: aml.parametro(k) for k in aml.PARAMETROS})


@bp.route("/antilavado/reglas", methods=["GET", "POST"])
@seguridad.requiere("cumplimiento.ver")
def antilavado_reglas():
    """Parámetros de las reglas antilavado. Un cambio se aplica recién cuando otra persona lo autoriza."""
    from . import antilavado as aml
    from . import autorizaciones as aut
    if request.method == "POST":
        if not seguridad.puede("aml.reglas"):
            abort(403)
        pedido = {}
        for k in aml.PARAMETROS:
            t = (request.form.get(k) or "").replace(".", "").strip()
            if t.isdigit():
                pedido[k] = int(t)
        try:
            aut.solicitar("reglas_aml", {"cambios": pedido}, request.form.get("motivo"), g.usuario)
            flash("Pedido registrado: las reglas cambian cuando otra persona lo autorice.", "ok")
        except aut.ErrorAutorizacion as e:
            flash(str(e), "error")
        return redirect(url_for("equipo.antilavado_reglas"))
    pendientes = db.todos("SELECT * FROM autorizaciones WHERE accion = 'reglas_aml' AND estado = 'pendiente'")
    return render_template("equipo/antilavado_reglas.html", parametros=aml.PARAMETROS, valores={k: aml.parametro(k) for k in aml.PARAMETROS},
                           pendientes=pendientes)


@bp.get("/antilavado/alertas/<int:aid>/expediente")
@seguridad.requiere("clientes.datos_sensibles")
def antilavado_expediente(aid):
    """Expediente imprimible de una alerta: base para preparar un reporte de operación sospechosa (ROS). La consulta queda
    registrada porque reúne datos personales y financieros completos."""
    from datetime import timedelta

    from . import antilavado as aml
    from .tiempo import ahora_dt, iso
    a = db.uno("SELECT * FROM alertas_aml WHERE id = ?", (aid,))
    if not a:
        abort(404)
    cli = db.uno("SELECT * FROM clientes WHERE id = ?", (a["cliente_id"],))
    u = db.uno("SELECT * FROM usuarios WHERE id = ?", (cli["usuario_id"],)) if cli["usuario_id"] else None
    desde = iso(ahora_dt() - timedelta(days=90))
    ops = db.todos("SELECT * FROM operaciones WHERE cliente_id = ? AND creado >= ? ORDER BY creado", (cli["id"], desde))
    envios = db.todos("SELECT t.*, d.nombre AS de_nombre, x.nombre AS a_nombre FROM transferencias t JOIN clientes d ON d.id = t.de_cliente"
                      " JOIN clientes x ON x.id = t.a_cliente WHERE (t.de_cliente = ? OR t.a_cliente = ?) AND t.ts >= ? ORDER BY t.ts",
                      (cli["id"], cli["id"], desde))
    otras = db.todos("SELECT * FROM alertas_aml WHERE cliente_id = ? AND id != ? ORDER BY creada DESC LIMIT 20", (cli["id"], aid))
    auditoria.registrar("aml.expediente", f"cliente:{cli['id']}", {"texto": f"Abrió el expediente de la alerta antilavado #{aid} de {cli['nombre']}."})
    from .formato import f_fecha
    from .tiempo import ahora
    return render_template("equipo/expediente_aml.html", a=a, cli=cli, u=u, ops=ops, envios=envios, otras=otras, reglas=aml.REGLAS,
                           niveles=aml.NIVELES, ahora_txt=f_fecha(ahora()))


@bp.post("/clientes/<int:cid>/diligencia")
@seguridad.requiere("clientes.kyc")
def diligencia(cid):
    from . import antilavado as aml
    cli = db.uno("SELECT * FROM clientes WHERE id = ?", (cid,))
    if not cli:
        abort(404)
    f = request.form
    pep = 1 if f.get("pep") == "si" else 0
    datos = (pep, (f.get("pep_cargo") or "").strip()[:120] or None, (f.get("nacionalidad") or "").strip()[:60] or None,
             (f.get("domicilio_fiscal") or "").strip()[:200] or None)
    db.ejecutar("UPDATE clientes SET pep = ?, pep_cargo = ?, nacionalidad = ?, domicilio_fiscal = ? WHERE id = ?", (*datos, cid))
    auditoria.registrar("cliente.diligencia", f"cliente:{cid}",
                        {"texto": f"Actualizó la debida diligencia de {cli['nombre']}: {'PEP' if pep else 'no PEP'}"
                                  f"{', ' + datos[1] if datos[1] else ''}."})
    n = aml.evaluar(cid)
    flash("Debida diligencia guardada." + (f" Se generaron {n} alertas." if n else ""), "ok")
    return redirect(url_for("equipo.cliente", cid=cid) + "#diligencia")


@bp.route("/verificar-comprobante", methods=["GET", "POST"])
@seguridad.requiere("equipo.ver")
def verificar_comprobante():
    """Comprueba que un comprobante impreso o en PDF no fue alterado: recalcula la huella con los datos del sistema."""
    from . import comprobantes
    resultado = None
    datos = {"codigo": "", "huella": ""}
    if request.method == "POST":
        datos = {"codigo": (request.form.get("codigo") or "").strip()[:20], "huella": (request.form.get("huella") or "").strip()[:40]}
        estado, fila, clase = comprobantes.verificar(datos["codigo"], datos["huella"])
        resultado = {"estado": estado, "fila": fila, "clase": clase,
                     "rastro": comprobantes.rastro(clase, fila["id"]) if fila else []}
        auditoria.registrar("comprobante.verificado", None, {"texto": f"Verificó el comprobante {datos['codigo'].upper()}: {estado}."})
    return render_template("equipo/verificar.html", resultado=resultado, datos=datos)


# ---------- soporte ----------
@bp.get("/soporte")
@seguridad.requiere("soporte.atender")
def soporte():
    from . import soporte as sp
    estado = request.args.get("estado") if request.args.get("estado") in sp.ESTADOS else None
    conteo = {r["estado"]: r["n"] for r in db.todos("SELECT estado, COUNT(*) AS n FROM consultas GROUP BY estado")}
    from .tiempo import ahora_dt, leer
    ahora_ = ahora_dt()
    cola = [dict(c, espera_min=(ahora_ - leer(c["espera_desde"])).total_seconds() / 60 if c["espera_desde"] else None) for c in sp.cola(estado)]
    return render_template("equipo/soporte.html", cola=cola, estado=estado, estados=sp.ESTADOS, categorias=sp.CATEGORIAS, conteo=conteo,
                           objetivo=sp.objetivo_min())


@bp.get("/soporte/tiempos")
@seguridad.requiere("soporte.atender")
def soporte_tiempos():
    from . import soporte as sp
    dias = request.args.get("dias", 30, type=int)
    dias = dias if dias in (7, 30, 90) else 30
    return render_template("equipo/soporte_tiempos.html", m=sp.metricas(dias), categorias=sp.CATEGORIAS, minimo=sp.MIN_PARA_PUBLICAR)


@bp.route("/soporte/<int:cid>", methods=["GET", "POST"])
@seguridad.requiere("soporte.atender")
def soporte_consulta(cid):
    from . import soporte as sp
    q = db.uno("SELECT q.*, u.nombre, u.email FROM consultas q JOIN usuarios u ON u.id = q.usuario_id WHERE q.id = ?", (cid,))
    if not q:
        abort(404)
    en_vivo = request.headers.get("X-Requested-With") == "fetch"
    if request.method == "POST":
        try:
            if request.form.get("accion") == "cerrar":
                sp.cerrar(cid, g.usuario, True)
                flash("Consulta cerrada.", "ok")
            else:
                sp.responder(cid, g.usuario, request.form.get("texto"), True)
                if not en_vivo:
                    flash("Respuesta enviada: el cliente recibe un aviso.", "ok")
        except sp.ErrorSoporte as e:
            if en_vivo:
                return jsonify({"error": str(e)}), 400
            flash(str(e), "error")
        if en_vivo:
            return jsonify({"ok": True})
        return redirect(url_for("equipo.soporte_consulta", cid=cid))
    sp.marcar_visto(cid, True)
    return render_template("cliente/consulta.html", q=q, mensajes=sp.mensajes(cid), categorias=sp.CATEGORIAS, estados=sp.ESTADOS, equipo=True,
                           sondeo=url_for("equipo.soporte_novedades", cid=cid))


@bp.get("/soporte/<int:cid>/novedades.json")
@seguridad.requiere("soporte.atender")
def soporte_novedades(cid):
    from . import soporte as sp
    q = db.uno("SELECT * FROM consultas WHERE id = ?", (cid,))
    if not q:
        abort(404)
    return jsonify(sp.novedades(q, request.args.get("desde", 0, type=int), g.usuario, True))
