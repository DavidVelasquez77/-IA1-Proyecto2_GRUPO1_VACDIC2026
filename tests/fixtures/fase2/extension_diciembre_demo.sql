-- Solo para una copia aislada de los datos ficticios de ejemplo.
-- Extiende tickets y fotos hacia diciembre para probar el corte semanal.
BEGIN;
SET LOCAL search_path = farmacia, public;

CREATE TEMP TABLE demo_ventas ON COMMIT DROP AS
SELECT venta_id AS anterior, nextval(pg_get_serial_sequence('farmacia.venta', 'venta_id')) AS nuevo,
       fecha + interval '28 days' AS fecha, sucursal_id, cliente_id, total
FROM venta
WHERE fecha >= timestamp '2026-11-03' AND fecha < timestamp '2026-11-27';

INSERT INTO venta (venta_id, fecha, sucursal_id, cliente_id, total)
SELECT nuevo, fecha, sucursal_id, cliente_id, total FROM demo_ventas;

INSERT INTO detalle_venta (venta_id, producto_id, cantidad, precio_unitario, descuento)
SELECT v.nuevo, d.producto_id, d.cantidad, d.precio_unitario, d.descuento
FROM detalle_venta d JOIN demo_ventas v ON v.anterior = d.venta_id;

INSERT INTO inventario (producto_id, sucursal_id, fecha, existencias)
SELECT producto_id, sucursal_id, fecha + 28, existencias
FROM inventario
WHERE fecha BETWEEN date '2026-11-03' AND date '2026-11-26';

-- Foto ficticia explícita al corte del domingo, solo para demostrar compras.
INSERT INTO inventario (producto_id, sucursal_id, fecha, existencias)
SELECT DISTINCT ON (producto_id, sucursal_id) producto_id, sucursal_id, date '2026-12-20', existencias
FROM inventario WHERE fecha < date '2026-12-20'
ORDER BY producto_id, sucursal_id, fecha DESC;
COMMIT;
