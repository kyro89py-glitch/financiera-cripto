"""v0.31 · Passkeys: registro e ingreso verificados en el servidor contra un autenticador de software (ES256, Ed25519, RS256)."""
import base64
import hashlib
import json
import os
import struct

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, padding, rsa

from financiera import db, passkeys

from .conftest import CLAVE, usuario

ORIGEN, RP = "http://localhost", "localhost"


def b64u(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def de_b64u(t):
    return base64.urlsafe_b64decode(t + "=" * (-len(t) % 4))


def cbor(x):
    """Codificador CBOR mínimo para el autenticador de prueba (independiente del decodificador de la plataforma)."""
    def cab(mayor, n):
        if n < 24:
            return bytes([mayor << 5 | n])
        for info, largo in ((24, 1), (25, 2), (26, 4), (27, 8)):
            if n < 1 << (8 * largo):
                return bytes([mayor << 5 | info]) + n.to_bytes(largo, "big")
    if x is None:
        return b"\xf6"
    if isinstance(x, bool):
        return b"\xf5" if x else b"\xf4"
    if isinstance(x, int):
        return cab(0, x) if x >= 0 else cab(1, -1 - x)
    if isinstance(x, bytes):
        return cab(2, len(x)) + x
    if isinstance(x, str):
        return cab(3, len(x.encode())) + x.encode()
    if isinstance(x, list):
        return cab(4, len(x)) + b"".join(cbor(i) for i in x)
    if isinstance(x, dict):
        return cab(5, len(x)) + b"".join(cbor(k) + cbor(v) for k, v in x.items())
    raise TypeError(x)


class Autenticador:
    def __init__(self, tipo="es256"):
        self.tipo, self.cred, self.contador = tipo, os.urandom(32), 0
        if tipo == "es256":
            self.priv = ec.generate_private_key(ec.SECP256R1())
            n = self.priv.public_key().public_numbers()
            self.cose = {1: 2, 3: -7, -1: 1, -2: n.x.to_bytes(32, "big"), -3: n.y.to_bytes(32, "big")}
        elif tipo == "ed25519":
            self.priv = ed25519.Ed25519PrivateKey.generate()
            self.cose = {1: 1, 3: -8, -1: 6, -2: self.priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)}
        else:
            self.priv = rsa.generate_private_key(65537, 2048)
            n = self.priv.public_key().public_numbers()
            self.cose = {1: 3, 3: -257, -1: n.n.to_bytes(256, "big"), -2: n.e.to_bytes(3, "big")}

    def firmar(self, m):
        if self.tipo == "es256":
            return self.priv.sign(m, ec.ECDSA(hashes.SHA256()))
        if self.tipo == "ed25519":
            return self.priv.sign(m)
        return self.priv.sign(m, padding.PKCS1v15(), hashes.SHA256())

    def crear(self, opciones, origen=ORIGEN, rp=RP, flags=0x45):
        cd = json.dumps({"type": "webauthn.create", "challenge": opciones["challenge"], "origin": origen, "crossOrigin": False}).encode()
        ad = hashlib.sha256(rp.encode()).digest() + bytes([flags]) + struct.pack("!I", self.contador) + b"\x00" * 16 + \
            struct.pack("!H", len(self.cred)) + self.cred + cbor(self.cose)
        return {"id": b64u(self.cred), "rawId": b64u(self.cred), "type": "public-key",
                "response": {"clientDataJSON": b64u(cd), "attestationObject": b64u(cbor({"fmt": "none", "attStmt": {}, "authData": ad}))}}

    def obtener(self, opciones, origen=ORIGEN, rp=RP, flags=0x05, contador=None, handle=None, romper=False):
        self.contador = self.contador + 1 if contador is None else contador
        cd = json.dumps({"type": "webauthn.get", "challenge": opciones["challenge"], "origin": origen}).encode()
        ad = hashlib.sha256(rp.encode()).digest() + bytes([flags]) + struct.pack("!I", self.contador)
        firma = self.firmar(ad + hashlib.sha256(cd).digest())
        if romper:
            firma = firma[:-2] + bytes([firma[-2] ^ 1, firma[-1]])
        return {"id": b64u(self.cred), "rawId": b64u(self.cred), "type": "public-key",
                "response": {"clientDataJSON": b64u(cd), "authenticatorData": b64u(ad), "signature": b64u(firma), "userHandle": handle}}


def _json(n, url, datos):
    return n.c.post(url, data=json.dumps(datos), content_type="application/json", headers={"X-CSRF-Token": n.token()})


def _registrar(n, a, nombre="Mi teléfono"):
    o = _json(n, "/cuenta/passkeys/opciones", {"clave": CLAVE}).get_json()
    assert o["rp"]["id"] == RP and o["authenticatorSelection"]["userVerification"] == "required"
    return _json(n, "/cuenta/passkeys", {"credencial": a.crear(o), "nombre": nombre})


def _ingresar(nav_anon, a, **kw):
    o = _json(nav_anon, "/ingresar/passkey/opciones", {}).get_json()
    return _json(nav_anon, "/ingresar/passkey", {"credencial": a.obtener(o, **kw), "siguiente": "/cliente/cartera"})


@pytest.mark.parametrize("tipo", ["es256", "ed25519", "rsa"])
def test_registro_e_ingreso(nav, ctx, tipo):
    n, a = nav("laura@x.com"), Autenticador(tipo)
    assert _registrar(n, a).get_json()["ok"]
    pk = db.uno("SELECT * FROM passkeys")
    assert pk["usuario_id"] == usuario("laura@x.com")["id"] and "PRIVATE" not in pk["clave_publica"]
    anon = nav()
    r = _ingresar(anon, a)
    assert r.status_code == 200 and r.get_json()["ir"] == "/cliente/cartera"
    assert anon.get("/cliente/").status_code == 200                       # sesión abierta sin contraseña
    assert db.uno("SELECT contador, ultimo_uso FROM passkeys")["ultimo_uso"]
    assert "con la passkey «Mi teléfono»" in db.uno("SELECT detalle FROM bitacora WHERE accion = 'ingreso.ok' ORDER BY id DESC LIMIT 1")["detalle"]


def test_alta_exige_contrasena_y_valida_todo(nav, ctx):
    n, a = nav("laura@x.com"), Autenticador()
    assert _json(n, "/cuenta/passkeys/opciones", {"clave": "mala"}).status_code == 400
    o = _json(n, "/cuenta/passkeys/opciones", {"clave": CLAVE}).get_json()
    for malo in (a.crear(o, origen="https://evil.example"), a.crear(o, rp="evil.example"), a.crear(o, flags=0x41)):  # sin UV
        o = _json(n, "/cuenta/passkeys/opciones", {"clave": CLAVE}).get_json()
        assert _json(n, "/cuenta/passkeys", {"credencial": malo}).status_code == 400
    o = _json(n, "/cuenta/passkeys/opciones", {"clave": CLAVE}).get_json()
    ok = a.crear(o)
    assert _json(n, "/cuenta/passkeys", {"credencial": ok}).status_code == 200
    assert _json(n, "/cuenta/passkeys", {"credencial": ok}).status_code == 400           # el desafío no se reutiliza
    assert db.uno("SELECT COUNT(*) AS n FROM passkeys")["n"] == 1
    assert db.uno("SELECT COUNT(*) AS n FROM notificaciones WHERE texto LIKE 'Agregaste la passkey%'")["n"] == 1
    # otra persona no puede usar el desafío de esta sesión
    o = _json(n, "/cuenta/passkeys/opciones", {"clave": CLAVE}).get_json()
    p = nav("pedro@x.com")
    assert _json(p, "/cuenta/passkeys", {"credencial": Autenticador().crear(o)}).status_code == 400


def test_ingreso_rechaza_ataques(nav, ctx):
    n, a = nav("laura@x.com"), Autenticador()
    _registrar(n, a)
    for kw in ({"origen": "https://evil.example"}, {"rp": "evil.example"}, {"flags": 0x01}, {"romper": True},
               {"handle": b64u(b"otro-usuario-1234")}):
        r = _ingresar(nav(), a, **kw)
        assert r.status_code == 400, kw
    assert _ingresar(nav(), a).status_code == 200
    # un contador que no avanza indica una passkey copiada
    actual = db.uno("SELECT contador FROM passkeys")["contador"]
    r = _ingresar(nav(), a, contador=actual)
    assert r.status_code == 400 and "copiada" in r.get_json()["error"]
    assert db.uno("SELECT COUNT(*) AS n FROM bitacora WHERE accion = 'passkey.sospechosa'")["n"] == 1
    # desafío vencido o reutilizado
    anon = nav()
    o = _json(anon, "/ingresar/passkey/opciones", {}).get_json()
    cred = a.obtener(o)
    assert _json(anon, "/ingresar/passkey", {"credencial": cred}).status_code == 200
    assert _json(nav(), "/ingresar/passkey", {"credencial": cred}).status_code == 400
    # passkey desconocida y usuario desactivado
    assert _ingresar(nav(), Autenticador()).status_code == 400
    db.ejecutar("UPDATE usuarios SET activo = 0 WHERE email = 'laura@x.com'")
    assert _ingresar(nav(), a).status_code in (400, 403)


def test_borrar_passkey(nav, ctx):
    n, a = nav("laura@x.com"), Autenticador()
    _registrar(n, a, "Notebook")
    pid = db.uno("SELECT id FROM passkeys")["id"]
    assert "Notebook" in n.get("/cuenta/seguridad").get_data(as_text=True)
    nav("pedro@x.com").post(f"/cuenta/passkeys/{pid}/borrar", {"clave": CLAVE})         # ajena: no
    n.post(f"/cuenta/passkeys/{pid}/borrar", {"clave": "mala"})                          # sin contraseña: no
    assert db.uno("SELECT COUNT(*) AS n FROM passkeys")["n"] == 1
    n.post(f"/cuenta/passkeys/{pid}/borrar", {"clave": CLAVE})
    assert db.uno("SELECT COUNT(*) AS n FROM passkeys")["n"] == 0
    assert _ingresar(nav(), a).status_code == 400


def test_cbor_rechaza_basura():
    for malo in (b"", b"\x5f", b"\x9b" + b"\xff" * 8, b"\x58\x10abc"):
        with pytest.raises(passkeys.ErrorPasskey):
            passkeys.cbor(malo)
    assert passkeys.cbor(cbor({1: -7, "a": [True, None, b"x"]}))[0] == {1: -7, "a": [True, None, b"x"]}
