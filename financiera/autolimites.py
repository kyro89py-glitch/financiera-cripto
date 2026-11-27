"""Límites personales: topes diarios que el propio cliente se pone para compras, envíos y retiros, por debajo de los de la
plataforma. Poner o bajar un límite rige en el acto; subirlo o quitarlo rige recién 24 horas después y se avisa, para
proteger ante un impulso o ante alguien que haya tomado la sesión."""
from datetime import timedelta

from . import auditoria, db, notificaciones
from .dinero import fmt_usd
from .tiempo import ahora, ahora_dt, iso

CLAVES = {
    "compras_dia": ("Compras por día", "Total de compras de criptomonedas en el día, incluidas las órdenes programadas que se ejecuten."),
    "envios_dia": ("Envíos por día", "Total que envías a otros clientes en el día."),
    "retiros_dia": ("Retiros por día", "Total de retiros que pides en el día."),
}
ESPERA_HORAS = 24
MAXIMO_USD = 10_000_000


class ErrorAutolimite(Exception):
    pass


def _hoy():
    from .formato import zona
    return iso(ahora_dt().astimezone(zona()).replace(hour=0, minute=0, second=0, microsecond=0))


def _vigente(f, ts=None):
    """Tope en centavos que rige ahora para una fila (None = sin límite), aplicando un cambio pendiente ya cumplido."""
    if not f:
        return None
    if f["aplica"] and f["aplica"] <= (ts or ahora()):
        return None if f["quitar"] else f["nuevo_cent"]
    return f["valor_cent"]


def _consolidar(cliente_id):
    ts = ahora()
    for f in db.todos("SELECT * FROM autolimites WHERE cliente_id = ? AND aplica IS NOT NULL AND aplica <= ?", (cliente_id, ts)):
        db.ejecutar("UPDATE autolimites SET valor_cent = ?, nuevo_cent = NULL, quitar = 0, aplica = NULL, actualizado = ?"
                    " WHERE cliente_id = ? AND clave = ? AND aplica = ?", (_vigente(f, ts), ts, cliente_id, f["clave"], f["aplica"]))


def usado_hoy(cliente_id, clave):
    """Lo usado desde la medianoche de Paraguay, en centavos."""
    hoy = _hoy()
    if clave == "envios_dia":
        from .transferencias import enviado_hoy
        return enviado_hoy(cliente_id)
    tipo = "compra" if clave == "compras_dia" else "retiro"
    return db.uno("SELECT COALESCE(SUM(monto_cent), 0) AS s FROM operaciones WHERE cliente_id = ? AND tipo = ?"
                  " AND estado NOT IN ('rechazada', 'cancelada') AND creado >= ?", (cliente_id, tipo, hoy))["s"]


def leer(cliente_id):
    _consolidar(cliente_id)
    filas = {f["clave"]: f for f in db.todos("SELECT * FROM autolimites WHERE cliente_id = ?", (cliente_id,))}
    out = {}
    for k, (titulo, texto) in CLAVES.items():
        f = filas.get(k)
        pendiente = bool(f and f["aplica"])
        out[k] = {"clave": k, "titulo": titulo, "texto": texto, "valor": f["valor_cent"] if f else None, "pendiente": pendiente,
                  "nuevo": f["nuevo_cent"] if pendiente else None, "quitar": bool(pendiente and f["quitar"]),
                  "aplica": f["aplica"] if pendiente else None, "usado": usado_hoy(cliente_id, k)}
        out[k]["objetivo"] = (None if out[k]["quitar"] else out[k]["nuevo"]) if pendiente else out[k]["valor"]
    return out


def exigir(cliente_id, clave, monto_cent):
    """Solo lectura (se llama dentro de transacciones). Lanza ErrorAutolimite si el monto supera el tope personal del día."""
    tope = _vigente(db.uno("SELECT * FROM autolimites WHERE cliente_id = ? AND clave = ?", (cliente_id, clave)))
    if tope is None:
        return
    usado = usado_hoy(cliente_id, clave)
    if usado + monto_cent > tope:
        raise ErrorAutolimite(f"Superas tu límite personal de {CLAVES[clave][0].lower()} ({fmt_usd(tope, 0)}). Hoy te quedan "
                              f"{fmt_usd(max(0, tope - usado))}. Puedes cambiarlo en Perfil › Límites personales; si lo subes, "
                              f"rige en {ESPERA_HORAS} horas.")


def fijar(cliente, usuario, clave, dolares):
    """dolares: entero o None (sin límite). Devuelve 'aplicado', 'pendiente', 'cancelado' o None si no cambió nada."""
    if clave not in CLAVES:
        raise ErrorAutolimite("Límite desconocido.")
    if dolares is not None and not 1 <= dolares <= MAXIMO_USD:
        raise ErrorAutolimite(f"{CLAVES[clave][0]}: escribe un monto entre US$ 1 y US$ {MAXIMO_USD:,}, o déjalo vacío para no tener "
                              "límite propio.".replace(",", "."))
    _consolidar(cliente["id"])
    f = db.uno("SELECT * FROM autolimites WHERE cliente_id = ? AND clave = ?", (cliente["id"], clave))
    actual = f["valor_cent"] if f else None
    nuevo = None if dolares is None else int(dolares) * 100
    ts = ahora()
    titulo = CLAVES[clave][0].lower()
    txt = lambda v: "sin límite" if v is None else fmt_usd(v, 0)  # noqa: E731

    def guardar(valor, nuevo_cent, quitar, aplica):
        db.ejecutar("INSERT INTO autolimites (cliente_id, clave, valor_cent, nuevo_cent, quitar, aplica, actualizado) VALUES (?, ?, ?, ?, ?, ?, ?)"
                    " ON CONFLICT (cliente_id, clave) DO UPDATE SET valor_cent = excluded.valor_cent, nuevo_cent = excluded.nuevo_cent,"
                    " quitar = excluded.quitar, aplica = excluded.aplica, actualizado = excluded.actualizado",
                    (cliente["id"], clave, valor, nuevo_cent, quitar, aplica, ts))

    if nuevo == actual:
        if not (f and f["aplica"]):
            return None
        guardar(actual, None, 0, None)
        resultado, texto = "cancelado", f"Canceló el cambio pendiente de su límite de {titulo}: sigue en {txt(actual)}."
    elif nuevo is not None and (actual is None or nuevo < actual):
        guardar(nuevo, None, 0, None)
        resultado, texto = "aplicado", f"Puso su límite personal de {titulo} en {txt(nuevo)} (antes {txt(actual)}). Rige desde ahora."
    else:
        aplica = iso(ahora_dt() + timedelta(hours=ESPERA_HORAS))
        guardar(actual, nuevo, 1 if nuevo is None else 0, aplica)
        resultado, texto = "pendiente", (f"Pidió cambiar su límite personal de {titulo} de {txt(actual)} a {txt(nuevo)}. "
                                         f"Rige en {ESPERA_HORAS} horas.")
    auditoria.registrar("autolimite.cambiado", f"cliente:{cliente['id']}", {"texto": texto, "clave": clave}, usuario=usuario, ts=ts)
    aviso = {"aplicado": f"Tu límite de {titulo} quedó en {txt(nuevo)}.",
             "pendiente": f"Pediste subir o quitar tu límite de {titulo}: el cambio rige en {ESPERA_HORAS} horas. Si no fuiste tú, "
                          "cancélalo desde tu perfil y cambia tu contraseña.",
             "cancelado": f"Cancelaste el cambio de tu límite de {titulo}."}[resultado]
    notificaciones.notificar(usuario["id"], aviso, "/cliente/perfil#limites-personales", ts=ts, categoria="seguridad")
    return resultado
