"""Genera y opcionalmente ejecuta el notebook reproducible del módulo 12."""

import argparse
from pathlib import Path

import nbformat as nb
from nbclient import NotebookClient

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "fase2/notebooks/modulo12_reproducible.ipynb"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ejecutar", action="store_true")
    args = parser.parse_args()
    notebook = nb.v4.new_notebook(
        metadata={"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
        cells=[
            nb.v4.new_markdown_cell(
                "# Módulo 12 · Reglas de asociación\n\n"
                "Demostración reproducible sobre el SQL de ejemplo. Las canastas son tickets de productos distintos. "
                "Se reserva el último periodo para evaluar y después se reajustan las reglas hasta el corte. "
                "Para datos nuevos del tutor, ejecutar el pipeline integrado con su conexión autorizada."
            ),
            nb.v4.new_code_cell(
                "from pathlib import Path\n"
                "import sys, tempfile\n"
                "ROOT = next(p for p in [Path.cwd(), *Path.cwd().parents] if (p / 'fase2/reglas/config.example.yaml').is_file())\n"
                "sys.path.insert(0, str(ROOT))\n"
                "import pandas as pd\n"
                "from IPython.display import display\n"
                "from fase2.reglas.config import load_config\n"
                "from fase2.reglas.data import read_tables, prepare_baskets, historical_evaluation_split\n"
                "from fase2.reglas.__main__ import run\n"
                "work = Path(tempfile.mkdtemp(prefix='robotin-modulo12-'))\n"
                "config = load_config(ROOT / 'fase2/reglas/config.example.yaml', overrides={\n"
                "    'sql_dump': str(ROOT / 'db/farmacia/paquete/02_datos_ejemplo.sql'),\n"
                "    'salida': str(work / 'modelos'), 'reports_dir': str(work / 'reporte'),\n"
                "    'es_fixture': True, 'run_id': 'demo-modulo12',\n"
                "})\n"
                "print('Corte:', config.cutoff, '| semanas de prueba:', config.eval_weeks)"
            ),
            nb.v4.new_code_cell(
                "prepared = prepare_baskets(read_tables(config), config)\n"
                "train, lines, test, start = historical_evaluation_split(prepared, config)\n"
                "display(pd.DataFrame([{'canastas_publicacion': len(prepared.train_baskets),\n"
                "    'canastas_entrenamiento': len(train), 'canastas_prueba': len(test), 'inicio_prueba': start}]))"
            ),
            nb.v4.new_code_cell(
                "result = run(config)\n"
                "metrics = result['metrics']\n"
                "display(pd.Series(metrics['evaluacion_top_5']).to_frame('valor'))"
            ),
            nb.v4.new_code_cell(
                "display(pd.DataFrame(result['reglas']['reglas']).head(10))\n"
                "display(pd.DataFrame([{k: p[k] for k in ('titulo', 'lift', 'margen_unitario_conjunto_q')}\n"
                "                      for p in result['proposals']]))"
            ),
            nb.v4.new_code_cell(
                "print(metrics['regla_destacada'])\n"
                "print('Reporte HTML generado en:', work.name, '/reporte/reglas_reporte.html')"
            ),
        ],
    )
    if args.ejecutar:
        notebook = NotebookClient(notebook, timeout=300, kernel_name="python3",
                                  resources={"metadata": {"path": str(ROOT)}}).execute()
    nb.write(notebook, TARGET)
    print(TARGET)


if __name__ == "__main__":
    main()
