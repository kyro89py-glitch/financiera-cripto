-- v0.31 · Límites personales del cliente y lectura de las conversaciones de soporte.
CREATE TABLE IF NOT EXISTS autolimites (
  cliente_id INTEGER NOT NULL REFERENCES clientes(id),
  clave TEXT NOT NULL,                   -- compras_dia | envios_dia | retiros_dia
  valor_cent INTEGER,                    -- tope vigente; NULL = sin límite propio
  nuevo_cent INTEGER,                    -- valor que entra en vigor en «aplica» (subir un tope espera 24 horas)
  quitar INTEGER NOT NULL DEFAULT 0,     -- 1 si lo pendiente es quitar el límite
  aplica TEXT,                           -- NULL si no hay cambio pendiente
  actualizado TEXT NOT NULL,
  PRIMARY KEY (cliente_id, clave)
);

ALTER TABLE consultas ADD COLUMN visto_cliente TEXT;
ALTER TABLE consultas ADD COLUMN visto_equipo TEXT;
