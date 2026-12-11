"""Cuentas de retiro: cuentas bancarias y billeteras USDT a nombre del cliente, a las que pide que le paguemos.

- Solo cuentas del propio titular (mismo número de documento): pagar a terceros abre la puerta al fraude y al lavado.
- Los números se guardan cifrados y se muestran enmascarados; el equipo ve el número completo solo al pagar y queda registrado.
- Una cuenta nueva recién sirve para retirar después de una espera (24 horas por defecto) y se avisa como aviso de seguridad,
  por si quien la agregó no fue el titular. Borrar una cuenta rige en el acto."""
import hashlib
import re
from datetime import timedelta

from flask import current_app

from . import auditoria, cifrado, db, notificaciones
from .tiempo import ahora, ahora_dt, iso

TIPOS = {"banco": "Cuenta bancaria", "usdt": "Billetera USDT"}
REDES = {"TRON": "TRON (TRC-20)", "ETH": "Ethereum (ERC-20)", "BSC": "BNB Smart Chain (BEP-20)"}
MONEDAS = {"USD": "Dólares", "PYG": "Guaraníes"}
MAX_CUENTAS = 5
_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


class ErrorCuenta(Exception):
    pass


def espera_horas():
    return int(current_app.config.get("CUENTA_RETIRO_ESPERA_HORAS", 24))


def redes_habilitadas():
    """Redes en las que la casa paga USDT (configuración RETIRO_USDT_REDES). Vacío: no se ofrecen billeteras."""
    pedidas = [r.strip().upper() for r in (current_app.config.get("RETIRO_USDT_REDES") or "").split(",") if r.strip()]
    return {k: REDES[k] for k in pedidas if k in REDES}


def bancos():
    return [b.strip() for b in (current_app.config.get("BANCOS") or "").split(",") if b.strip()]


def _digitos(texto):
    return re.sub(r"\D", "", texto or "")


def _tron_valida(direccion):
    """Dirección TRON en base58 con verificación: 25 bytes, prefijo 0x41 y suma de control doble SHA-256."""
    if not re.fullmatch(r"T[1-9A-HJ-NP-Za-km-z]{33}", direccion):
        return False
    n = 0
    for ch in direccion:
        n = n * 58 + _B58.index(ch)
    crudo = n.to_bytes(25, "big")
    cuerpo, suma = crudo[:21], crudo[21:]
    return cuerpo[0] == 0x41 and hashlib.sha256(hashlib.sha256(cuerpo).digest()).digest()[:4] == suma


def _evm_valida(direccion):
    """Formato 0x + 40 hexadecimales. La suma de control EIP-55 (mayúsculas mezcladas) necesita Keccak, que no está
    disponible: se acepta todo en minúsculas o todo en mayúsculas, y en mezcla se pide escribirla en minúsculas."""
    if not re.fullmatch(r"0x[0-9a-fA-F]{40}", direccion):
        return False
    cuerpo = direccion[2:]
    return cuerpo == cuerpo.lower() or cuerpo == cuerpo.upper()


def _huella(tipo, entidad, numero):
    clave = current_app.config["SECRET_KEY"]
    return hashlib.sha256(f"{clave}|cuenta|{tipo}|{entidad.lower()}|{numero.lower()}".encode()).hexdigest()


def _fila(f):
    d = dict(f)
    d["tipo_txt"] = TIPOS[f["tipo"]]
    d["mascara"] = ("•••• " if f["tipo"] == "banco" else "…") + f["final"]
    d["habilitada"] = f["habilitada_desde"] <= ahora()
    return d


def lista(cliente_id):
    return [_fila(f) for f in db.todos("SELECT * FROM cuentas_retiro WHERE cliente_id = ? AND borrada IS NULL ORDER BY creada", (cliente_id,))]


def obtener(cliente_id, cuenta_id):
    f = db.uno("SELECT * FROM cuentas_retiro WHERE id = ? AND cliente_id = ?", (cuenta_id, cliente_id))
    return _fila(f) if f else None


def agregar(cliente, usuario, datos, ts=None):
    """datos: tipo, alias, y para banco: entidad, moneda, numero, titular_doc; para usdt: red, direccion."""
    tipo = datos.get("tipo")
    if tipo not in TIPOS:
        raise ErrorCuenta("Elige si es una cuenta bancaria o una billetera.")
    if db.uno("SELECT COUNT(*) AS n FROM cuentas_retiro WHERE cliente_id = ? AND borrada IS NULL", (cliente["id"],))["n"] >= MAX_CUENTAS:
        raise ErrorCuenta(f"Puedes registrar hasta {MAX_CUENTAS} cuentas. Borra alguna que ya no uses.")
    alias = " ".join((datos.get("alias") or "").split())[:40]
    if tipo == "banco":
        entidad = " ".join((datos.get("entidad") or "").split())
        if not 2 <= len(entidad) <= 60:
            raise ErrorCuenta("Escribe el nombre del banco.")
        if bancos() and entidad not in bancos():
            raise ErrorCuenta("Elige el banco de la lista.")
        moneda = datos.get("moneda")
        if moneda not in MONEDAS:
            raise ErrorCuenta("Elige si la cuenta es en dólares o en guaraníes.")
        numero = _digitos(datos.get("numero"))
        if not 5 <= len(numero) <= 20:
            raise ErrorCuenta("El número de cuenta tiene que tener entre 5 y 20 dígitos.")
        doc = _digitos(datos.get("titular_doc"))
        if not doc or doc != _digitos(cliente["documento"]):
            raise ErrorCuenta("Solo puedes retirar a cuentas a tu nombre: el documento del titular tiene que ser el tuyo.")
        titular, final = cliente["nombre"], numero[-4:]
    else:
        red = datos.get("red")
        if red not in redes_habilitadas():
            raise ErrorCuenta("Elige una red en la que pagamos USDT.")
        numero = (datos.get("direccion") or "").strip()
        if not (_tron_valida(numero) if red == "TRON" else _evm_valida(numero)):
            raise ErrorCuenta("La dirección no es válida para esa red. Cópiala de tu billetera, sin espacios."
                              + (" Si tiene mayúsculas y minúsculas mezcladas, escríbela toda en minúsculas." if red != "TRON" else ""))
        if not datos.get("propia"):
            raise ErrorCuenta("Confirma que la billetera es tuya: no pagamos a billeteras de terceros.")
        entidad, moneda, titular, final = REDES[red], None, cliente["nombre"], numero[-6:]
    huella = _huella(tipo, entidad, numero)
    if db.uno("SELECT 1 FROM cuentas_retiro WHERE cliente_id = ? AND huella = ? AND borrada IS NULL", (cliente["id"], huella)):
        raise ErrorCuenta("Esa cuenta ya está registrada.")
    ts = ts or ahora()
    from .tiempo import leer
    desde = iso(leer(ts) + timedelta(hours=espera_horas()))
    alias = alias or (f"{entidad} {MONEDAS.get(moneda, '')}".strip() if tipo == "banco" else "Mi billetera")
    cid = db.ejecutar("INSERT INTO cuentas_retiro (cliente_id, tipo, alias, entidad, moneda, numero, final, huella, titular, creada,"
                      " habilitada_desde, creada_por) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      (cliente["id"], tipo, alias, entidad, moneda, cifrado.cifrar_texto(numero), final, huella, titular, ts, desde,
                       usuario["id"] if usuario else None)).lastrowid
    texto = f"Registró la {TIPOS[tipo].lower()} «{alias}» ({entidad}, terminada en {final}); se puede usar desde {desde}."
    auditoria.registrar("cuenta_retiro.agregada", f"cliente:{cliente['id']}", {"texto": texto, "cuenta": cid}, usuario=usuario, ts=ts)
    if usuario:
        notificaciones.notificar(usuario["id"], f"Agregaste «{alias}» ({entidad}, terminada en {final}) como cuenta de retiro. Podrás "
                                 f"retirar a ella en {espera_horas()} horas. Si no fuiste tú, bórrala y cambia tu contraseña.",
                                 "/cliente/cuentas-retiro", ts=ts, categoria="seguridad")
    return cid


def borrar(cliente, usuario, cuenta_id):
    f = obtener(cliente["id"], cuenta_id)
    if not f or f["borrada"]:
        raise ErrorCuenta("No existe esa cuenta.")
    if db.uno("SELECT 1 FROM operaciones WHERE cuenta_retiro_id = ? AND estado IN ('pendiente', 'primera_firma', 'ejecutando')", (cuenta_id,)):
        raise ErrorCuenta("Hay un retiro en curso a esa cuenta. Cancélalo o espera a que termine antes de borrarla.")
    ts = ahora()
    db.ejecutar("UPDATE cuentas_retiro SET borrada = ? WHERE id = ?", (ts, cuenta_id))
    auditoria.registrar("cuenta_retiro.borrada", f"cliente:{cliente['id']}",
                        {"texto": f"Borró la cuenta de retiro «{f['alias']}» ({f['entidad']}, terminada en {f['final']}).", "cuenta": cuenta_id},
                        usuario=usuario, ts=ts)
    notificaciones.notificar(usuario["id"], f"Borraste la cuenta de retiro «{f['alias']}».", "/cliente/cuentas-retiro", ts=ts,
                             categoria="seguridad")


def para_retiro(cliente_id, cuenta_id, metodo, en_guaranies):
    """Valida la cuenta elegida para un retiro (solo lectura: se llama dentro de la transacción)."""
    f = db.uno("SELECT * FROM cuentas_retiro WHERE id = ? AND cliente_id = ? AND borrada IS NULL", (cuenta_id, cliente_id)) if cuenta_id else None
    if not f:
        raise ErrorCuenta("Elige la cuenta a la que te pagamos. Si no tienes ninguna, agrégala en «Cuentas de retiro».")
    if (metodo == "transferencia") != (f["tipo"] == "banco"):
        raise ErrorCuenta("Esa cuenta no sirve para el método elegido.")
    if f["habilitada_desde"] > ahora():
        raise ErrorCuenta(f"La cuenta «{f['alias']}» es nueva: se puede usar para retirar desde {f['habilitada_desde'][:16].replace('T', ' ')} (UTC).")
    if f["tipo"] == "banco" and (f["moneda"] == "PYG") != bool(en_guaranies):
        raise ErrorCuenta(f"La cuenta «{f['alias']}» es en {MONEDAS[f['moneda']].lower()}: elige cobrar en esa moneda o usa otra cuenta.")
    return f


def numero_completo(cuenta_id, usuario, opid=None):
    """Para pagar: descifra el número y lo deja registrado en la bitácora."""
    f = db.uno("SELECT * FROM cuentas_retiro WHERE id = ?", (cuenta_id,))
    if not f:
        return None
    auditoria.registrar("cuenta_retiro.consultada", f"cliente:{f['cliente_id']}",
                        {"texto": f"Vio el número completo de la cuenta «{f['alias']}» (terminada en {f['final']})"
                                  + (f" para pagar el retiro #{opid}." if opid else "."), "cuenta": cuenta_id}, usuario=usuario)
    return cifrado.descifrar_texto(f["numero"])
