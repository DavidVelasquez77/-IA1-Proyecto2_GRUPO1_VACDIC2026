# Contrato del pipeline de Fase 2

Contrato del issue **#16 (`RBT-M3-01`)**. Lo implementan **#21 (`RBT-M4-01`)**, con el runner y las etapas simuladas, y **#22 (`RBT-M4-07`)**, con la limpieza y la integración real. Lo consumen David (#23, #33), Gahel (#18, #32) y Diego (#19, #20).

## 1. Fuentes

* **PostgreSQL alimenta el análisis.** Los módulos de pronóstico, compras, reglas y abandono leen las tablas completas de `farmacia`.
* **Los CSV de práctica demuestran la limpieza.** El reporte de calidad antes y después se genera con ellos.
* El reporte de cada corrida conserva el origen de los datos sin secretos: tipo de fuente, host, base, archivos y huellas SHA-256.

El detalle de columnas, tipos y llaves está en [fase2/docs/diccionario-datos.md](../fase2/docs/diccionario-datos.md).
