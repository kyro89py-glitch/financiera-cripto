-- v0.32 · Índices medidos con una base de carga (3.000 clientes, 160.000 asientos): consultas por cliente y fecha,
-- por operación y la bitácora por objeto. El índice de saldos cubre (cliente, activo, cantidad) y reemplaza al anterior.
CREATE INDEX IF NOT EXISTS ix_libro_saldos ON libro(cliente_id, activo, cantidad);
DROP INDEX IF EXISTS ix_libro_cliente;
CREATE INDEX IF NOT EXISTS ix_libro_cliente_ts ON libro(cliente_id, ts);
CREATE INDEX IF NOT EXISTS ix_libro_ts ON libro(ts);
CREATE INDEX IF NOT EXISTS ix_libro_operacion ON libro(operacion_id);
CREATE INDEX IF NOT EXISTS ix_ordenes_cliente ON ordenes(cliente_id, ts);
CREATE INDEX IF NOT EXISTS ix_operaciones_liquidadas ON operaciones(estado, tipo, resuelto_ts, liquidado_cent);
CREATE INDEX IF NOT EXISTS ix_bitacora_objeto ON bitacora(objeto, id);
CREATE INDEX IF NOT EXISTS ix_bitacora_accion ON bitacora(accion, id);
PRAGMA optimize;
