"""Acceso a la base de datos SQLite y comandos de mantenimiento."""
import contextlib
import os
import sqlite3

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
from datetime import datetime, timezone
from importlib import resources

import click
from flask import current_app, g


def conexion():
    if "db" not in g:
        c = sqlite3.connect(current_app.config["DATABASE"], timeout=15, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        c.execute("PRAGMA busy_timeout = 15000")
        g.db = c
    return g.db


def cerrar(_error=None):
    c = g.pop("db", None)
    if c is not None:
        c.close()


# ---- sumas de unidades sin desbordar ----
# SQLite guarda enteros de 64 bits y SUM() falla con «integer overflow» pasando 9,2 × 10^18. Con unidades de 1e-8, eso
# son unos 92.000 millones de monedas: una moneda de precio muy bajo (SHIB, PEPE) lo supera con medio millón de dólares
# sumando a todos los clientes. Se suma por separado la parte entera (monedas) y el resto, y se unen en Python.
ESCALA_UNIDADES = 100_000_000


def suma_unidades(col="cantidad", alias="u"):
    """Fragmento SELECT con la suma exacta en dos partes; unir() la recompone."""
    return f"SUM({col} / {ESCALA_UNIDADES}) AS {alias}_a, SUM({col} % {ESCALA_UNIDADES}) AS {alias}_b"


def unir(fila, alias="u"):
    a = fila[f"{alias}_a"]
    return 0 if a is None else a * ESCALA_UNIDADES + fila[f"{alias}_b"]


def uno(sql, args=()):
    return conexion().execute(sql, args).fetchone()


def todos(sql, args=()):
    return conexion().execute(sql, args).fetchall()


def ejecutar(sql, args=()):
    return conexion().execute(sql, args)


@contextlib.contextmanager
def transaccion():
    """Agrupa varias escrituras en una transacción exclusiva. Admite anidamiento."""
    c = conexion()
    if c.in_transaction:
        yield c
        return
    c.execute("BEGIN IMMEDIATE")
    try:
        yield c
    except BaseException:
        c.execute("ROLLBACK")
        raise
    else:
        c.execute("COMMIT")


def _migraciones():
    carpeta = resources.files(__package__).joinpath("migraciones")
    out = []
    for f in carpeta.iterdir():
        nombre = f.name
        if nombre.endswith(".sql") and nombre[:4].isdigit():
            out.append((int(nombre[:4]), nombre, f.read_text(encoding="utf-8")))
    return sorted(out)


@contextlib.contextmanager
def _candado():
    """Evita que dos procesos apliquen migraciones a la vez (por ejemplo, varios workers al arrancar)."""
    ruta = current_app.config["DATABASE"]
    if ruta == ":memory:" or fcntl is None:
        yield
        return
    with open(ruta + ".lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def migrar():
    """Aplica en orden las migraciones pendientes. La versión aplicada se guarda en PRAGMA user_version."""
    c = conexion()
    aplicadas = []
    with _candado():
        if current_app.config["DATABASE"] != ":memory:":
            c.execute("PRAGMA journal_mode = WAL")
        version = c.execute("PRAGMA user_version").fetchone()[0]
        pendientes = [m for m in _migraciones() if m[0] > version]
        if not pendientes:
            return aplicadas
        # Algunas migraciones reconstruyen tablas: las claves foráneas se desactivan durante la migración
        # (no se puede dentro de una transacción) y se verifican antes de confirmar cada una.
        c.execute("PRAGMA foreign_keys = OFF")
        try:
            for numero, nombre, sql in pendientes:
                c.executescript(f"BEGIN IMMEDIATE;\n{sql}\nPRAGMA user_version = {numero};")
                rotas = c.execute("PRAGMA foreign_key_check").fetchall()
                if rotas:
                    c.execute("ROLLBACK")
                    raise RuntimeError(f"La migración {nombre} deja referencias rotas: {[tuple(r) for r in rotas[:5]]}")
                c.execute("COMMIT")
                aplicadas.append(nombre)
        finally:
            if c.in_transaction:
                c.execute("ROLLBACK")
            c.execute("PRAGMA foreign_keys = ON")
    return aplicadas


def version():
    return conexion().execute("PRAGMA user_version").fetchone()[0]


@click.command("migrar")
def cmd_migrar():
    """Crea o actualiza la base de datos aplicando las migraciones pendientes."""
    aplicadas = migrar()
    for nombre in aplicadas:
        click.echo("Aplicada " + nombre)
    click.echo(f"Base de datos en la versión {version()}: " + current_app.config["DATABASE"])


@click.command("respaldar")
@click.argument("destino", required=False)
def cmd_respaldar(destino):
    """Copia la base de datos en caliente a un archivo de respaldo."""
    if not destino:
        marca = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        base = os.path.dirname(os.path.abspath(current_app.config["DATABASE"]))
        destino = os.path.join(base, f"respaldo-{marca}.db")
    dst = sqlite3.connect(destino)
    with dst:
        conexion().backup(dst)
    dst.close()
    click.echo("Respaldo guardado en " + destino)


def init_app(app):
    app.teardown_appcontext(cerrar)
    app.cli.add_command(cmd_migrar)
    app.cli.add_command(cmd_respaldar)
