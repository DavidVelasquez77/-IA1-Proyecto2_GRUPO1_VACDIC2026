# QA · Segunda instancia limpia de Farmacia y `roles.sql` (`#25` · `RBT-M5-02`)

**Fecha:** 22 de diciembre de 2026  
**Paquete verificado:** `base_datos_robotin_Calificación` (copia versionada en [`db/farmacia/paquete/`](../../db/farmacia/paquete/), sin diferencias respecto al paquete aprobado)  
**Instancia primaria preservada:** `basedatos-farmacia-1` (`100.93.229.44:5433->5432/tcp`)  
**Evidencia JSON:** [`evidencias/segunda-instancia-carga.json`](evidencias/segunda-instancia-carga.json)

---

## 1. Comandos reproducibles (sin destruir la instancia primaria)

```bash
# 1. Crear volumen y contenedor independiente de PostgreSQL 16 en puerto 5435
docker volume create farmacia_qa2_datos
docker run -d --name farmacia-qa2 \
  -e POSTGRES_DB=farmacia \
  -e POSTGRES_USER=postgres \
  -e POSTGRES_PASSWORD="$QA_ADMIN_PASSWORD" \
  -p 127.0.0.1:5435:5432 \
  -v farmacia_qa2_datos:/var/lib/postgresql/data \
  postgres:16

# 2. Cargar esquema y datos base (mismo orden oficial del auxiliar)
docker exec -i -e PGPASSWORD="$QA_ADMIN_PASSWORD" farmacia-qa2 \
  psql -v ON_ERROR_STOP=1 -h 127.0.0.1 -U postgres -d farmacia < db/farmacia/paquete/01_esquema.sql
docker exec -i -e PGPASSWORD="$QA_ADMIN_PASSWORD" farmacia-qa2 \
  psql -v ON_ERROR_STOP=1 -h 127.0.0.1 -U postgres -d farmacia < db/farmacia/paquete/02_datos_ejemplo.sql

# 3. Aplicar y verificar idempotencia de db/roles.sql (claves solo por variables)
docker exec -i -e PGPASSWORD="$QA_ADMIN_PASSWORD" farmacia-qa2 \
  psql -v ON_ERROR_STOP=1 -h 127.0.0.1 -U postgres -d farmacia \
  -v cliente_password="$QA_CLIENTE_PASSWORD" \
  -v farmaceutico_password="$QA_FARMACEUTICO_PASSWORD" \
  -v gerente_password="$QA_GERENTE_PASSWORD" \
  -v auth_password="$QA_AUTH_PASSWORD" < db/roles.sql

# 4. Ejecutar verificación oficial (espera 10/10 OK)
docker exec -i -e PGPASSWORD="$QA_ADMIN_PASSWORD" farmacia-qa2 \
  psql -v ON_ERROR_STOP=1 -h 127.0.0.1 -U postgres -d farmacia < db/farmacia/paquete/03_verificar.sql
```

*(Para limpiar al terminar QA: `docker rm -f farmacia-qa2 && docker volume rm farmacia_qa2_datos`.)*

---

## 2. Resultado de carga y paridad de esquema

* **`03_verificar.sql`:** **10/10 `OK`** (`6,100` ventas, `8,862` líneas de detalle, `120` clientes, `19` productos, `12` enfermedades, `cliente 15 = Peter Parker`, `cliente 27 = Victor von Doom`, `acentos = Ácido acetilsalicílico`, `5` cuentas con login válido, `0` con contraseña incorrecta).
* **Idempotencia de `db/roles.sql`:** reaplicado una segunda vez sin errores ni pérdida de datos.
* **Paridad contra instancia primaria (`basedatos-farmacia-1`):** `30` objetos (tablas y vistas) en esquema `farmacia` con firma SHA-256 idéntica (`8b629cbe71a1...`); **0 diferencias de esquema**.
* **Tiempo medido:** **`4.01 s`** totales desde volumen vacío hasta `03_verificar.sql` + doble aplicación de `db/roles.sql`.
