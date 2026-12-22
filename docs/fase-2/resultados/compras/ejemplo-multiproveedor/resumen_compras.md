# Resumen de órdenes de compra (`compras-demo-multiproveedor-001`)

- **Versión:** `compras-v1.0.0-demo`
- **Fecha de corte:** `2026-11-29`
- **Es fixture:** `True`
- **Series evaluadas (`producto × sucursal × corte`):** `5`
- **Proveedores con orden emitida:** `3`
- **Líneas de compra emitidas:** `3`
- **Total de unidades sugeridas:** `84`
- **Omitidas por inventario suficiente (`cantidad_sugerida == 0`):** `1`
- **Filas en `sin_correspondencia.csv`:** `1`

## Archivos generados por proveedor

| Proveedor | Archivo CSV | Líneas | Unidades totales |
| --- | --- | ---: | ---: |
| Bayer | `orden_bayer.csv` | 1 | 28 |
| Genfar | `orden_genfar.csv` | 1 | 35 |
| Laboratorios Wakanda | `orden_laboratorios_wakanda.csv` | 1 | 21 |

## Motivos en `sin_correspondencia.csv`

| Motivo | Filas |
| --- | ---: |
| `producto_no_encontrado` | 1 |
