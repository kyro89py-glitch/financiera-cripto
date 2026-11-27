"""Notificaciones push (Web Push), implementadas sobre la norma y sin servicios intermedios propios.

- El contenido se cifra de punta a punta para cada dispositivo (RFC 8291, «aes128gcm»): el servicio push del navegador
  (Google, Mozilla, Apple, Microsoft) solo transporta bytes que no puede leer.
- Cada envío se firma con las claves VAPID de la plataforma (RFC 8292). Si no se configuran, se generan una vez y la
  privada se guarda cifrada en la base.
- Solo se aceptan suscripciones de servicios push conocidos: el servidor nunca envía datos a una dirección arbitraria.
- Los avisos se encolan y los despacha el servicio de precios en vivo (o `flask enviar-push`); la página nunca espera."""
import base64
import hashlib
import hmac
import json
import os
import struct
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

import click
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from flask import current_app
from flask.cli import with_appcontext

from . import db
from .tiempo import ahora

HOSTS = ("fcm.googleapis.com", "android.googleapis.com", "updates.push.services.mozilla.com", "push.services.mozilla.com",
         "web.push.apple.com", "api.push.apple.com", "notify.windows.com", "wns2-par02p.notify.windows.com")
MAX_POR_USUARIO = 10
MAX_FALLOS = 5


class ErrorPush(Exception):
    pass


def b64u(datos):
    return base64.urlsafe_b64encode(datos).rstrip(b"=").decode()


def de_b64u(texto):
    texto = (texto or "").strip()
    return base64.urlsafe_b64decode(texto + "=" * (-len(texto) % 4))


# ---------- claves VAPID ----------
def _clave_privada():
    from . import cifrado
    pem = current_app.config.get("VAPID_PRIVADA") or ""
    if not pem:
        f = db.uno("SELECT valor FROM ajustes WHERE clave = 'push.vapid'")
        if f:
            pem = cifrado.descifrar_texto(f["valor"])
        else:
            nueva = ec.generate_private_key(ec.SECP256R1())
            pem = nueva.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
            db.ejecutar("INSERT OR IGNORE INTO ajustes (clave, valor, ts) VALUES ('push.vapid', ?, ?)", (cifrado.cifrar_texto(pem), ahora()))
            pem = cifrado.descifrar_texto(db.uno("SELECT valor FROM ajustes WHERE clave = 'push.vapid'")["valor"])
    return serialization.load_pem_private_key(pem.encode(), password=None)


def _publica_bytes(clave):
    return clave.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def clave_publica():
    """La clave que el navegador necesita para suscribirse (applicationServerKey)."""
    return b64u(_publica_bytes(_clave_privada()))


def _vapid(endpoint, clave):
    import jwt
    u = urlparse(endpoint)
    contacto = current_app.config.get("VAPID_CONTACTO") or ("mailto:" + (current_app.config.get("SOPORTE_EMAIL") or "soporte@localhost"))
    token = jwt.encode({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": contacto}, clave, algorithm="ES256")
    return f"vapid t={token}, k={b64u(_publica_bytes(clave))}"


# ---------- cifrado RFC 8291 ----------
def _hkdf(salt, ikm, info, largo):
    prk = hmac.new(salt, ikm, hashlib.sha256).digest()
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:largo]


def cifrar(datos, p256dh, auth, sal=None, efimera=None):
    """Cuerpo «aes128gcm» para un dispositivo: encabezado (sal, tamaño de registro, clave efímera) + texto cifrado."""
    ua = de_b64u(p256dh)
    secreto = de_b64u(auth)
    if len(ua) != 65 or ua[0] != 4 or len(secreto) != 16:
        raise ErrorPush("Las claves de la suscripción no son válidas.")
    efimera = efimera or ec.generate_private_key(ec.SECP256R1())
    as_pub = _publica_bytes(efimera)
    compartido = efimera.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua))
    ikm = _hkdf(secreto, compartido, b"WebPush: info\x00" + ua + as_pub, 32)
    sal = sal or os.urandom(16)
    cek = _hkdf(sal, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(sal, ikm, b"Content-Encoding: nonce\x00", 12)
    cifrado = AESGCM(cek).encrypt(nonce, datos + b"\x02", None)
    return sal + struct.pack("!IB", 4096, len(as_pub)) + as_pub + cifrado


# ---------- suscripciones ----------
def host_permitido(endpoint):
    u = urlparse(endpoint or "")
    extra = tuple(h.strip() for h in (current_app.config.get("PUSH_HOSTS_EXTRA") or "").split(",") if h.strip())
    h = (u.hostname or "").lower()
    return u.scheme == "https" and not u.username and not u.password and any(h == x or h.endswith("." + x) for x in HOSTS + extra)


def suscribir(usuario, datos, dispositivo=""):
    if not isinstance(datos, dict):
        raise ErrorPush("Datos inválidos.")
    endpoint = str(datos.get("endpoint") or "")[:600]
    claves = datos.get("keys") or {}
    if not host_permitido(endpoint):
        raise ErrorPush("Ese servicio de notificaciones no está admitido.")
    p256dh, auth = str(claves.get("p256dh") or ""), str(claves.get("auth") or "")
    try:
        if len(de_b64u(p256dh)) != 65 or len(de_b64u(auth)) != 16:
            raise ValueError
    except ValueError:
        raise ErrorPush("Las claves de la suscripción no son válidas.") from None
    if db.uno("SELECT COUNT(*) AS n FROM push_suscripciones WHERE usuario_id = ? AND endpoint != ?", (usuario["id"], endpoint))["n"] >= MAX_POR_USUARIO:
        raise ErrorPush(f"Ya tienes {MAX_POR_USUARIO} dispositivos con notificaciones. Quita alguno para agregar este.")
    db.ejecutar("INSERT INTO push_suscripciones (usuario_id, endpoint, p256dh, auth, dispositivo, creada) VALUES (?, ?, ?, ?, ?, ?)"
                " ON CONFLICT (endpoint) DO UPDATE SET usuario_id = excluded.usuario_id, p256dh = excluded.p256dh, auth = excluded.auth,"
                " dispositivo = excluded.dispositivo, fallos = 0",
                (usuario["id"], endpoint, p256dh, auth, (dispositivo or "")[:80], ahora()))
    return db.uno("SELECT id FROM push_suscripciones WHERE endpoint = ?", (endpoint,))["id"]


def quitar(usuario_id, sid=None, endpoint=None):
    if sid:
        return db.ejecutar("DELETE FROM push_suscripciones WHERE id = ? AND usuario_id = ?", (sid, usuario_id)).rowcount
    return db.ejecutar("DELETE FROM push_suscripciones WHERE endpoint = ? AND usuario_id = ?", (endpoint, usuario_id)).rowcount


def de_usuario(usuario_id):
    return db.todos("SELECT * FROM push_suscripciones WHERE usuario_id = ? ORDER BY id", (usuario_id,))


def encolar(usuario_id, texto, enlace=None, categoria=None, ts=None):
    subs = db.todos("SELECT id FROM push_suscripciones WHERE usuario_id = ?", (usuario_id,))
    if not subs:
        return 0
    cuerpo = json.dumps({"t": current_app.config.get("NOMBRE", "Financiera"), "b": texto[:240],
                         "u": enlace if (enlace or "").startswith("/") and not (enlace or "").startswith("//") else "/cuenta/avisos",
                         "tag": categoria or "general"}, ensure_ascii=False)
    for s in subs:
        db.ejecutar("INSERT INTO push_cola (suscripcion_id, cuerpo, creado) VALUES (?, ?, ?)", (s["id"], cuerpo, ts or ahora()))
    return len(subs)


# ---------- envío ----------
def _post(endpoint, cuerpo, cabeceras, espera=10):
    req = urllib.request.Request(endpoint, data=cuerpo, method="POST", headers=cabeceras)
    try:
        with urllib.request.urlopen(req, timeout=espera) as r:  # noqa: S310  host validado al suscribir
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def enviar_a(sus, cuerpo_json, clave=None, urgencia="normal"):
    """Envía un aviso a un dispositivo. Devuelve el código HTTP del servicio push."""
    if not host_permitido(sus["endpoint"]):
        return 0
    clave = clave or _clave_privada()
    cuerpo = cifrar(cuerpo_json.encode() if isinstance(cuerpo_json, str) else cuerpo_json, sus["p256dh"], sus["auth"])
    estado = _post(sus["endpoint"], cuerpo, {"TTL": "86400", "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
                                             "Urgency": urgencia, "Authorization": _vapid(sus["endpoint"], clave)})
    if estado in (200, 201, 202):
        db.ejecutar("UPDATE push_suscripciones SET ultima_ok = ?, fallos = 0 WHERE id = ?", (ahora(), sus["id"]))
    elif estado in (404, 410):  # el navegador dio de baja la suscripción
        db.ejecutar("DELETE FROM push_suscripciones WHERE id = ?", (sus["id"],))
    else:
        db.ejecutar("UPDATE push_suscripciones SET fallos = fallos + 1 WHERE id = ?", (sus["id"],))
        db.ejecutar("DELETE FROM push_suscripciones WHERE id = ? AND fallos >= ?", (sus["id"], MAX_FALLOS))
    return estado


def despachar(limite=100):
    """Envía lo encolado. Devuelve (enviados, fallidos)."""
    filas = db.todos("SELECT c.id AS cid, c.cuerpo, c.intentos, s.* FROM push_cola c JOIN push_suscripciones s ON s.id = c.suscripcion_id"
                     " WHERE c.enviado IS NULL AND c.intentos < 3 ORDER BY c.id LIMIT ?", (limite,))
    if not filas:
        return 0, 0
    clave, ok, mal = _clave_privada(), 0, 0
    for f in filas:
        try:
            estado = enviar_a(f, f["cuerpo"], clave, "high" if '"tag": "seguridad"' in f["cuerpo"] else "normal")
        except (OSError, ErrorPush) as e:
            estado, err = 0, type(e).__name__
        else:
            err = None if estado in (200, 201, 202) else f"HTTP {estado}"
        if err is None:
            db.ejecutar("UPDATE push_cola SET enviado = ?, intentos = intentos + 1 WHERE id = ?", (ahora(), f["cid"]))
            ok += 1
        else:
            db.ejecutar("UPDATE push_cola SET intentos = intentos + 1, error = ? WHERE id = ?", (err, f["cid"]))
            mal += 1
    db.ejecutar("DELETE FROM push_cola WHERE enviado IS NOT NULL AND enviado < ?", (ahora()[:10],))
    return ok, mal


@click.command("enviar-push")
@with_appcontext
def cmd_enviar():
    """Envía las notificaciones push pendientes (el servicio de precios en vivo ya lo hace en cada vuelta)."""
    ok, mal = despachar(500)
    click.echo(f"{ok} enviadas, {mal} con error.")
