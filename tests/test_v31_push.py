"""v0.31 · Notificaciones push: cifrado RFC 8291 verificable, firma VAPID, suscripciones seguras y envío según preferencias."""
import base64
import hashlib
import hmac
import json
import os
import struct

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from financiera import db, notificaciones, preferencias, push

from .conftest import usuario

ENDPOINT = "https://fcm.googleapis.com/fcm/send/abc123"


class Dispositivo:
    """Un navegador de mentira: genera sus claves y sabe descifrar lo que recibe (implementación independiente de la norma)."""

    def __init__(self):
        self.priv = ec.generate_private_key(ec.SECP256R1())
        self.pub = self.priv.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        self.auth = os.urandom(16)

    def sub(self, endpoint=ENDPOINT):
        b = lambda x: base64.urlsafe_b64encode(x).rstrip(b"=").decode()  # noqa: E731
        return {"endpoint": endpoint, "keys": {"p256dh": b(self.pub), "auth": b(self.auth)}}

    def descifrar(self, cuerpo):
        sal, rs, idlen = cuerpo[:16], struct.unpack("!I", cuerpo[16:20])[0], cuerpo[20]
        as_pub, datos = cuerpo[21:21 + idlen], cuerpo[21 + idlen:]
        assert rs == 4096 and idlen == 65
        compartido = self.priv.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_pub))

        def hkdf(s, ikm, info, n):
            prk = hmac.new(s, ikm, hashlib.sha256).digest()
            return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:n]
        ikm = hkdf(self.auth, compartido, b"WebPush: info\x00" + self.pub + as_pub, 32)
        cek, nonce = hkdf(sal, ikm, b"Content-Encoding: aes128gcm\x00", 16), hkdf(sal, ikm, b"Content-Encoding: nonce\x00", 12)
        claro = AESGCM(cek).decrypt(nonce, datos, None)
        assert claro.endswith(b"\x02")
        return json.loads(claro[:-1])


@pytest.fixture
def servicio(monkeypatch):
    """Servicio push falso: guarda cada pedido y responde lo que se le indique."""
    recibidos, respuesta = [], {"estado": 201}

    def falso(endpoint, cuerpo, cabeceras, espera=10):
        recibidos.append({"endpoint": endpoint, "cuerpo": cuerpo, "cab": cabeceras})
        return respuesta["estado"]
    monkeypatch.setattr(push, "_post", falso)
    return recibidos, respuesta


def _json(n, url, datos):
    return n.c.post(url, data=json.dumps(datos), content_type="application/json", headers={"X-CSRF-Token": n.token()})


def test_suscripcion_valida_y_ssrf(nav, ctx):
    n, d = nav("laura@x.com"), Dispositivo()
    assert len(push.de_b64u(n.get("/cuenta/push/clave").get_json()["clave"])) == 65
    for malo in ("http://fcm.googleapis.com/x", "https://169.254.169.254/latest", "https://evil.example/fcm.googleapis.com",
                 "https://fcm.googleapis.com.evil.example/x", "https://user:pw@fcm.googleapis.com/x"):
        assert _json(n, "/cuenta/push/suscribir", d.sub(malo)).status_code == 400, malo
    assert _json(n, "/cuenta/push/suscribir", {"endpoint": ENDPOINT, "keys": {"p256dh": "corta", "auth": "x"}}).status_code == 400
    assert _json(n, "/cuenta/push/suscribir", d.sub()).get_json()["ok"]
    uid = usuario("laura@x.com")["id"]
    assert len(push.de_usuario(uid)) == 1
    p = preferencias.leer(uid)["push"]
    assert p["operaciones"] and p["precios"] and not p["mercado"]        # primer dispositivo: avisos importantes
    assert _json(n, "/cuenta/push/suscribir", d.sub()).get_json()["ok"]   # mismo dispositivo: no duplica
    assert len(push.de_usuario(uid)) == 1
    assert nav().c.post("/cuenta/push/suscribir", data="{}", content_type="application/json").status_code in (400, 401, 403)


def test_cifrado_y_vapid_verificables(nav, ctx, servicio):
    recibidos, _ = servicio
    n, d = nav("laura@x.com"), Dispositivo()
    _json(n, "/cuenta/push/suscribir", d.sub())
    uid = usuario("laura@x.com")["id"]
    notificaciones.notificar(uid, "Se ejecutó tu compra de BTC.", "/cliente/movimientos", categoria="operaciones")
    notificaciones.notificar(uid, "Subió ETH.", None, categoria="mercado")                   # push apagado para mercado
    assert push.despachar() == (1, 0)
    assert len(recibidos) == 1
    r = recibidos[0]
    msg = d.descifrar(r["cuerpo"])
    assert msg["b"] == "Se ejecutó tu compra de BTC." and msg["u"] == "/cliente/movimientos" and msg["tag"] == "operaciones"
    assert r["cab"]["Content-Encoding"] == "aes128gcm" and int(r["cab"]["TTL"]) > 0
    t = r["cab"]["Authorization"].split("t=")[1].split(",")[0]
    k = push.de_b64u(r["cab"]["Authorization"].split("k=")[1])
    clave = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), k)
    claims = jwt.decode(t, clave, algorithms=["ES256"], audience="https://fcm.googleapis.com")
    assert claims["sub"].startswith("mailto:") and claims["exp"] > 0
    assert b"compra" not in r["cuerpo"]                                                      # el servicio push no puede leerlo
    assert push.despachar() == (0, 0)                                                        # no se reenvía
    # seguridad se envía siempre y con urgencia alta
    notificaciones.notificar(uid, "Nuevo ingreso desde otro dispositivo.", "/cuenta/sesiones", categoria="seguridad")
    push.despachar()
    assert recibidos[-1]["cab"]["Urgency"] == "high"
    # la clave VAPID generada se guarda cifrada, no en claro
    assert "PRIVATE KEY" not in db.uno("SELECT valor FROM ajustes WHERE clave = 'push.vapid'")["valor"]


def test_bajas_y_reintentos(nav, ctx, servicio):
    recibidos, resp = servicio
    n, d = nav("laura@x.com"), Dispositivo()
    _json(n, "/cuenta/push/suscribir", d.sub())
    uid = usuario("laura@x.com")["id"]
    resp["estado"] = 500
    notificaciones.notificar(uid, "Aviso 1", None, categoria="operaciones")
    assert push.despachar() == (0, 1) and push.de_usuario(uid)[0]["fallos"] == 1
    resp["estado"] = 410                                                                     # el navegador la dio de baja
    push.despachar()
    assert push.de_usuario(uid) == []
    assert db.uno("SELECT COUNT(*) AS n FROM push_cola")["n"] == 0                           # se borra en cascada


def test_prueba_y_quitar(nav, ctx, servicio):
    recibidos, _ = servicio
    n, d = nav("laura@x.com"), Dispositivo()
    assert _json(n, "/cuenta/push/probar", {}).status_code == 400
    _json(n, "/cuenta/push/suscribir", d.sub())
    j = _json(n, "/cuenta/push/probar", {}).get_json()
    assert j["resultados"][0]["ok"] and d.descifrar(recibidos[-1]["cuerpo"])["tag"] == "prueba"
    otro = nav("pedro@x.com")
    sid = push.de_usuario(usuario("laura@x.com")["id"])[0]["id"]
    otro.post("/cuenta/push/quitar", {"id": sid})                                            # no puede quitar ajenos
    assert len(push.de_usuario(usuario("laura@x.com")["id"])) == 1
    assert _json(n, "/cuenta/push/quitar", {"endpoint": ENDPOINT}).get_json()["ok"]
    assert push.de_usuario(usuario("laura@x.com")["id"]) == []
    assert db.uno("SELECT COUNT(*) AS n FROM bitacora WHERE accion IN ('push.activado', 'push.quitado')")["n"] == 2
    assert "Notificaciones push en tus dispositivos" in n.get("/cuenta/avisos").get_data(as_text=True)
