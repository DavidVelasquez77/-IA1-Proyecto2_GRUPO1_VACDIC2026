"""Ejecuta el notebook de Módulo 10 con un kernel real de Jupyter."""
import argparse
from pathlib import Path

import nbformat
from nbclient import NotebookClient

ROOT = Path(__file__).resolve().parents[1]
NOTEBOOK = ROOT / "fase2/notebooks/modulo10_reproducible.ipynb"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--salida", type=Path, default=ROOT / "salidas/notebooks/modulo10_ejecutado.ipynb")
    args = parser.parse_args()
    output = args.salida.resolve()
    if output == NOTEBOOK.resolve():
        parser.error("La salida debe ser distinta del notebook fuente")
    notebook = nbformat.read(NOTEBOOK, as_version=4)
    client = NotebookClient(notebook, timeout=300, kernel_name="robotin-fase2",
                            resources={"metadata": {"path": str(ROOT)}})
    client.execute()
    output.parent.mkdir(parents=True, exist_ok=True)
    nbformat.write(notebook, output)
    print(f"Notebook ejecutado · {output}")


if __name__ == "__main__":
    main()
