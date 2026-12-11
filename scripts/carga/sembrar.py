"""Base de carga: la demo + 3.000 clientes sintéticos con historia, y una clienta (Lucía) con mucha actividad."""
import os
RAIZ = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
CARPETA = os.environ.get("CARGA_DIR", "/tmp/carga")
DEMO = os.environ.get("DEMO_DB", "/tmp/demo.db")   # base creada con `flask sembrar-demo`
os.makedirs(CARPETA, exist_ok=True)
import random, shutil, sqlite3
from datetime import datetime, timedelta, timezone
shutil.copy(DEMO, CARPETA + "/c.db")
c = sqlite3.connect(CARPETA + "/c.db")
rnd = random.Random(7)
fin = datetime.now(timezone.utc)
ts = lambda d: (fin - timedelta(minutes=d)).strftime("%Y-%m-%dT%H:%M:%SZ")
hash_ = c.execute("SELECT clave_hash FROM usuarios WHERE email = 'lucia@demo.local'").fetchone()[0]
activos = [r[0] for r in c.execute("SELECT codigo FROM activos WHERE codigo != 'USD'")]
precio = {a: float(p) for a, p in c.execute("SELECT activo, precio FROM precios")}
op_id = c.execute("SELECT MAX(id) FROM operaciones").fetchone()[0]
c.execute("BEGIN")
lucia = c.execute("SELECT c.id, u.id FROM clientes c JOIN usuarios u ON u.id = c.usuario_id WHERE u.email = 'lucia@demo.local'").fetchone()
def historia(cid, uid, n_ops, n_ordenes, n_notif):
    global op_id
    tenencia = {}
    c.execute("INSERT INTO libro (cliente_id, activo, cantidad, concepto, ts) VALUES (?, 'USD', ?, 'deposito', ?)", (cid, 500_000_000, ts(60 * 24 * 200)))
    for i in range(n_ordenes):
        op_id += 1
        a = rnd.choice(activos); p = precio.get(a, 1.0) or 1.0; usd = rnd.randint(1000, 50000)
        cant = int(usd / 100 / p * 1e8); t = ts(60 * 24 * 180 - i * (60 * 24 * 179) // max(n_ordenes, 1))
        lado = rnd.choice(("compra", "venta")) if tenencia.get(a, 0) >= cant else "compra"
        tenencia[a] = tenencia.get(a, 0) + (cant if lado == "compra" else -cant)
        c.execute("INSERT INTO operaciones (id, cliente_id, tipo, monto_cent, estado, creado, resuelto_ts, liquidado_cent, activo) VALUES (?, ?, ?, ?, 'liquidada', ?, ?, ?, ?)",
                  (op_id, cid, lado, usd, t, t, usd, a))
        c.execute("INSERT INTO ordenes (operacion_id, cliente_id, activo, lado, cantidad, precio, importe_cent, ts, venue) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'simulado')",
                  (op_id, cid, a, lado, cant, str(p), usd, t))
        s = 1 if lado == "compra" else -1
        c.execute("INSERT INTO libro (cliente_id, activo, cantidad, concepto, operacion_id, ts) VALUES (?, ?, ?, ?, ?, ?)", (cid, a, s * cant, lado, op_id, t))
        c.execute("INSERT INTO libro (cliente_id, activo, cantidad, concepto, operacion_id, ts) VALUES (?, 'USD', ?, ?, ?, ?)", (cid, -s * usd, lado, op_id, t))
    for i in range(n_ops):
        op_id += 1
        t = ts(rnd.randint(1, 60 * 24 * 180)); tipo = rnd.choice(("aporte", "retiro"))
        c.execute("INSERT INTO operaciones (id, cliente_id, tipo, monto_cent, estado, creado, resuelto_ts, liquidado_cent, metodo) VALUES (?, ?, ?, ?, 'liquidada', ?, ?, ?, 'transferencia')",
                  (op_id, cid, tipo, 10000, t, t, 10000))
    c.executemany("INSERT INTO notificaciones (usuario_id, texto, enlace, leida, ts, categoria) VALUES (?, ?, '/cliente/', ?, ?, 'operaciones')",
                  [(uid, f"Aviso sintético {i}", rnd.random() < .8, ts(rnd.randint(1, 60 * 24 * 90))) for i in range(n_notif)])
for k in range(3000):
    uid = c.execute("INSERT INTO usuarios (email, nombre, rol, clave_hash, creado, terminos_version) VALUES (?, ?, 'cliente', ?, ?, 99)",
                    (f"carga{k}@demo.local", f"Cliente Carga {k}", hash_, ts(60 * 24 * 300))).lastrowid
    cid = c.execute("INSERT INTO clientes (usuario_id, nombre, documento, tipo, perfil_riesgo, modelo, kyc_estado, creado) VALUES (?, ?, ?, 'persona', 'moderado', 'equilibrio', 'verificado', ?)",
                    (uid, f"Cliente Carga {k}", f"CI {9000000 + k}", ts(60 * 24 * 300))).lastrowid
    historia(cid, uid, 8, 25, 30)
historia(lucia[0], lucia[1], 300, 4000, 3000)
c.execute("COMMIT")
print("saldos negativos:", c.execute("SELECT COUNT(*) FROM (SELECT cliente_id, activo, SUM(cantidad) s FROM libro GROUP BY 1, 2 HAVING s < 0)").fetchone()[0])
for t in ["usuarios", "clientes", "libro", "ordenes", "operaciones", "notificaciones"]:
    print(t, c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0])
c.execute("ANALYZE"); c.close()
