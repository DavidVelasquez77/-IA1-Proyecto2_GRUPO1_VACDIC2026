"""Genera y opcionalmente ejecuta el notebook sintético del módulo 11."""

import argparse
from pathlib import Path

import nbformat as nb
from nbclient import NotebookClient

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "fase2/notebooks/modulo11_reproducible.ipynb"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ejecutar", action="store_true")
    args = parser.parse_args()
    notebook = nb.v4.new_notebook(
        metadata={"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
        cells=[
            nb.v4.new_markdown_cell(
                "# Módulo 11 · Abandono de clientes\n\n"
                "Demostración reproducible con datos sintéticos. Las variables usan el pasado, "
                "la etiqueta usa los 60 días siguientes y los cortes de prueba permanecen separados. "
                "La corrida de calificación se ejecuta con la conexión autorizada del tutor."
            ),
            nb.v4.new_code_cell(
                "from pathlib import Path\n"
                "import sys, tempfile, json\n"
                "ROOT = next(p for p in [Path.cwd(), *Path.cwd().parents] if (p / 'fase2/abandono/config.example.yaml').is_file())\n"
                "sys.path.insert(0, str(ROOT))\n"
                "import pandas as pd\n"
                "from IPython.display import display\n"
                "from fase2.abandono.demo import write_demo_csvs\n"
                "from fase2.abandono.config import load_config\n"
                "from fase2.abandono.data import read_tables, build_temporal_splits\n"
                "from fase2.abandono.__main__ import run\n"
                "work = Path(tempfile.mkdtemp(prefix='robotin-modulo11-'))\n"
                "csv_dir = write_demo_csvs(work / 'csv')\n"
                "config = load_config(ROOT / 'fase2/abandono/config.example.yaml', overrides={\n"
                "    'csv_dir': str(csv_dir), 'salida': str(work / 'modelo'),\n"
                "    'reports_dir': str(work / 'reporte'), 'es_fixture': True,\n"
                "    'run_id': 'demo-modulo11', 'version_modelo': 'demo-modulo11-v1',\n"
                "})\n"
                "print('Corte:', config.cutoff, '| horizonte:', config.horizon_days, 'días')"
            ),
            nb.v4.new_code_cell(
                "splits = build_temporal_splits(read_tables(config), config)\n"
                "display(pd.DataFrame(splits.cutoff_summary))"
            ),
            nb.v4.new_code_cell(
                "resultado = run(config)\n"
                "metricas = resultado['metrics']\n"
                "display(pd.DataFrame(metricas['comparacion_modelos']))\n"
                "print('Modelo:', metricas['clasificador'], '| umbral:', metricas['umbral'])\n"
                "print('Matriz de confusión:', metricas['matriz_confusion'])"
            ),
            nb.v4.new_code_cell(
                "display(pd.read_csv(work / 'reporte/tabla_costos_validacion.csv'))\n"
                "display(pd.DataFrame(metricas['features'])[['nombre', 'importancia_global']].sort_values('importancia_global', ascending=False))"
            ),
            nb.v4.new_code_cell(
                "display(pd.DataFrame(resultado['segments']))\n"
                "display(resultado['risk_df'].head(5))\n"
                "print('Paridad sklearn/ONNX:', metricas['paridad_python']['vector_completo']['diff_abs'])\n"
                "print('Artefactos:', [p.name for p in (work / 'modelo').iterdir()])"
            ),
        ],
    )
    if args.ejecutar:
        notebook = NotebookClient(
            notebook, timeout=300, kernel_name="python3",
            resources={"metadata": {"path": str(ROOT)}},
        ).execute()
    nb.write(notebook, TARGET)
    print(TARGET)


if __name__ == "__main__":
    main()
