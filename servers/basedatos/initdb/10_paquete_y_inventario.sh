#!/bin/sh
# Primer arranque del volumen de Farmacia:
#   1. Ejecuta 01_esquema.sql y 02_datos_ejemplo.sql del paquete montado en /paquete.
#   2. Aplica la vista mínima de inventario vigente y el rol robotin_farmaceutico.
#   3. Ejecuta 03_verificar.sql si existe en el paquete.
# Las contraseñas provienen exclusivamente de variables de entorno.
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

echo "Aplicando inventario_minimo.sql (vista vigente y rol robotin_farmaceutico)..."
$PSQL -v farmaceutico_password="$FARMACIA_FARMACEUTICO_PASSWORD" -f /robotin/inventario_minimo.sql

if [ -f /paquete/03_verificar.sql ]; then
    echo "Ejecutando 03_verificar.sql..."
    $PSQL -f /paquete/03_verificar.sql
fi
