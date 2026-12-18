#!/bin/sh
# Primer arranque del volumen: scripts de citas/ del paquete, después db/citas.sql
# y la clave del usuario de aplicación tomada del entorno (nunca del repositorio).
set -eu
PSQL="psql -v ON_ERROR_STOP=1 --username $POSTGRES_USER --dbname citas"

for script in /paquete/01_esquema.sql /paquete/02_datos_ejemplo.sql; do
    echo "Aplicando $(basename "$script")"
    $PSQL -f "$script"
done
$PSQL -f /robotin/citas.sql
$PSQL -v clave="$CITAS_APP_PASSWORD" <<'SQL'
ALTER ROLE robotin_citas PASSWORD :'clave';
GRANT CONNECT ON DATABASE citas TO robotin_citas;
SQL
if [ -f /paquete/03_verificar.sql ]; then
    $PSQL -f /paquete/03_verificar.sql
fi
