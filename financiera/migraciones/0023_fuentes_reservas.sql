-- v0.31 · Fuentes de noticias con importación programada y cortes de la prueba de pasivos (árbol de Merkle con sumas).
CREATE TABLE IF NOT EXISTS fuentes_noticias (
  id INTEGER PRIMARY KEY,
  nombre TEXT NOT NULL,
  url TEXT NOT NULL UNIQUE,
  cada_min INTEGER NOT NULL DEFAULT 60,
  activa INTEGER NOT NULL DEFAULT 1,
  ultima TEXT,                       -- último intento
  resultado TEXT,                    -- texto legible del último intento
  fallos INTEGER NOT NULL DEFAULT 0, -- fallos seguidos; a los 5 se pausa
  creada TEXT NOT NULL,
  creada_por INTEGER REFERENCES usuarios(id)
);

CREATE TABLE IF NOT EXISTS reservas_cortes (
  id INTEGER PRIMARY KEY,
  ts TEXT NOT NULL,                  -- momento de los saldos
  raiz TEXT NOT NULL,                -- hash de la raíz del árbol
  totales TEXT NOT NULL,             -- JSON {activo: unidades mínimas en texto}
  cuentas INTEGER NOT NULL,
  libro_hasta INTEGER NOT NULL,      -- último asiento del libro incluido: fija el corte aunque haya asientos en el mismo segundo
  creado_por INTEGER REFERENCES usuarios(id)
);

CREATE TABLE IF NOT EXISTS reservas_hojas (
  corte_id INTEGER NOT NULL REFERENCES reservas_cortes(id) ON DELETE CASCADE,
  cliente_id INTEGER NOT NULL REFERENCES clientes(id),
  idx INTEGER NOT NULL,              -- posición (al azar) de la hoja en el árbol
  nonce TEXT NOT NULL,               -- secreto de la hoja: solo lo ve su cliente
  saldos TEXT NOT NULL,              -- JSON canónico de los saldos de la hoja
  hoja TEXT NOT NULL,
  PRIMARY KEY (corte_id, cliente_id)
);
CREATE INDEX IF NOT EXISTS ix_reservas_hojas_idx ON reservas_hojas(corte_id, idx);
