"""Regenera el notebook didáctico sin resultados ni credenciales locales."""
from pathlib import Path

import nbformat as nb

ROOT = Path(__file__).resolve().parents[1]
n = nb.v4.new_notebook(metadata={"kernelspec": {
    "display_name": "Robotín Fase 2", "language": "python", "name": "robotin-fase2",
}})


def markdown(text):
    n.cells.append(nb.v4.new_markdown_cell(text))


def code(text):
    n.cells.append(nb.v4.new_code_cell(text))


markdown("""# Módulo 10 · Quiebres, pronóstico y decisiones

Demostración reproducible con una Farmacia **completamente sintética**.
Las ventas, promociones, inventario, eventos y epidemiología de este ejemplo
se generan para enseñar el método. No son datos del tutor ni resultados de
producción. El notebook usa las funciones del pipeline y funciona sin claves.

Para evaluar la base del tutor, ejecuta el pipeline con la conexión autorizada
y revisa sus reportes. Al final hay un bloque opcional para abrir esa corrida.""")
code('''from pathlib import Path
from dataclasses import replace
import os
import sys
import pandas as pd
import matplotlib.pyplot as plt

cwd = Path.cwd().resolve()
ROOT = next((p for p in (cwd, *cwd.parents) if (p / "fase2/pronostico").is_dir()), None)
assert ROOT is not None, "Abre el notebook desde el repositorio"
sys.path.insert(0, str(ROOT))

from fase2.pronostico.config import load_config
from fase2.pronostico.escenario import tablas_demo
from fase2.pronostico.data import build_panel
from fase2.pronostico.modeling import break_table, compare_models, forecast_current
from fase2.pronostico.purchases import build_purchase_output
from fase2.pronostico.decisions import build_decisions

base = load_config(ROOT / "fase2/config.integrado.example.yaml")
tablas, inicio = tablas_demo(base.cutoff)
cfg = replace(base, coverage_start=inicio, coverage_end=base.cutoff,
              sales_complete=True, inventory_available_asof_verified=True,
              models=("ingenuo", "ridge", "bosque_aleatorio"), selected_model="auto",
              forest_trees=12, folds=2, min_history=8, history_window=16,
              break_min_history=6, min_sigma_errors=2, signals_path=None)
print("Escenario 100% sintético ·", inicio, "a", cfg.cutoff)
display(pd.DataFrame([{"tabla": k, "filas": len(v)} for k, v in tablas.items()]))''')
markdown("""## 1. Uniones y detección

Se agregan las líneas de venta por producto, sucursal y semana. La auditoría
permite comprobar que las uniones no multiplicaron las filas. Cada alerta
compara las unidades con una mediana histórica y registra evidencia de la
promoción, el evento o el reporte epidemiológico correspondiente.""")
code('''panel, joins, calidad = build_panel(cfg, tablas)
alertas = break_table(panel, tablas, cfg)
display(pd.DataFrame(joins)[["join", "filas_antes", "filas_despues", "no_match"]])
display(alertas.groupby("tipo_quiebre").size().rename("alertas").to_frame())
display(alertas[alertas.tipo_quiebre != "sin_causa_confirmada"]
        [["producto_id", "sucursal_id", "semana_inicio", "delta_unidades",
          "delta_importe_neto", "tipo_quiebre", "evidencia_causal"]].head(8))''')
code('''serie = panel[(panel.producto_id == 1) & (panel.sucursal_id == 1)].sort_values("week_start")
fig, ax = plt.subplots(figsize=(9, 3))
ax.plot(pd.to_datetime(serie.week_start), serie.units, label="Unidades semanales")
ax.set_title("Serie sintética · analgésico / Norte")
ax.legend()
fig.tight_layout()
plt.show()''')
markdown("""## 2. Comparación temporal

Se entrena con semanas anteriores al corte y se compara con la media ingenua.
El conjunto común mantiene las mismas observaciones para todos los modelos.
Este ejemplo rápido compara Ridge y bosque. La ejecución completa del pipeline
también evalúa SARIMA cuando hay evidencia estacional suficiente.""")
code('''metricas, backtest, cortes, elegido, cobertura = compare_models(panel, cfg)
globales = metricas[(metricas.subconjunto == "interseccion_seleccion") & (metricas.horizonte == 0)]
display(globales[["modelo", "n", "mae", "rmse", "mejora_vs_ingenuo_pct"]].round(3))
print("Modelo elegido", elegido, "· cortes", cortes)
assert globales.n.nunique() == 1 and globales.n.iloc[0] > 0''')
markdown("""## 3. Horizonte y compras

El inventario y los parámetros de servicio son supuestos de este escenario.
El stock de seguridad se calcula con errores históricos a un paso. Las
cantidades ilustran la fórmula y no autorizan órdenes reales.""")
code('''importancia = []
pronostico = forecast_current(panel, cfg, elegido, importancia)
compras, auditoria = build_purchase_output(panel, tablas["inventario"], pronostico, backtest, elegido, cfg)
assert compras.groupby(["producto_id", "sucursal_id"]).size().eq(4).all()
display(auditoria[["producto_id", "sucursal_id", "existencias_al_corte",
                   "stock_seguridad_unidades", "cantidad_sugerida_total_4_semanas", "estado"]])
display(pronostico.head(8))''')
markdown("""## 4. Decisiones y defensa

Las propuestas se vinculan al horizonte previsto. La importancia de variables
describe el ajuste y no prueba causalidad. Las decisiones deben revisarse con
los datos reales, incluida la disponibilidad de inventario.""")
code('''decisiones = build_decisions(panel, tablas["promocion"], cfg.cutoff, pronostico, elegido)
display(decisiones[["decision_id", "accion", "evidencia", "evidencia_pronostico"]])
if importancia:
    variables = pd.DataFrame(importancia)
    display(variables.sort_values("importancia_relativa", ascending=False).head(8))''')
markdown("""## 5. Revisar una corrida autorizada

Si ya ejecutaste el pipeline sobre la base del tutor, define
`ROBOTIN_MOD10_RUN_DIR` con la carpeta de esa corrida antes de abrir Jupyter.
Este bloque solo lee sus resultados. Sin esa variable se omite la lectura.
No pegues contraseñas en el notebook.""")
code('''ruta = os.environ.get("ROBOTIN_MOD10_RUN_DIR")
if ruta:
    carpeta = Path(ruta) / "pronostico"
    resultados = pd.read_csv(carpeta / "metricas_pronostico.csv")
    display(resultados[(resultados.subconjunto == "interseccion_seleccion") &
                       (resultados.horizonte == 0)][["modelo", "n", "mae", "rmse", "mejora_vs_ingenuo_pct"]])
else:
    print("Sin corrida externa configurada. Se mostraron únicamente datos sintéticos.")''')

destination = ROOT / "fase2/notebooks/modulo10_reproducible.ipynb"
nb.validate(n)
nb.write(n, destination)
print(destination)
