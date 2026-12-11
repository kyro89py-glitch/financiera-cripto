"""Escrituras y lecturas a la vez: 8 hilos compran y venden (clientes distintos) mientras 4 hilos cargan pantallas."""
import os
RAIZ = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
CARPETA = os.environ.get("CARGA_DIR", "/tmp/carga")
DEMO = os.environ.get("DEMO_DB", "/tmp/demo.db")   # base creada con `flask sembrar-demo`
os.makedirs(CARPETA, exist_ok=True)
import os, shutil, sys, threading, time, statistics
sys.path.insert(0, RAIZ)
shutil.copy(CARPETA + "/c.db", CARPETA + "/k.db")
for e in ("-wal", "-shm"):
    if os.path.exists(CARPETA + "/k.db" + e): os.remove(CARPETA + "/k.db" + e)
from financiera import create_app, db, operaciones
app = create_app({"ENTORNO": "desarrollo", "SECRET_KEY": "x", "DATABASE": CARPETA + "/k.db", "SESSION_COOKIE_SECURE": False, "PRECIO_MAX_MINUTOS": 100000, "EXIGIR_2FA_EQUIPO": False})
with app.app_context():
    clientes = [dict(r) for r in db.todos("SELECT c.*, u.id AS uid FROM clientes c JOIN usuarios u ON u.id = c.usuario_id WHERE u.email LIKE 'carga%' LIMIT 8")]
errores, tiempos_w, tiempos_r = [], [], []
fin = time.time() + 20
def escritor(cli):
    with app.app_context():
        u = db.uno("SELECT * FROM usuarios WHERE id = ?", (cli["uid"],))
        n = 0
        while time.time() < fin:
            t = time.perf_counter()
            try:
                operaciones.operar(cli, "BTC" if n % 2 == 0 else "ETH", "compra" if n % 4 < 2 else "venta", 1500, u)
                tiempos_w.append((time.perf_counter() - t) * 1000)
            except operaciones.ErrorNegocio as e:
                tiempos_w.append((time.perf_counter() - t) * 1000)
            except Exception as e:
                errores.append(f"{type(e).__name__}: {e}")
            n += 1
def lector(email, urls):
    c = app.test_client()
    with app.app_context():
        u = db.uno("SELECT * FROM usuarios WHERE email = ?", (email,))
    with c.session_transaction() as s:
        s["uid"] = u["id"]; s["ver"] = u["sesion_ver"]; s["csrf"] = "x"; s["ult"] = time.time()
    i = 0
    while time.time() < fin:
        t = time.perf_counter(); r = c.get(urls[i % len(urls)]); i += 1
        tiempos_r.append((time.perf_counter() - t) * 1000)
        if r.status_code >= 500: errores.append(f"{r.status_code} {urls[i % len(urls)]}")
hilos = [threading.Thread(target=escritor, args=(c,)) for c in clientes]
hilos += [threading.Thread(target=lector, args=("lucia@demo.local", ["/cliente/movimientos", "/mercado", "/cliente/cartera", "/trading/BTC"])) for _ in range(2)]
hilos += [threading.Thread(target=lector, args=("admin@demo.local", ["/equipo/operaciones", "/equipo/", "/admin/panel"])) for _ in range(2)]
for h in hilos: h.start()
for h in hilos: h.join()
q = lambda v, p: sorted(v)[int(len(v) * p)] if v else 0
print(f"órdenes: {len(tiempos_w)} en 20 s ({len(tiempos_w)/20:.1f}/s) · mediana {statistics.median(tiempos_w):.0f} ms · p95 {q(tiempos_w, .95):.0f} ms")
print(f"pantallas: {len(tiempos_r)} · mediana {statistics.median(tiempos_r):.0f} ms · p95 {q(tiempos_r, .95):.0f} ms")
print("errores:", len(errores), errores[:5])
with app.app_context():
    from financiera import auditoria
    print("bitácora íntegra:", auditoria.verificar()["ok"], "· saldos negativos:", db.uno("SELECT COUNT(*) AS n FROM (SELECT cliente_id, activo, SUM(cantidad) s FROM libro GROUP BY 1, 2 HAVING s < 0)")["n"])
