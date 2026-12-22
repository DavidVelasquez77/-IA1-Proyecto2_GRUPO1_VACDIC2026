#!/usr/bin/env bash
# Activación validada y rollback de paquetes versionados de Fase 2 en Marketing (#20).
# Conserva siempre intacta la versión anterior hasta que la nueva pase validación y /healthz.
#
# Uso:
#   bash servers/marketing/scripts/activar-paquete.sh \
#     --paquete fase2/docs/evidencias/corrida-pc2/paquete/models \
#     [--dest servers/marketing/models-activos] \
#     [--env-file servers/marketing/.env] \
#     [--restart]
#
# Reversión:
#   bash servers/marketing/scripts/activar-paquete.sh --rollback \
#     [--dest servers/marketing/models-activos] \
#     [--env-file servers/marketing/.env] \
#     [--restart]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MKT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REPO_ROOT="$(cd "$MKT_DIR/../.." && pwd)"

PAQUETE=""
DEST="$MKT_DIR/models-activos"
ENV_FILE="$MKT_DIR/.env"
RESTART=false
ROLLBACK=false
HEALTH_URL="http://127.0.0.1:8003/healthz"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --paquete) PAQUETE="$2"; shift 2 ;;
    --dest) DEST="$2"; shift 2 ;;
    --env-file) ENV_FILE="$2"; shift 2 ;;
    --health-url) HEALTH_URL="$2"; shift 2 ;;
    --restart) RESTART=true; shift ;;
    --rollback) ROLLBACK=true; shift ;;
    *) echo "[activar-paquete] Argumento desconocido: $1" >&2; exit 2 ;;
  esac
done

DEST="$(python3 -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "$DEST")"
ENV_FILE="$(python3 -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "$ENV_FILE")"
RELEASES_DIR="$DEST/releases"
ACTIVE_FILE="$DEST/active_run_id"
PREV_FILE="$DEST/previous_run_id"
PREV_ENV_BACKUP="$DEST/.env.prev"
mkdir -p "$RELEASES_DIR"

update_env_var() {
  local file="$1" key="$2" val="$3"
  python3 - "$file" "$key" "$val" <<'PY'
import pathlib, sys
p = pathlib.Path(sys.argv[1])
key, val = sys.argv[2], sys.argv[3]
lines = p.read_text(encoding="utf-8").splitlines() if p.is_file() else []
out, seen = [], False
for line in lines:
    s = line.strip()
    if s and not s.startswith("#") and "=" in s and s.split("=", 1)[0].strip() == key:
        out.append(f"{key}={val}")
        seen = True
    else:
        out.append(line)
if not seen:
    out.append(f"{key}={val}")
p.write_text("\n".join(out) + "\n", encoding="utf-8")
PY
}

restart_marketing() {
  echo "[activar-paquete] Recreando únicamente marketing-mcp..."
  docker compose -f "$MKT_DIR/compose.yaml" --env-file "$ENV_FILE" up -d --no-deps --force-recreate --wait marketing-mcp
}

wait_health_matches() {
  local expected_run="$1"
  local attempt
  for attempt in $(seq 1 15); do
    if body="$(curl -fsS --max-time 3 "$HEALTH_URL" 2>/dev/null)"; then
      if python3 - "$body" "$expected_run" <<'PY'
import json, sys
data = json.loads(sys.argv[1])
art = data.get("artifacts", {})
ok = (
    art.get("abandono_ready") is True
    and art.get("reglas_ready") is True
    and art.get("manifest_run_id") == sys.argv[2]
    and art.get("abandono_run_id") == sys.argv[2]
    and art.get("reglas_run_id") == sys.argv[2]
)
raise SystemExit(0 if ok else 1)
PY
      then
        echo "[activar-paquete] /healthz confirmó corrida activa '$expected_run'."
        return 0
      fi
    fi
    sleep 1
  done
  return 1
}

if [[ "$ROLLBACK" == true ]]; then
  if [[ ! -f "$PREV_ENV_BACKUP" ]]; then
    echo "[activar-paquete] ERROR: no existe respaldo previo ($PREV_ENV_BACKUP)." >&2
    exit 1
  fi
  echo "[activar-paquete] Revirtiendo $ENV_FILE desde respaldo previo..."
  cp "$PREV_ENV_BACKUP" "$ENV_FILE"
  if [[ -f "$PREV_FILE" ]]; then
    cp "$PREV_FILE" "$ACTIVE_FILE"
  else
    rm -f "$ACTIVE_FILE"
  fi
  if [[ "$RESTART" == true ]]; then
    restart_marketing
    curl -fsS --max-time 5 "$HEALTH_URL" && echo ""
  fi
  echo "[activar-paquete] Rollback completado."
  exit 0
fi

if [[ -z "$PAQUETE" ]]; then
  echo "[activar-paquete] ERROR: especifica --paquete <ruta/a/models> o --rollback." >&2
  exit 2
fi
if [[ ! -f "$MKT_DIR/dist/validatePackage.js" ]]; then
  echo "[activar-paquete] Compilando servers/marketing..."
  (cd "$MKT_DIR" && npm run build)
fi

PAQUETE_ABS="$(python3 -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "$PAQUETE")"
echo "[activar-paquete] Validando paquete candidato: $PAQUETE_ABS"
VAL_JSON="$(node "$MKT_DIR/dist/validatePackage.js" "$PAQUETE_ABS")"
echo "$VAL_JSON"

RUN_ID="$(python3 -c 'import json,sys; d=json.loads(sys.argv[1]); assert d["valid"]; print(d["run_id"])' "$VAL_JSON")"
FECHA_CORTE="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["fecha_corte"])' "$VAL_JSON")"

TARGET_DIR="$RELEASES_DIR/$RUN_ID/models"
if [[ -d "$TARGET_DIR" ]]; then
  echo "[activar-paquete] La carpeta de versión $RUN_ID ya existe; copiando sobre staging temporal y reemplazando atómicamente."
  TMP_DIR="$RELEASES_DIR/.staging-$RUN_ID-$$"
  rm -rf "$TMP_DIR"
  mkdir -p "$TMP_DIR"
  cp -a "$PAQUETE_ABS/." "$TMP_DIR/"
  rm -rf "$TARGET_DIR"
  mv "$TMP_DIR" "$TARGET_DIR"
else
  mkdir -p "$TARGET_DIR"
  cp -a "$PAQUETE_ABS/." "$TARGET_DIR/"
fi

# Revalidar la copia final antes de tocar configuración o contenedor
node "$MKT_DIR/dist/validatePackage.js" "$TARGET_DIR" >/dev/null

# Respaldar configuración y run_id vigente antes de cambiar
if [[ -f "$ENV_FILE" ]]; then
  cp "$ENV_FILE" "$PREV_ENV_BACKUP"
fi
if [[ -f "$ACTIVE_FILE" ]]; then
  cp "$ACTIVE_FILE" "$PREV_FILE"
fi

# Guardar ruta relativa al directorio servers/marketing si está dentro; si no, absoluta
MOUNT_VAL="$(python3 -c 'import os,sys; mkt,tgt=sys.argv[1],sys.argv[2]; rel=os.path.relpath(tgt, mkt); print(("./"+rel) if not rel.startswith("..") else tgt)' "$MKT_DIR" "$TARGET_DIR")"
update_env_var "$ENV_FILE" "MARKETING_MODELS_DIR_HOST" "$MOUNT_VAL"
update_env_var "$ENV_FILE" "MARKETING_REQUIRE_RUN_MATCH" "true"
echo "$RUN_ID" > "$ACTIVE_FILE"

echo "[activar-paquete] Paquete validado y montado: run_id=$RUN_ID fecha_corte=$FECHA_CORTE path=$MOUNT_VAL"

if [[ "$RESTART" == true ]]; then
  restart_marketing
  if ! wait_health_matches "$RUN_ID"; then
    echo "[activar-paquete] ERROR: /healthz no confirmó '$RUN_ID'. Ejecutando rollback automático..." >&2
    if [[ -f "$PREV_ENV_BACKUP" ]]; then
      cp "$PREV_ENV_BACKUP" "$ENV_FILE"
      restart_marketing || true
    fi
    exit 1
  fi
fi
