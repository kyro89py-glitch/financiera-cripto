"""Passkeys (WebAuthn nivel 2): ingreso sin contraseña con la huella, el rostro o el PIN del dispositivo.

La verificación se hace entera en el servidor, sin bibliotecas externas: se decodifica CBOR, se valida el desafío, el
origen, el identificador del sitio (rpId), la presencia y verificación de la persona (UP y UV), y la firma con la clave
pública guardada al registrar (ES256, RS256 o Ed25519). Un contador que retrocede indica una posible copia de la passkey
y se rechaza. Como exige verificación de la persona en el dispositivo, cuenta como un segundo factor resistente al phishing."""
import base64
import hashlib
import json
import os
import struct
import time
from urllib.parse import urlparse

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa
from flask import current_app, request, session

from . import auditoria, db, notificaciones
from .tiempo import ahora

VIGENCIA_DESAFIO = 300
MAX_POR_USUARIO = 10
ALGS = {-7: "ES256", -257: "RS256", -8: "EdDSA"}


class ErrorPasskey(Exception):
    pass


def b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def de_b64u(t):
    t = str(t or "")
    try:
        return base64.urlsafe_b64decode(t + "=" * (-len(t) % 4))
    except (ValueError, TypeError):
        raise ErrorPasskey("Datos de la passkey mal formados.") from None


# ---------- CBOR (RFC 8949), solo lo que usa WebAuthn ----------
def cbor(datos, pos=0):
    """Decodifica un elemento CBOR desde `pos`. Devuelve (valor, nueva posición)."""
    if pos >= len(datos):
        raise ErrorPasskey("CBOR incompleto.")
    ini = datos[pos]
    mayor, info = ini >> 5, ini & 0x1F
    pos += 1
    if info < 24:
        valor = info
    elif info in (24, 25, 26, 27):
        n = 1 << (info - 24)
        if pos + n > len(datos):
            raise ErrorPasskey("CBOR incompleto.")
        valor = int.from_bytes(datos[pos:pos + n], "big")
        pos += n
    else:
        raise ErrorPasskey("CBOR con longitud indefinida no admitida.")
    if mayor == 0:
        return valor, pos
    if mayor == 1:
        return -1 - valor, pos
    if mayor in (2, 3):
        if pos + valor > len(datos):
            raise ErrorPasskey("CBOR incompleto.")
        b = datos[pos:pos + valor]
        return (bytes(b) if mayor == 2 else b.decode("utf-8")), pos + valor
    if mayor == 4:
        if valor > 1000:
            raise ErrorPasskey("CBOR demasiado grande.")
        lista = []
        for _ in range(valor):
            x, pos = cbor(datos, pos)
            lista.append(x)
        return lista, pos
    if mayor == 5:
        if valor > 1000:
            raise ErrorPasskey("CBOR demasiado grande.")
        mapa = {}
        for _ in range(valor):
            k, pos = cbor(datos, pos)
            v, pos = cbor(datos, pos)
            mapa[k] = v
        return mapa, pos
    if mayor == 7:
        return {20: False, 21: True, 22: None}.get(valor), pos
    raise ErrorPasskey("Tipo CBOR no admitido.")


# ---------- sitio y origen ----------
def rp_id():
    if current_app.config.get("WEBAUTHN_RP_ID"):
        return current_app.config["WEBAUTHN_RP_ID"]
    base = current_app.config.get("URL_PUBLICA") or request.host_url
    return urlparse(base).hostname


def origen():
    u = urlparse(current_app.config.get("URL_PUBLICA") or request.host_url)
    return f"{u.scheme}://{u.netloc}"


def _desafio(tipo, uid=None):
    d = os.urandom(32)
    session["wa"] = {"d": b64u(d), "t": time.time(), "tipo": tipo, "uid": uid}
    return b64u(d)


def _tomar_desafio(tipo):
    wa = session.pop("wa", None)
    if not wa or wa.get("tipo") != tipo or time.time() - wa.get("t", 0) > VIGENCIA_DESAFIO:
        raise ErrorPasskey("La solicitud venció. Vuelve a intentarlo.")
    return wa


def _cliente(datos_json, tipo, desafio):
    try:
        c = json.loads(datos_json)
    except (ValueError, UnicodeDecodeError):
        raise ErrorPasskey("Respuesta del dispositivo mal formada.") from None
    if c.get("type") != tipo:
        raise ErrorPasskey("Tipo de operación inesperado.")
    if c.get("challenge") != desafio:
        raise ErrorPasskey("El desafío no coincide.")
    if c.get("origin") != origen():
        raise ErrorPasskey("La passkey se usó desde otro sitio.")
    if c.get("crossOrigin"):
        raise ErrorPasskey("No se admiten passkeys desde marcos de otros sitios.")


def _datos_autenticador(ad, con_credencial):
    if len(ad) < 37:
        raise ErrorPasskey("Datos del autenticador incompletos.")
    if ad[:32] != hashlib.sha256(rp_id().encode()).digest():
        raise ErrorPasskey("La passkey no es de este sitio.")
    flags, contador = ad[32], struct.unpack("!I", ad[33:37])[0]
    if not flags & 0x01:
        raise ErrorPasskey("Falta la confirmación de presencia en el dispositivo.")
    if not flags & 0x04:
        raise ErrorPasskey("El dispositivo no verificó a la persona (huella, rostro o PIN).")
    out = {"contador": contador, "flags": flags}
    if con_credencial:
        if not flags & 0x40 or len(ad) < 55:
            raise ErrorPasskey("Falta la credencial en el registro.")
        largo = struct.unpack("!H", ad[53:55])[0]
        out["cred_id"] = ad[55:55 + largo]
        out["cose"], _ = cbor(ad, 55 + largo)
    return out


def _clave_de_cose(cose):
    if not isinstance(cose, dict):
        raise ErrorPasskey("Clave pública inválida.")
    kty, alg = cose.get(1), cose.get(3)
    if kty == 2 and alg == -7 and cose.get(-1) == 1:
        x, y = cose.get(-2), cose.get(-3)
        if not (isinstance(x, bytes) and isinstance(y, bytes) and len(x) == len(y) == 32):
            raise ErrorPasskey("Clave pública inválida.")
        clave = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b"\x04" + x + y)
    elif kty == 3 and alg == -257:
        n, e = int.from_bytes(cose.get(-1) or b"", "big"), int.from_bytes(cose.get(-2) or b"", "big")
        if n.bit_length() < 2048:
            raise ErrorPasskey("Clave RSA demasiado corta.")
        clave = rsa.RSAPublicNumbers(e, n).public_key()
    elif kty == 1 and alg == -8 and cose.get(-1) == 6:
        clave = ed25519.Ed25519PublicKey.from_public_bytes(cose.get(-2) or b"")
    else:
        raise ErrorPasskey("Tipo de passkey no admitido.")
    pem = clave.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    return pem, alg


def _verificar_firma(pem, alg, firma, mensaje):
    clave = serialization.load_pem_public_key(pem.encode())
    try:
        if alg == -7:
            clave.verify(firma, mensaje, ec.ECDSA(hashes.SHA256()))
        elif alg == -257:
            clave.verify(firma, mensaje, padding.PKCS1v15(), hashes.SHA256())
        elif alg == -8:
            clave.verify(firma, mensaje)
        else:
            raise ErrorPasskey("Algoritmo no admitido.")
    except InvalidSignature:
        raise ErrorPasskey("La firma de la passkey no es válida.") from None


def _identificador(usuario):
    """Identificador opaco de la persona para el autenticador: no revela el id interno ni el correo."""
    return hashlib.sha256(f"{current_app.config['SECRET_KEY']}|wa|{usuario['id']}".encode()).digest()[:16]


# ---------- registro ----------
def opciones_registro(usuario):
    existentes = db.todos("SELECT credencial_id FROM passkeys WHERE usuario_id = ?", (usuario["id"],))
    if len(existentes) >= MAX_POR_USUARIO:
        raise ErrorPasskey(f"Ya tienes {MAX_POR_USUARIO} passkeys. Borra alguna para agregar otra.")
    return {"challenge": _desafio("registro", usuario["id"]),
            "rp": {"id": rp_id(), "name": current_app.config.get("NOMBRE", "Financiera")},
            "user": {"id": b64u(_identificador(usuario)), "name": usuario["email"], "displayName": usuario["nombre"]},
            "pubKeyCredParams": [{"type": "public-key", "alg": a} for a in (-7, -8, -257)],
            "authenticatorSelection": {"residentKey": "required", "requireResidentKey": True, "userVerification": "required"},
            "excludeCredentials": [{"type": "public-key", "id": e["credencial_id"]} for e in existentes],
            "attestation": "none", "timeout": 120000}


def registrar(usuario, datos, nombre=""):
    wa = _tomar_desafio("registro")
    if wa.get("uid") != usuario["id"]:
        raise ErrorPasskey("La solicitud no corresponde a tu sesión.")
    if not isinstance(datos, dict) or not isinstance(datos.get("response"), dict):
        raise ErrorPasskey("Respuesta del dispositivo mal formada.")
    r = datos["response"]
    cliente = de_b64u(r.get("clientDataJSON"))
    _cliente(cliente, "webauthn.create", wa["d"])
    att, _ = cbor(de_b64u(r.get("attestationObject")))
    if not isinstance(att, dict) or not isinstance(att.get("authData"), bytes):
        raise ErrorPasskey("Respuesta del dispositivo mal formada.")
    ad = _datos_autenticador(att["authData"], True)
    if b64u(ad["cred_id"]) != datos.get("id") or not 16 <= len(ad["cred_id"]) <= 1023:
        raise ErrorPasskey("Identificador de la passkey inválido.")
    pem, alg = _clave_de_cose(ad["cose"])
    cid = b64u(ad["cred_id"])
    if db.uno("SELECT 1 FROM passkeys WHERE credencial_id = ?", (cid,)):
        raise ErrorPasskey("Esa passkey ya está registrada.")
    nombre = " ".join((nombre or "").split())[:40] or "Passkey"
    pid = db.ejecutar("INSERT INTO passkeys (usuario_id, credencial_id, clave_publica, alg, contador, nombre, creada) VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (usuario["id"], cid, pem, alg, ad["contador"], nombre, ahora())).lastrowid
    auditoria.registrar("passkey.agregada", f"usuario:{usuario['id']}", {"texto": f"Agregó la passkey «{nombre}» ({ALGS[alg]})."}, usuario=usuario)
    notificaciones.notificar(usuario["id"], f"Agregaste la passkey «{nombre}» para ingresar. Si no fuiste tú, bórrala y cambia tu contraseña.",
                             "/cuenta/seguridad", categoria="seguridad")
    return pid


# ---------- ingreso ----------
def opciones_ingreso():
    return {"challenge": _desafio("ingreso"), "rpId": rp_id(), "userVerification": "required", "allowCredentials": [], "timeout": 120000}


def verificar_ingreso(datos):
    """Devuelve el usuario si la passkey es válida. Sube el contador y la fecha de último uso."""
    wa = _tomar_desafio("ingreso")
    if not isinstance(datos, dict) or not isinstance(datos.get("response"), dict):
        raise ErrorPasskey("Respuesta del dispositivo mal formada.")
    r = datos["response"]
    pk = db.uno("SELECT * FROM passkeys WHERE credencial_id = ?", (str(datos.get("id") or "")[:1400],))
    if not pk:
        raise ErrorPasskey("Esa passkey no está registrada en esta plataforma.")
    u = db.uno("SELECT * FROM usuarios WHERE id = ?", (pk["usuario_id"],))
    if r.get("userHandle") and de_b64u(r["userHandle"]) != _identificador(u):
        raise ErrorPasskey("La passkey no corresponde a esta cuenta.")
    cliente = de_b64u(r.get("clientDataJSON"))
    _cliente(cliente, "webauthn.get", wa["d"])
    ad_bytes = de_b64u(r.get("authenticatorData"))
    ad = _datos_autenticador(ad_bytes, False)
    _verificar_firma(pk["clave_publica"], pk["alg"], de_b64u(r.get("signature")), ad_bytes + hashlib.sha256(cliente).digest())
    if (ad["contador"] or pk["contador"]) and ad["contador"] <= pk["contador"]:
        auditoria.registrar("passkey.sospechosa", f"usuario:{u['id']}", {"texto": f"Se rechazó la passkey «{pk['nombre']}»: su contador no avanzó (posible copia)."},
                            usuario=None, actor="sistema")
        notificaciones.notificar(u["id"], f"Rechazamos un ingreso con la passkey «{pk['nombre']}» porque parece copiada. Bórrala y crea una nueva.",
                                 "/cuenta/seguridad", categoria="seguridad")
        raise ErrorPasskey("Esta passkey parece copiada y fue rechazada. Ingresa con tu contraseña.")
    db.ejecutar("UPDATE passkeys SET contador = ?, ultimo_uso = ? WHERE id = ?", (ad["contador"], ahora(), pk["id"]))
    return u, pk


def de_usuario(uid):
    return db.todos("SELECT id, nombre, alg, creada, ultimo_uso FROM passkeys WHERE usuario_id = ? ORDER BY id", (uid,))


def borrar(usuario, pid):
    pk = db.uno("SELECT * FROM passkeys WHERE id = ? AND usuario_id = ?", (pid, usuario["id"]))
    if not pk:
        raise ErrorPasskey("Esa passkey no existe.")
    db.ejecutar("DELETE FROM passkeys WHERE id = ?", (pid,))
    auditoria.registrar("passkey.borrada", f"usuario:{usuario['id']}", {"texto": f"Borró la passkey «{pk['nombre']}»."}, usuario=usuario)
    notificaciones.notificar(usuario["id"], f"Se borró la passkey «{pk['nombre']}».", "/cuenta/seguridad", categoria="seguridad")
