#!/bin/sh
# Primer arranque del volumen de Farmacia (issue #8):
#   1. Ejecuta 01_esquema.sql y 02_datos_ejemplo.sql del paquete montado en /paquete.
#   2. Aplica db/roles.sql con las 4 contraseñas tomadas exclusivamente del entorno.
#   3. Ejecuta 03_verificar.sql si existe en el paquete.
set -eu

PSQL="psql -v ON_ERROR_STOP=1 --username $POSTGRES_USER --dbname $POSTGRES_DB"

for script in /paquete/01_esquema.sql /paquete/02_datos_ejemplo.sql; do
    if [ ! -f "$script" ]; then
        echo "Error: no existe $script en el paquete montado." >&2
        exit 1
    fi
    echo "Aplicando $(basename "$script")..."
    $PSQL -f "$script"
done

echo "Aplicando db/roles.sql (4 roles y vistas de solo lectura)..."
$PSQL \
    -v cliente_password="$FARMACIA_CLIENTE_PASSWORD" \
    -v farmaceutico_password="$FARMACIA_FARMACEUTICO_PASSWORD" \
    -v gerente_password="$FARMACIA_GERENTE_PASSWORD" \
    -v auth_password="$FARMACIA_AUTH_PASSWORD" \
    -f /robotin/roles.sql

if [ -f /paquete/03_verificar.sql ]; then
    echo "Ejecutando 03_verificar.sql..."
    $PSQL -f /paquete/03_verificar.sql
fi
