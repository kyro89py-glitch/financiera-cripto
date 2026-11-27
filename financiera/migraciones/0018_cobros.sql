-- v0.31: pedidos de dinero entre clientes y agenda de destinatarios con alias.
CREATE TABLE IF NOT EXISTS solicitudes_pago (
  id INTEGER PRIMARY KEY,
  de_cliente INTEGER NOT NULL REFERENCES clientes(id),   -- quien cobra
  a_cliente INTEGER NOT NULL REFERENCES clientes(id),    -- quien tiene que pagar
  monto_cent INTEGER NOT NULL CHECK (monto_cent > 0),
  concepto TEXT,
  estado TEXT NOT NULL DEFAULT 'pendiente' CHECK (estado IN ('pendiente', 'pagada', 'rechazada', 'cancelada', 'vencida')),
  creada TEXT NOT NULL,
  vence TEXT NOT NULL,
  resuelta TEXT,
  transferencia_id INTEGER REFERENCES transferencias(id)
);
CREATE INDEX IF NOT EXISTS ix_solicitudes_pago_a ON solicitudes_pago(a_cliente, estado);
CREATE INDEX IF NOT EXISTS ix_solicitudes_pago_de ON solicitudes_pago(de_cliente, estado);

CREATE TABLE IF NOT EXISTS contactos (
  id INTEGER PRIMARY KEY,
  cliente_id INTEGER NOT NULL REFERENCES clientes(id),   -- dueño de la agenda
  destino_id INTEGER NOT NULL REFERENCES clientes(id),
  alias TEXT NOT NULL,
  creado TEXT NOT NULL,
  UNIQUE (cliente_id, destino_id)
);
