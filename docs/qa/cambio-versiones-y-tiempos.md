# QA · Cambio real de versión/corte y cronometraje (`#25` · `RBT-M5-02`)

**Fecha:** 22 de diciembre de 2026  
**Evidencia JSON completa:** [`evidencias/cambio-modelos-y-tiempos.json`](evidencias/cambio-modelos-y-tiempos.json)

---

## 1. Comparación de dos corridas reales distintas (sin artefactos obsoletos)

Se ejecutó `python -m fase2.pipeline` con las **5 etapas reales** (`limpieza`, `pronostico` con SARIMA, `compras`, `reglas` con `vw_producto_costo`, `abandono` ONNX) contra la segunda instancia limpia **`farmacia-qa2` (`127.0.0.1:5435`)** con una fecha de corte distinta (**`2026-11-22`**), se activó en Marketing (`:8003/mcp`), se contrastó la paridad Python–TypeScript y finalmente se revirtió a `pc2-final-002` (`2026-11-29`).

| Campo | Versión 1 (`pc2-final-002`) | Versión 2 (`qa25-segunda-instancia-001`) | Retorno (`--rollback`) |
| --- | --- | --- | --- |
| `manifest_run_id` | `pc2-final-002` | `qa25-segunda-instancia-001` | `pc2-final-002` |
| `fecha_corte` | `2026-11-29` | `2026-11-22` | `2026-11-29` |
| `version_modelo` | `abandono-v1.0.0-20261129` | `abandono-v1.0.0-20261122` | `abandono-v1.0.0-20261129` |
| `sha256_verified` | `true` | `true` | `true` |
| `riesgo_abandono(1)` | `0.180487` (`en_riesgo=false`) | `0.154444` (`en_riesgo=false`) | `0.180487` (`en_riesgo=false`) |
| `riesgo_abandono(23)` | `0.993750` (`en_riesgo=true`) | `0.993750` (`en_riesgo=true`) | `0.993750` (`en_riesgo=true`) |
| `productos_relacionados("Multiversina")` | `["Suero oral"]`, corte `2026-11-29` | `["Suero oral"]`, corte `2026-11-22` | `["Suero oral"]`, corte `2026-11-29` |

**Paridad Python ONNX vs Marketing vivo (`2026-11-22`):**
* Cliente `23`: Python `0.993750` vs Marketing `0.993750` (`diff = 3.934e-7 <= 1e-5`).
* Cliente `1`: Python `0.154444` vs Marketing `0.154444` (`diff = 4.380e-7 <= 1e-5`).

---

## 2. Cronometraje de preparación completa (meta de calificación en vivo: ≤ 20 min)

| Paso | Tiempo medido |
| --- | ---: |
| 1. Carga limpia de PostgreSQL + `01_esquema.sql` + `02_datos_ejemplo.sql` + `db/roles.sql` (×2) + `03_verificar.sql` | **`4.01 s`** |
| 2. Corrida completa de las 5 etapas reales (`fase2.pipeline`) contra la nueva instancia | **`53.72 s`** |
| 3. Validación SHA-256/ONNX + montaje + reinicio de `marketing-mcp` + verificación `/healthz` | **`7.01 s`** |
| **Total de preparación desde cero** | **`64.74 s` (`1.08 min`)** |
| Reversión completa (`activar-paquete.sh --rollback --restart`) | **`6.23 s`** |

El equipo dispone de un margen amplio (~18.9 minutos) frente al límite de 20 minutos de la calificación en vivo.

> **Nota de coordinación para PC4 (`daito`):** en la verificación de `#25`, el puerto `daito:8501` no respondió al intento TCP; las consultas equivalentes quedaron comprobadas contra `:8003/mcp` y las capturas GUI de Robotín se encuentran en [`docs/evidencias/robotin-ui/`](../evidencias/robotin-ui/).
