#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

LOCAL_VENV=""
if [[ -n "${LOCALAPPDATA:-}" ]] && command -v cygpath >/dev/null 2>&1; then
  LOCAL_VENV="$(cygpath -u "$LOCALAPPDATA")/Robotin/issue23-venv/Scripts/python.exe"
fi

if [[ -n "${ROBOTIN_PYTHON:-}" ]]; then
  PYTHON="$ROBOTIN_PYTHON"
elif [[ -x .venv/Scripts/python.exe ]]; then
  PYTHON=".venv/Scripts/python.exe"
elif [[ -x .venv/bin/python ]]; then
  PYTHON=".venv/bin/python"
elif [[ -n "$LOCAL_VENV" && -x "$LOCAL_VENV" ]]; then
  PYTHON="$LOCAL_VENV"
elif command -v python >/dev/null 2>&1; then
  PYTHON=python
else
  PYTHON=python3
fi

if ! "$PYTHON" -c 'import yaml, psycopg, pandas, sklearn, mlxtend, statsmodels, skl2onnx, onnxruntime' >/dev/null 2>&1; then
  echo "Faltan dependencias de Fase 2 en $PYTHON. Activa .venv o instala con: python -m pip install -r requirements-abandono.txt" >&2
  exit 2
fi

if [[ -z "${FASE2_DATABASE_URL:-}" && "${1:-}" != "--help" && "${1:-}" != "-h" ]]; then
  if [[ ! -t 0 ]]; then
    echo "Define FASE2_DATABASE_URL para ejecutar sin terminal interactiva." >&2
    exit 2
  fi
  IFS= read -r -p "Host de PostgreSQL: " ROBOTIN_PG_HOST
  IFS= read -r -p "Puerto [5433]: " ROBOTIN_PG_PORT
  IFS= read -r -p "Base [farmacia]: " ROBOTIN_PG_DATABASE
  IFS= read -r -p "Usuario de lectura [robotin_gerente]: " ROBOTIN_PG_USER
  IFS= read -r -s -p "Contraseña PostgreSQL: " ROBOTIN_PG_PASSWORD
  printf '\n' >&2
  export ROBOTIN_PG_HOST ROBOTIN_PG_PORT ROBOTIN_PG_DATABASE ROBOTIN_PG_USER ROBOTIN_PG_PASSWORD
fi

exec "$PYTHON" scripts/reproducir_fase2.py "$@"
