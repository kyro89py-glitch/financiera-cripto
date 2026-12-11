"""Mide cada pantalla GET (cliente: Lucía con mucha actividad; equipo: admin) sobre la base de carga.
Uso: python3 medir.py [repeticiones] [filtro]"""
import os
RAIZ = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
CARPETA = os.environ.get("CARGA_DIR", "/tmp/carga")
DEMO = os.environ.get("DEMO_DB", "/tmp/demo.db")   # base creada con `flask sembrar-demo`
os.makedirs(CARPETA, exist_ok=True)
import os, re, shutil, sqlite3, statistics, sys, time
sys.path.insert(0, RAIZ)
shutil.copy(CARPETA + "/c.db", CARPETA + "/m.db")
for ext in ("-wal", "-shm"):
    if os.path.exists(CARPETA + "/m.db" + ext): os.remove(CARPETA + "/m.db" + ext)
from flask import g
from financiera import create_app, db
app = create_app({"ENTORNO": "desarrollo", "SECRET_KEY": "x", "DATABASE": CARPETA + "/m.db", "SESSION_COOKIE_SECURE": False, "PRECIO_MAX_MINUTOS": 100000, "EXIGIR_2FA_EQUIPO": False})
original = db.conexion
def contada():
    nueva = "db" not in g
    c = original()
    if nueva:
        g.consultas = 0
        def cb(_s): g.consultas += 1
        c.set_trace_callback(cb)
    return c
db.conexion = contada
REP = int(sys.argv[1]) if len(sys.argv) > 1 else 5
FILTRO = sys.argv[2] if len(sys.argv) > 2 else ""
def cliente(email):
    c = app.test_client()
    with app.app_context():
        u = db.uno("SELECT * FROM usuarios WHERE email = ?", (email,))
    with c.session_transaction() as s:
        s["uid"] = u["id"]; s["ver"] = u["sesion_ver"]; s["csrf"] = "x"; s["ult"] = time.time()
    return c
def rutas(prefijos):
    out = []
    for r in app.url_map.iter_rules():
        if "GET" not in r.methods or r.endpoint == "static" or r.arguments - {"activo", "codigo"}:
            continue
        url = re.sub(r"<(?:[^:<>]+:)?(activo|codigo)>", "BTC", r.rule)
        if url.startswith(prefijos) and not url.endswith((".csv", ".json", ".svg", ".xml", ".txt", ".pdf")) and "salir" not in url:
            out.append(url)
    return sorted(set(out))
res = []
for email, pref in (("lucia@demo.local", ("/cliente", "/cuenta", "/mercado", "/trading", "/herramientas", "/academia")),
                    ("admin@demo.local", ("/equipo", "/admin"))):
    c = cliente(email)
    with app.app_context():
        pass
    for u in rutas(pref):
        if FILTRO and FILTRO not in u: continue
        t, q, st = [], 0, None
        for i in range(REP):
            t0 = time.perf_counter()
            with app.app_context():
                r = c.get(u)
                q = g.get("consultas", q)
            t.append((time.perf_counter() - t0) * 1000); st = r.status_code
        res.append((statistics.median(t), max(t), q, st, email.split("@")[0], u))
res.sort(reverse=True)
print(f"{'mediana':>8} {'max':>8} {'SQL':>5}  estado  quién   ruta")
for m, mx, q, st, quien, u in res[:int(os.environ.get('TOP', 30))]:
    print(f"{m:8.0f} {mx:8.0f} {q:5d}  {st:5}   {quien:6} {u}")
print("total rutas:", len(res), "· suma de medianas:", round(sum(r[0] for r in res)), "ms")
