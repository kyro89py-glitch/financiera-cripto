"""v0.32 · Cuentas de retiro registradas: a nombre del titular, cifradas, con espera antes del primer retiro."""
import hashlib
import json

import pytest

from financiera import cuentas_retiro as cr
from financiera import db, operaciones

from .conftest import CLAVE, cliente, usuario
from .test_v08 import _saldo

_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _tron(semilla=1):
    cuerpo = b"\x41" + hashlib.sha256(bytes([semilla])).digest()[:20]
    crudo = cuerpo + hashlib.sha256(hashlib.sha256(cuerpo).digest()).digest()[:4]
    n, out = int.from_bytes(crudo, "big"), ""
    while n:
        n, r = divmod(n, 58)
        out = _B58[r] + out
    return out


@pytest.fixture
def con_cuenta(ctx):
    ctx.config["RETIRO_REQUIERE_CUENTA"] = True
    return ctx


def _pasar_espera():
    db.ejecutar("UPDATE cuentas_retiro SET habilitada_desde = '2000-01-01T00:00:00Z'")


def _agregar(n, **extra):
    datos = {"tipo": "banco", "entidad": "Banco Uno", "moneda": "USD", "numero": "12-345-678/9", "titular_doc": "1", "clave": CLAVE}
    datos.update(extra)
    return n.post("/cliente/cuentas-retiro", datos)


def test_agregar_cuenta_y_esperar_antes_de_retirar(nav, con_cuenta):
    laura, u = _saldo(300_000)
    n = nav("laura@x.com")
    with pytest.raises(operaciones.ErrorNegocio, match="Elige la cuenta"):
        operaciones.solicitar_retiro(laura, 10_000, u)
    assert "Cuentas de retiro" in n.get("/cliente/cuentas-retiro").get_data(as_text=True)
    assert "contraseña no es correcta" in _agregar(n, clave="mala").get_data(as_text=True)
    assert "a tu nombre" in _agregar(n, titular_doc="9.999.999").get_data(as_text=True)          # otro titular
    assert "entre 5 y 20" in _agregar(n, numero="12").get_data(as_text=True)
    _agregar(n)
    c = db.uno("SELECT * FROM cuentas_retiro")
    assert c["numero"].startswith("enc") and "123456789" not in c["numero"] and c["final"] == "6789"
    assert "ya está registrada" in _agregar(n, numero="123456789").get_data(as_text=True)
    assert db.uno("SELECT 1 FROM notificaciones WHERE usuario_id = ? AND texto LIKE '%como cuenta de retiro%'", (u["id"],))
    assert db.uno("SELECT 1 FROM bitacora WHERE accion = 'cuenta_retiro.agregada'")
    html = n.get("/cliente/retirar").get_data(as_text=True)
    assert "•••• 6789" in html and "se puede usar desde" in html and "disabled" in html
    with pytest.raises(operaciones.ErrorNegocio, match="es nueva"):
        operaciones.solicitar_retiro(laura, 10_000, u, cuenta_id=c["id"])
    _pasar_espera()
    with pytest.raises(cr.ErrorCuenta, match="en dólares"):                                       # cuenta en USD, cobro en guaraníes
        cr.para_retiro(laura["id"], c["id"], "transferencia", True)
    r = n.post("/cliente/retirar", {"monto": "100", "moneda": "USD", "metodo": "transferencia", "cuenta": str(c["id"]), "paso": "revisar"})
    assert "•••• 6789" in r.get_data(as_text=True) and f'name="cuenta" value="{c["id"]}"' in r.get_data(as_text=True)
    n.post("/cliente/retirar", {"monto": "100", "moneda": "USD", "metodo": "transferencia", "cuenta": str(c["id"]), "paso": "confirmar"})
    op = db.uno("SELECT * FROM operaciones WHERE tipo = 'retiro'")
    assert op["cuenta_retiro_id"] == c["id"]
    assert "•••• 6789" in n.get(f"/cliente/movimientos/{op['id']}").get_data(as_text=True)
    # no se borra con un retiro en curso
    assert "retiro en curso" in n.post(f"/cliente/cuentas-retiro/{c['id']}/borrar", follow_redirects=True).get_data(as_text=True)
    # otro cliente no puede usarla
    pedro = cliente("pedro@x.com")
    with pytest.raises(cr.ErrorCuenta, match="Elige la cuenta"):
        cr.para_retiro(pedro["id"], c["id"], "transferencia", False)


def test_equipo_ve_el_destino_y_el_numero_queda_registrado(nav, con_cuenta):
    laura, u = _saldo(300_000)
    _agregar(nav("laura@x.com"))
    _pasar_espera()
    cid = db.uno("SELECT id FROM cuentas_retiro")["id"]
    opid = operaciones.solicitar_retiro(laura, 10_000, u, cuenta_id=cid)
    op = nav("op@x.com")
    html = op.get(f"/equipo/operaciones/{opid}").get_data(as_text=True)
    assert "Pagar a: Banco Uno" in html and "•••• 6789" in html and "123456789" not in html and "Cuenta de destino registrada" in html
    html = op.post(f"/equipo/operaciones/{opid}/cuenta").get_data(as_text=True)
    assert "123456789" in html
    d = json.loads(db.uno("SELECT detalle FROM bitacora WHERE accion = 'cuenta_retiro.consultada'")["detalle"])
    assert f"retiro #{opid}" in d["texto"]
    assert nav("laura@x.com").post(f"/equipo/operaciones/{opid}/cuenta").status_code in (302, 403)


def test_borrar_y_limite_de_cuentas(nav, con_cuenta):
    _saldo(100_000)
    n = nav("laura@x.com")
    for i in range(cr.MAX_CUENTAS):
        _agregar(n, numero=f"5555500{i}")
    assert "hasta 5 cuentas" in _agregar(n, numero="99999999").get_data(as_text=True)
    primera = db.uno("SELECT id FROM cuentas_retiro ORDER BY id LIMIT 1")["id"]
    n.post(f"/cliente/cuentas-retiro/{primera}/borrar")
    assert db.uno("SELECT borrada FROM cuentas_retiro WHERE id = ?", (primera,))["borrada"]
    _agregar(n, numero="55555000")                                       # se puede volver a agregar después de borrarla
    assert db.uno("SELECT COUNT(*) AS n FROM cuentas_retiro WHERE borrada IS NULL")["n"] == cr.MAX_CUENTAS
    assert nav("pedro@x.com").post(f"/cliente/cuentas-retiro/{primera + 1}/borrar", follow_redirects=True).status_code == 200
    assert db.uno("SELECT borrada FROM cuentas_retiro WHERE id = ?", (primera + 1,))["borrada"] is None


def test_billeteras_usdt(nav, con_cuenta):
    con_cuenta.config["RETIRO_USDT_REDES"] = "TRON,BSC"
    laura, u = _saldo(200_000)
    n = nav("laura@x.com")
    assert "usdt" in operaciones.metodos("retiro")
    t = _tron(3)
    assert cr._tron_valida(t) and not cr._tron_valida(t[:-1] + ("A" if t[-1] != "A" else "B"))
    assert "no es válida" in _agregar(n, tipo="usdt", red="TRON", direccion=t[:-1] + "1", propia="1").get_data(as_text=True)
    assert "Confirma que la billetera es tuya" in _agregar(n, tipo="usdt", red="TRON", direccion=t).get_data(as_text=True)
    assert "red en la que pagamos" in _agregar(n, tipo="usdt", red="ETH", direccion="0x" + "a" * 40, propia="1").get_data(as_text=True)
    _agregar(n, tipo="usdt", red="TRON", direccion=t, propia="1")
    _agregar(n, tipo="usdt", red="BSC", direccion="0x" + "ab" * 20, propia="1")
    assert "minúsculas" in _agregar(n, tipo="usdt", red="BSC", direccion="0xAb" + "cd" * 19, propia="1").get_data(as_text=True)
    _pasar_espera()
    trc = db.uno("SELECT * FROM cuentas_retiro WHERE entidad = 'TRON (TRC-20)'")
    with pytest.raises(operaciones.ErrorNegocio, match="no sirve para el método"):
        operaciones.solicitar_retiro(laura, 10_000, u, metodo="transferencia", cuenta_id=trc["id"])
    opid = operaciones.solicitar_retiro(laura, 10_000, u, metodo="usdt", cuenta_id=trc["id"])
    assert db.uno("SELECT cuenta_retiro_id FROM operaciones WHERE id = ?", (opid,))["cuenta_retiro_id"] == trc["id"]


def test_efectivo_no_pide_cuenta_y_la_rotacion_de_claves_las_incluye(nav, con_cuenta):
    con_cuenta.config["OFICINA_DIRECCION"] = "Av. Mcal. López 1234"
    laura, u = _saldo(100_000)
    assert operaciones.solicitar_retiro(laura, 5_000, u, metodo="efectivo")
    _agregar(nav("laura@x.com"))
    from financiera import cifrado
    db.ejecutar("UPDATE cuentas_retiro SET numero = '123456789'")       # un valor en claro (por ejemplo, de una carga manual)
    campos, _ = cifrado._recifrar(False)
    assert campos >= 1 and db.uno("SELECT numero FROM cuentas_retiro")["numero"].startswith("enc")
    assert cr.numero_completo(db.uno("SELECT id FROM cuentas_retiro")["id"], usuario("op@x.com")) == "123456789"
