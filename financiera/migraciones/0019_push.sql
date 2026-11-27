-- v0.31: notificaciones push (Web Push). Cada dispositivo que el cliente activa es una suscripción.
CREATE TABLE IF NOT EXISTS push_suscripciones (
  id INTEGER PRIMARY KEY,
  usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
  endpoint TEXT NOT NULL UNIQUE,
  p256dh TEXT NOT NULL,
  auth TEXT NOT NULL,
  dispositivo TEXT NOT NULL DEFAULT '',
  creada TEXT NOT NULL,
  ultima_ok TEXT,
  fallos INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_push_usuario ON push_suscripciones(usuario_id);

CREATE TABLE IF NOT EXISTS push_cola (
  id INTEGER PRIMARY KEY,
  suscripcion_id INTEGER NOT NULL REFERENCES push_suscripciones(id) ON DELETE CASCADE,
  cuerpo TEXT NOT NULL,          -- JSON del aviso; se cifra para el dispositivo recién al enviarlo
  creado TEXT NOT NULL,
  intentos INTEGER NOT NULL DEFAULT 0,
  enviado TEXT,
  error TEXT
);
CREATE INDEX IF NOT EXISTS ix_push_cola ON push_cola(enviado, id);
