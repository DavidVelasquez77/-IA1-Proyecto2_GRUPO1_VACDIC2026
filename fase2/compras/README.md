# Módulo de órdenes de compra CSV por proveedor (`fase2/compras/`, Issue #32)

Implementación reproducible en Python del contrato de compras definido en [diseno-quiebres-y-pronostico.md](../../docs/fase-2/diseno-quiebres-y-pronostico.md) (§7) y [contracts/pipeline.md](../../contracts/pipeline.md) (§5). Convierte el CSV consolidado de pronóstico (`pronostico_compras.csv`) en archivos de orden de compra separados por proveedor/laboratorio (`orden_<proveedor>.csv`) y registra en `sin_correspondencia.csv` toda combinación inválida, incompleta, sin proveedor o ambigua.

## Reglas aplicadas
- **Consolidación sin doble conteo:** agrupa por `(producto_id, sucursal_id, fecha_corte)`, verifica que `cantidad_sugerida_total_4_semanas` sea idéntica en las 4 filas semanales del horizonte y toma el total **una sola vez** (sin sumar la columna repetida ni descontar inventario dos veces). Si recibe un fixture sin columna `cantidad_sugerida_total_4_semanas`, aplica `ceil(max(0, sum(unidades_pronosticadas) + stock_seguridad - existencias))`.
- **Inventario suficiente (`cantidad_sugerida == 0`):** se omite de los CSVs de orden sin generar archivos vacíos de proveedor y queda auditado en `resumen_compras.json` y `resumen_compras.md`.
- **Anomalías en `sin_correspondencia.csv`:** registra `pronostico_o_inventario_incompleto`, `cantidad_sugerida_inconsistente_entre_semanas`, `producto_no_encontrado`, `sucursal_no_encontrada`, `proveedor_no_identificado` y `asociacion_ambigua_proveedor`.

## Modos de ejecución

### 1. Corrida sobre la salida real del pronóstico (`2026-11-29`)

```bash
python -m fase2.compras --config fase2/compras/config.example.yaml
```

### 2. Corrida demostrativa multiproveedor con órdenes positivas

```bash
python -m fase2.compras --config fase2/compras/config.example.yaml --pronostico-csv tests/fixtures/compras/pronostico-multiproveedor-ejemplo.csv --salida docs/fase-2/resultados/compras/ejemplo-multiproveedor --run-id compras-demo-multiproveedor-001 --es-fixture
```

### 3. Integración con `fase2.pipeline`

```bash
python -m fase2.compras --config <run_dir>/config.efectiva.yaml --run-dir <run_dir> --salida <run_dir>/compras
```
