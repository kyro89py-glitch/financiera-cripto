-- v0.32 · Cuentas de retiro registradas: a dónde se paga cada retiro. Los números van cifrados.
CREATE TABLE IF NOT EXISTS cuentas_retiro (
  id INTEGER PRIMARY KEY,
  cliente_id INTEGER NOT NULL REFERENCES clientes(id),
  tipo TEXT NOT NULL CHECK (tipo IN ('banco', 'usdt')),
  alias TEXT NOT NULL,
  entidad TEXT NOT NULL,             -- banco, o red de la billetera
  moneda TEXT,                       -- USD o PYG (solo bancos)
  numero TEXT NOT NULL,              -- número de cuenta o dirección, cifrado
  final TEXT NOT NULL,               -- últimos caracteres, para mostrar enmascarado
  huella TEXT NOT NULL,              -- para detectar duplicados sin descifrar
  titular TEXT NOT NULL,
  creada TEXT NOT NULL,
  habilitada_desde TEXT NOT NULL,    -- hasta entonces no se puede retirar a ella
  borrada TEXT,
  creada_por INTEGER REFERENCES usuarios(id)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_cuentas_retiro_huella ON cuentas_retiro(cliente_id, huella) WHERE borrada IS NULL;
CREATE INDEX IF NOT EXISTS ix_cuentas_retiro_cliente ON cuentas_retiro(cliente_id);

ALTER TABLE operaciones ADD COLUMN cuenta_retiro_id INTEGER REFERENCES cuentas_retiro(id);
