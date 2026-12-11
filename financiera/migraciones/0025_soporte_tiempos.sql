-- v0.32 · Tiempos del soporte: primera respuesta del equipo y cierre de cada consulta.
ALTER TABLE consultas ADD COLUMN primera_respuesta_ts TEXT;
ALTER TABLE consultas ADD COLUMN cerrada_ts TEXT;
UPDATE consultas SET primera_respuesta_ts = (SELECT MIN(m.ts) FROM consulta_mensajes m WHERE m.consulta_id = consultas.id AND m.del_equipo = 1);
UPDATE consultas SET cerrada_ts = actualizada WHERE estado = 'cerrada';
CREATE INDEX IF NOT EXISTS ix_consultas_creada ON consultas(creada);
CREATE INDEX IF NOT EXISTS ix_consulta_mensajes_ts ON consulta_mensajes(ts);
