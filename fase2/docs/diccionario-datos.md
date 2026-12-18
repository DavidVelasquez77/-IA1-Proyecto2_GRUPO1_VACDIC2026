# Diccionario de datos de Fase 2

Documento del issue **#16 (`RBT-M3-01`)**. Describe las entradas del pipeline, sus tipos, llaves y columnas opcionales, y de qué fuente sale cada análisis. El contrato de ejecución está en [contracts/pipeline.md](../../contracts/pipeline.md) y las reglas de calidad en [reglas-calidad.md](reglas-calidad.md).

## 1. Dos fuentes con propósitos distintos

| Fuente | Qué contiene | Para qué se usa | Cómo se registra el origen |
| --- | --- | --- | --- |
| **PostgreSQL Farmacia** (esquema `farmacia`, paquete `base_datos_robotin_Calificación`) | Las 14 tablas del negocio, cargadas por Diego (#7) o en una copia local | **Alimenta el análisis**: quiebres y pronóstico (#23), órdenes por proveedor (#32), reglas de asociación (#18) y abandono (#19) | `origen.postgres` en `run.json`: host y base **sin usuario ni contraseña**, fecha de la lectura y filas por tabla |
| **CSV de práctica** (carpeta `practica/` del paquete) | Cinco tablas con errores intencionales | **Demuestran la limpieza**: reporte de calidad antes y después y pruebas por regla | `origen.practica` en `run.json`: archivo, SHA-256 y filas leídas |

Los cinco CSV no cubren `inventario`, `abastecimiento`, `promocion`, `evento_sucursal`, `reporte_epidemiologico` ni `laboratorio`. Por eso el análisis de quiebres **siempre** conserva acceso a las tablas completas de PostgreSQL. Si el auxiliar entrega CSV limpios con datos adicionales para la evaluación, el pipeline puede leerlos cambiando `origen.practica.directorio` en la configuración, sin editar código; queda por confirmar con el auxiliar si complementan PostgreSQL o se usan solo para limpieza.

Ningún módulo debe quemar conteos, fechas, nombres ni IDs del paquete de ejemplo.

## 2. CSV de práctica

Encabezados presentes en el paquete revisado. El limpiador valida **nombre, cantidad y orden** de columnas antes de procesar; si el auxiliar publica una actualización, se vuelve a comparar y se actualiza esta tabla en el mismo PR.

### `cliente.csv`

| Columna | Tipo destino | Llave | Obligatoria | Notas |
| --- | --- | --- | :---: | --- |
| `cliente_id` | entero | PK | Sí | Se lee como texto y se convierte de forma controlada. |
| `nombre` | texto | | Sí | PII: nunca se copia al reporte. |
| `genero` | texto de dimensión | | No | Normalizado con la tabla de equivalencias. |
| `fecha_nacimiento` | fecha | | No | Fecha futura o edad mayor a 120 años: nulo y revisión. |
| `correo` | texto | Único | No | PII. Formato inválido: nulo y revisión. Nunca aparece en el reporte. |
| `municipio` | texto de dimensión | | No | Espacios y mayúsculas normalizados. |
| `afiliado_lealtad` | booleano | | Sí | `sí/si/true/1` → `true`; `no/false/0` → `false`. |
| `fecha_registro` | fecha | | Sí | |

### `detalle_venta.csv`

| Columna | Tipo destino | Llave | Obligatoria | Notas |
| --- | --- | --- | :---: | --- |
| `detalle_id` | entero | PK | Sí | |
| `venta_id` | entero | FK → `venta` | Sí | Un detalle sin `venta_id` no se puede vincular y se descarta. |
| `producto_id` | entero | FK → `producto` | Sí | |
| `cantidad` | entero | | Sí | Debe ser `> 0`. |
| `precio_unitario` | decimal (10,2) | | Sí | Debe ser `>= 0`. Se lee como texto para no perder decimales. |
| `descuento` | decimal (5,2) | | Sí | Porcentaje en el rango `0–100`. |

### `producto.csv`

| Columna | Tipo destino | Llave | Obligatoria | Notas |
| --- | --- | --- | :---: | --- |
| `producto_id` | entero | PK | Sí | |
| `nombre` | texto | | Sí | Las equivalencias de nombre se aplican solo con una tabla explícita. |
| `principio_activo` | texto | | Sí | |
| `laboratorio` | texto | | Sí | En PostgreSQL es `laboratorio_id`; el CSV trae el nombre. |
| `presentacion` | texto | | Sí | Dos presentaciones distintas pueden ser productos válidos. |
| `categoria` | texto de dimensión | | Sí | |
| `precio_venta` | decimal (10,2) | | Sí | Debe ser `> 0`. |
| `costo` | decimal (10,2) | | Sí | Debe ser `>= 0`. Costo mayor que precio se reporta y se conserva. |
| `requiere_receta` | booleano | | Sí | |

### `sucursal.csv`

| Columna | Tipo destino | Llave | Obligatoria | Notas |
| --- | --- | --- | :---: | --- |
| `sucursal_id` | entero | PK | Sí | |
| `nombre` | texto | Único | Sí | |
| `region` | texto de dimensión | | Sí | |
| `fecha_apertura` | fecha | | Sí | |
| `estado` | texto de dimensión | | Sí | Dominio `abierta` o `cerrada`. |

### `venta.csv`

| Columna | Tipo destino | Llave | Obligatoria | Notas |
| --- | --- | --- | :---: | --- |
| `venta_id` | entero | PK | Sí | |
| `fecha` | timestamp | | Sí | Se interpreta en `America/Guatemala`. |
| `sucursal_id` | entero | FK → `sucursal` | Sí | |
| `cliente_id` | entero | FK → `cliente` | **No** | Vacío = venta sin cliente identificado. Es válida y se conserva vacía. |
| `total` | decimal (12,2) | | Sí | Debe ser `>= 0`. Diferencias con la suma del detalle se reportan, no se corrigen. |

## 3. Tablas de PostgreSQL que usa el análisis

Tablas del esquema `farmacia` según [contracts/farmacia.md](../../contracts/farmacia.md). El pipeline las lee con una conexión de solo lectura configurada por variable de entorno.

| Tabla | Llave | Columnas | Módulos que la usan |
| --- | --- | --- | --- |
| `venta` | `venta_id` | `fecha`, `sucursal_id`, `cliente_id` (nulo permitido), `total` | Pronóstico, abandono, reglas |
| `detalle_venta` | `detalle_id` | `venta_id`, `producto_id`, `cantidad`, `precio_unitario`, `descuento` | Pronóstico, reglas (canastas por `venta_id`), abandono |
| `producto` | `producto_id` | `nombre`, `principio_activo`, `laboratorio_id`, `presentacion`, `categoria`, `precio_venta`, `costo`, `requiere_receta` | Todos |
| `laboratorio` | `laboratorio_id` | `nombre`, `tipo` | Órdenes por proveedor |
| `sucursal` | `sucursal_id` | `nombre`, `region`, `fecha_apertura`, `estado` | Todos |
| `cliente` | `cliente_id` | `genero`, `fecha_nacimiento`, `municipio`, `afiliado_lealtad`, `fecha_registro` (`nombre` y `correo` no se usan) | Abandono |
| `inventario` | `inventario_id` | `producto_id`, `sucursal_id`, `fecha`, `existencias` (fotos históricas) | Quiebres, compras |
| `abastecimiento` | `abastecimiento_id` | `laboratorio_id`, `producto_id`, `sucursal_id`, `fecha_pedido`, `fecha_entrega`, `cantidad_pedida`, `cantidad_entregada`, `estado` | Quiebres, compras |
| `promocion` | `promocion_id` | `producto_id` o `categoria`, `sucursal_id` (nulos permitidos), `fecha_inicio`, `fecha_fin`, `descuento_pct` | Quiebres, decisiones de precio |
| `evento_sucursal` | `evento_id` | `sucursal_id`, `tipo`, `fecha_inicio`, `fecha_fin`, `descripcion` | Quiebres |
| `reporte_epidemiologico` | `reporte_id` | `region`, `semana_inicio`, `casos_ira` | Quiebres |

`usuario_app`, `enfermedad` y `producto_enfermedad` no entran al pipeline.
