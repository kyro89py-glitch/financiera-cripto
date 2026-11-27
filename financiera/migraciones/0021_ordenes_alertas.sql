-- v0.31: stop dinámico (trailing), vencimiento de órdenes programadas y alertas por indicadores.
ALTER TABLE programadas ADD COLUMN trailing_pct TEXT;   -- distancia en %, solo para el stop dinámico
ALTER TABLE programadas ADD COLUMN extremo TEXT;        -- mejor precio visto desde que se creó (máximo al vender, mínimo al comprar)
ALTER TABLE programadas ADD COLUMN vence TEXT;          -- si se llega a esta fecha sin activarse, se cancela sola
ALTER TABLE alertas_precio ADD COLUMN params TEXT;      -- JSON de la alerta por indicador (periodos)
ALTER TABLE alertas_precio ADD COLUMN ref TEXT;         -- último estado visto (por ejemplo, la media corta encima o debajo)
