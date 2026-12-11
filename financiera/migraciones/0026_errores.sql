-- v0.32 · Errores del servidor guardados (sin datos personales) para el estado del sistema.
CREATE TABLE IF NOT EXISTS errores (
  id INTEGER PRIMARY KEY,
  ts TEXT NOT NULL,
  rid TEXT,                  -- identificador de la solicitud (aparece en la página de error que ve el usuario)
  metodo TEXT,
  ruta TEXT,
  tipo TEXT NOT NULL,        -- clase de la excepción
  usuario_id INTEGER
);
CREATE INDEX IF NOT EXISTS ix_errores_ts ON errores(ts);
