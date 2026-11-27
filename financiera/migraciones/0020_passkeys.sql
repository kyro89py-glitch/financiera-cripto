-- v0.31: passkeys (WebAuthn). Solo se guarda la clave pública: la privada nunca sale del dispositivo.
CREATE TABLE IF NOT EXISTS passkeys (
  id INTEGER PRIMARY KEY,
  usuario_id INTEGER NOT NULL REFERENCES usuarios(id),
  credencial_id TEXT NOT NULL UNIQUE,
  clave_publica TEXT NOT NULL,       -- PEM (SubjectPublicKeyInfo)
  alg INTEGER NOT NULL,              -- COSE: -7 ES256, -257 RS256, -8 EdDSA
  contador INTEGER NOT NULL DEFAULT 0,
  nombre TEXT NOT NULL,
  creada TEXT NOT NULL,
  ultimo_uso TEXT
);
CREATE INDEX IF NOT EXISTS ix_passkeys_usuario ON passkeys(usuario_id);
