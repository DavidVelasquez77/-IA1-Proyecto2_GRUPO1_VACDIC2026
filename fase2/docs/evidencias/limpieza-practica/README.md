# Evidencia de limpieza con los CSV de práctica (#22)

Corrida sobre `db/practica/` (paquete oficial) con corte `2026-11-29`:

```bash
python -m fase2.limpieza --entrada db/practica --salida salidas/limpieza --fecha-corte 2026-11-29
```

| Tabla | Entrada | Conservadas | Corregidas | Descartadas | Cuarentena |
| --- | ---: | ---: | ---: | ---: | ---: |
| sucursal | 4 | 4 | 0 | 0 | 0 |
| cliente | 124 | 120 | 119 | 4 | 0 |
| producto | 20 | 18 | 13 | 2 | 0 |
| venta | 6160 | 5911 | 5911 | 238 | 11 |
| detalle_venta | 8942 | 7951 | 0 | 128 | 863 |

* Cada fila termina en un solo destino: entrada = conservadas + descartadas + cuarentena.
* La segunda pasada no cambia nada (R25, idempotencia verificada).
* El reporte identifica filas por su llave y no copia nombres ni correos de clientes. Los CSV limpios y la cuarentena no se versionan.
