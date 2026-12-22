# Corrida final contra la Farmacia de PC2 (#22)

Corrida de `fase2/config.integrado.example.yaml` con las cinco etapas reales contra la Farmacia de Diego (PC2), conectada por Tailscale con el rol de solo lectura `robotin_gerente`. La cadena de conexión no aparece en ningún archivo.

```bash
export FASE2_DATABASE_URL='postgresql://robotin_gerente:<clave>@<host>:5433/farmacia'
python -m fase2.pipeline --config fase2/config.integrado.example.yaml --run-id pc2-final-001
```

| Etapa | Dueño | Estado | Duración |
| --- | --- | --- | ---: |
| limpieza (`db/practica`) | Bruce (#22) | completada | 1.4 s |
| pronóstico con SARIMA | David (#23, #33) | completada | 22.1 s |
| compras | Gahel (#32) | completada | 0.3 s |
| reglas | Gahel (#18, #65) | completada | 2.5 s |
| abandono | Diego (#19) | completada | 7.4 s |

* Código de salida `0` en unos 35 s. `paquete/models/manifest.json`: `run_id` `pc2-final-001`, `fecha_corte` `2026-11-29`, `es_fixture: false`, `abandono-v1.0.0-20261129` y `reglas-v1.0.0`. Ambos artefactos comparten corte y corrida.
* `paquete/` es lo que se entrega a Marketing (#20): `models/` con el ONNX, las reglas y sus métricas; `reportes/` con limpieza, pronóstico e `indice.json`.
* Compras evaluó 76 series y no generó órdenes: la configuración es conservadora (`inventario_disponibilidad_verificada: false`), así que el pronóstico no usa fotos de inventario y cada serie queda en `sin_correspondencia.csv` con el motivo `no hay foto de inventario fechada disponible al corte`. Para cantidades sugeridas hay que verificar la disponibilidad del inventario y habilitar ese supuesto.
* Los CSV limpios, la cuarentena y el detalle de clientes en riesgo no se versionan.
