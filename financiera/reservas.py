"""Prueba de pasivos: árbol de Merkle con sumas sobre los saldos de los clientes en un momento dado.

Cada cliente con saldo es una hoja: H("hoja|" + secreto + "|" + saldos). Cada nodo guarda el hash de sus dos hijos junto con
la suma de sus saldos por activo, así la raíz publica a la vez un hash y el total que la plataforma debe a sus clientes, y
nadie puede quitar ni achicar una hoja sin que cambie la raíz. Cada cliente recibe su secreto y el camino hasta la raíz y lo
comprueba por su cuenta (en el navegador o con cualquier programa que calcule SHA-256).

Esto prueba los PASIVOS según el libro de la plataforma. Compararlos con los activos en custodia (cuentas y billeteras) queda
pendiente de integración: mientras no haya custodia real conectada no es una prueba de reservas completa."""
import hashlib
import json
import secrets

import click
from flask.cli import with_appcontext

from . import auditoria, db
from .tiempo import ahora


def canon(saldos):
    """Forma canónica de un conjunto de saldos: claves ordenadas, valores enteros como texto, sin espacios."""
    return json.dumps({k: str(int(v)) for k, v in saldos.items()}, sort_keys=True, separators=(",", ":"))


def _sha(texto):
    return hashlib.sha256(texto.encode()).hexdigest()


def hash_hoja(nonce, saldos):
    return _sha("hoja|" + nonce + "|" + canon(saldos))


def hash_nodo(izq, der):
    return _sha("nodo|" + izq[0] + "|" + canon(izq[1]) + "|" + der[0] + "|" + canon(der[1]))


def sumar(a, b):
    return {k: int(a.get(k, 0)) + int(b.get(k, 0)) for k in set(a) | set(b)}


def _niveles(hojas):
    """hojas: [(hash, saldos)] en orden. Devuelve la lista de niveles, del de las hojas a la raíz. Un nodo sin pareja sube igual."""
    niveles = [hojas]
    while len(niveles[-1]) > 1:
        n = niveles[-1]
        niveles.append([(hash_nodo(n[i], n[i + 1]), sumar(n[i][1], n[i + 1][1])) if i + 1 < len(n) else n[i] for i in range(0, len(n), 2)])
    return niveles


def camino(niveles, idx):
    out = []
    for nivel in niveles[:-1]:
        hermano = idx ^ 1
        if hermano < len(nivel):
            out.append({"lado": "izq" if hermano < idx else "der", "hash": nivel[hermano][0],
                        "sumas": {k: str(v) for k, v in nivel[hermano][1].items()}})
        idx //= 2
    return out


def verificar(nonce, saldos, pasos, raiz, totales):
    """Recalcula la raíz desde una hoja. Devuelve (ok, motivo)."""
    actual = (hash_hoja(nonce, saldos), {k: int(v) for k, v in saldos.items()})
    for p in pasos:
        sumas = {k: int(v) for k, v in p["sumas"].items()}
        if any(v < 0 for v in sumas.values()):
            return False, "Un nodo del camino tiene un saldo negativo."
        otro = (p["hash"], sumas)
        actual = (hash_nodo(otro, actual), sumar(otro[1], actual[1])) if p["lado"] == "izq" else (hash_nodo(actual, otro), sumar(actual[1], otro[1]))
    if actual[0] != raiz:
        return False, "La raíz calculada no coincide con la publicada."
    if canon(actual[1]) != canon({k: int(v) for k, v in totales.items()}):
        return False, "Los totales calculados no coinciden con los publicados."
    return True, "Tu saldo está incluido en el total publicado."


def crear_corte(usuario=None, ts=None):
    ts = ts or ahora()
    hasta = db.uno("SELECT COALESCE(MAX(id), 0) AS m FROM libro WHERE ts <= ?", (ts,))["m"]
    filas = [dict(f, u=db.unir(f)) for f in db.todos(f"SELECT cliente_id, activo, {db.suma_unidades()} FROM libro WHERE id <= ? AND ts <= ?"
                                                     " GROUP BY cliente_id, activo", (hasta, ts))]
    filas = [f for f in filas if f["u"]]
    por = {}
    for f in filas:
        if f["u"] < 0:
            raise ValueError(f"El cliente #{f['cliente_id']} tiene saldo negativo en {f['activo']}: revisa el libro antes del corte.")
        por.setdefault(f["cliente_id"], {})[f["activo"]] = f["u"]
    if not por:
        raise ValueError("No hay saldos de clientes para el corte.")
    orden = list(por)
    secrets.SystemRandom().shuffle(orden)  # la posición de la hoja no dice nada del cliente
    hojas = []
    for cid in orden:
        nonce = secrets.token_hex(16)
        hojas.append((cid, nonce, por[cid], hash_hoja(nonce, por[cid])))
    niveles = _niveles([(h, s) for _, _, s, h in hojas])
    raiz, totales = niveles[-1][0]
    with db.transaccion() as c:
        corte = c.execute("INSERT INTO reservas_cortes (ts, raiz, totales, cuentas, libro_hasta, creado_por) VALUES (?, ?, ?, ?, ?, ?)",
                          (ts, raiz, canon(totales), len(hojas), hasta, usuario["id"] if usuario else None)).lastrowid
        c.executemany("INSERT INTO reservas_hojas (corte_id, cliente_id, idx, nonce, saldos, hoja) VALUES (?, ?, ?, ?, ?, ?)",
                      [(corte, cid, i, nonce, canon(s), h) for i, (cid, nonce, s, h) in enumerate(hojas)])
    auditoria.registrar("reservas.corte", f"corte:{corte}", {"texto": f"Generó el corte #{corte} de la prueba de pasivos: {len(hojas)} cuentas, raíz {raiz[:16]}…",
                                                             "raiz": raiz, "totales": canon(totales)}, usuario=usuario)
    return corte


def cortes(limite=24):
    return db.todos("SELECT * FROM reservas_cortes ORDER BY id DESC LIMIT ?", (limite,))


def ultimo():
    return db.uno("SELECT * FROM reservas_cortes ORDER BY id DESC LIMIT 1")


def prueba_de(corte, cliente_id):
    """Todo lo que el cliente necesita para comprobar su hoja, o None si no tenía saldo en ese corte."""
    h = db.uno("SELECT * FROM reservas_hojas WHERE corte_id = ? AND cliente_id = ?", (corte["id"], cliente_id))
    if not h:
        return None
    hojas = [(r["hoja"], json.loads(r["saldos"])) for r in db.todos("SELECT hoja, saldos FROM reservas_hojas WHERE corte_id = ? ORDER BY idx", (corte["id"],))]
    niveles = _niveles(hojas)
    return {"corte": corte["id"], "ts": corte["ts"], "raiz": corte["raiz"], "totales": json.loads(corte["totales"]), "cuentas": corte["cuentas"],
            "nonce": h["nonce"], "saldos": json.loads(h["saldos"]), "hoja": h["hoja"], "camino": camino(niveles, h["idx"]),
            "algoritmo": {"hoja": 'sha256("hoja|" + nonce + "|" + saldos_canonicos)',
                          "nodo": 'sha256("nodo|" + hash_izq + "|" + sumas_izq + "|" + hash_der + "|" + sumas_der)',
                          "canonico": "JSON con claves ordenadas, valores enteros como texto y sin espacios",
                          "unidades": "USD en centavos; criptomonedas en unidades de 1e-8"}}


def control(corte):
    """Control interno: el total de la raíz coincide con la suma del libro al momento del corte."""
    libro = {f["activo"]: db.unir(f) for f in db.todos(f"SELECT activo, {db.suma_unidades()} FROM libro WHERE id <= ? AND ts <= ? GROUP BY activo",
                                                       (corte["libro_hasta"], corte["ts"]))}
    libro = {a: u for a, u in libro.items() if u}
    return canon(libro) == corte["totales"]


@click.command("reservas-corte")
@with_appcontext
def cmd_corte():
    """Genera un corte de la prueba de pasivos con los saldos de este momento (para programarlo, por ejemplo, cada mes)."""
    cid = crear_corte()
    c = db.uno("SELECT * FROM reservas_cortes WHERE id = ?", (cid,))
    click.echo(f"Corte #{cid}: {c['cuentas']} cuentas, raíz {c['raiz']}")
