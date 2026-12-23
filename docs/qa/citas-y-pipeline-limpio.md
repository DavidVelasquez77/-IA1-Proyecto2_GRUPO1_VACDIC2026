# QA · Citas y ejecución limpia del pipeline (`#26` · `RBT-M5-03`)

**Fecha:** 23 de diciembre de 2026
**Responsable:** Bruce (`Carbonell-Castillo`)
**Seguridad:** las claves y el secreto JWT de QA se generan al momento en un archivo fuera del repositorio. Ningún token, contraseña ni ruta local aparece en comandos, salidas ni capturas.

| Prueba | Resultado | Evidencia |
| --- | --- | --- |
| Citas desde cero (segunda instancia, sin citas previas) | `03_verificar.sql` 4/4 `OK`, `citas = 0`; arranque en 13.7 s | [`citas-qa-limpio.json`](evidencias/citas-qa-limpio.json) |
| Reserva, cancelación, alcance y traslapes por MCP | **26/26** casos correctos | [`citas-qa-limpio.json`](evidencias/citas-qa-limpio.json) |
| Pruebas automáticas de Citas contra el PostgreSQL de QA | **121** pruebas OK, 0 omitidas | [`citas-pruebas-postgres.txt`](evidencias/citas-pruebas-postgres.txt) |
| MCP Inspector (CLI y GUI) | 7 tools, 2 resources, 1 template y 2 prompts; llamada válida y rechazos | [`inspector-citas-cli.txt`](evidencias/inspector-citas-cli.txt) y capturas |
| Pipeline en ambiente limpio contra otra base | código `0`, cinco etapas reales en **31.4 s**; artefactos iguales a `pc2-final-002` | [`pipeline-limpio.txt`](evidencias/pipeline-limpio.txt), [`pipeline-limpio.json`](evidencias/pipeline-limpio.json) |

---

## 1. Citas desde cero

La instancia de QA es un segundo proyecto de Compose con volumen propio y otros puertos, así que la Citas de PC3 (`:5434` y `:8005`) sigue funcionando. Solo cambia la configuración: `compose.yaml` acepta `CITAS_DB_PORT` y `CITAS_MCP_PORT`.

```bash
# Archivo fuera del repositorio con claves nuevas, calendario simulado y puertos de QA
cat > /ruta/fuera-del-repo/citas-qa.env <<EOF
CITAS_DB_ADMIN_PASSWORD=$(openssl rand -base64 24)
CITAS_APP_PASSWORD=$(openssl rand -base64 24)
CITAS_RECONCILIADOR_PASSWORD=$(openssl rand -base64 24)
ROBOTIN_JWT_SECRET=$(openssl rand -hex 32)
ALLOWED_ORIGINS=http://localhost:8501,http://localhost:6274
CITAS_CALENDAR_MODE=simulado
CITAS_DB_BIND=127.0.0.1
CITAS_MCP_BIND=127.0.0.1
CITAS_DB_PORT=5444
CITAS_MCP_PORT=8015
EOF

# Volumen nuevo: carga 01_esquema, 02_datos_ejemplo, db/citas.sql y 03_verificar
docker compose -p citas-qa -f servers/citas/compose.yaml --env-file /ruta/fuera-del-repo/citas-qa.env up -d --build --wait
docker logs citas-qa-citas-db-1 | grep "| OK"     # servicios 4, horarios 84, citas 0, acentos

# Recorrido de QA (firma JWT de 5 minutos en memoria; el script espera a que el MCP responda)
set -a; . /ruta/fuera-del-repo/citas-qa.env; set +a
python scripts/qa_citas.py --url http://127.0.0.1:8015/mcp --salida docs/qa/evidencias/citas-qa-limpio.json
```

El recorrido usa el próximo día hábil a tres días o más, para que valga el plazo de cancelación. Resultado:

| Grupo | Casos | Resultado esperado y obtenido |
| --- | --- | --- |
| Estado inicial | agenda de la sucursal 1 y `mis_citas` del cliente 15 vacías; 4 servicios del paquete; 10:00 libre | `sin_resultados` / `resultado_valido` |
| Reserva propia | cliente 15 reserva `presion` en la sucursal 1 a las 10:00 | `confirmada` |
| Traslapes | 10:05 y 10:00 en la misma sucursal | `HORARIO_NO_DISPONIBLE` |
| Sin traslape | 10:00 en la sucursal 2 y 10:10 contigua en la 1 | `confirmada` |
| Horario | 18:00 | `FUERA_DE_HORARIO` |
| Cita ajena | el cliente 16 cancela la cita del 15 | `CITA_NO_ENCONTRADA` (no revela que existe) |
| Identidad | el cliente 16 envía `cliente_id=15` | la cita queda a nombre del 16: la identidad sale del JWT |
| Rol y sucursal | gerente reserva · farmacéutico de la sucursal 2 consulta la 1 | `FORBIDDEN_ROLE` · `FORBIDDEN_SCOPE` |
| Vista por rol | el farmacéutico de la sucursal 1 ve sus dos citas confirmadas; el cliente 15 solo ve la suya | `resultado_valido` |
| Cancelación propia | cancelar · cancelar de nuevo · reservar el espacio liberado | `cancelada` · `ESTADO_INVALIDO` · `confirmada` |
| Transporte | sin token · origen no permitido | HTTP `401` · HTTP `403` |
| Cierre | se cancelan las citas de prueba; no queda ninguna confirmada | `resultado_valido` |

Después se corrieron las pruebas automáticas de Citas usando ese PostgreSQL. Crean y borran sus propias bases:

```bash
export CITAS_TEST_ADMIN_URL="postgresql://postgres:$CITAS_DB_ADMIN_PASSWORD@127.0.0.1:5444/postgres"
python -m unittest discover -s tests -p "test_citas_*.py" -v     # 121 pruebas OK en 20.5 s
```

Las pruebas cambian las claves de los roles de Citas en ese servidor, por eso van al final. Para reconstruir el ambiente:

```bash
docker compose -p citas-qa -f servers/citas/compose.yaml --env-file /ruta/fuera-del-repo/citas-qa.env down -v
```

## 2. MCP Inspector

```bash
TOKEN=$(python -m servers.citas.token_prueba cliente --cliente-id 15)        # o farmaceutico --sucursal-id 1, gerente
npx -y @modelcontextprotocol/inspector --cli http://127.0.0.1:8015/mcp --transport http \
  --header "Authorization: Bearer $TOKEN" --header "Origin: http://localhost:8501" --method tools/list
```

La transcripción completa ([`inspector-citas-cli.txt`](evidencias/inspector-citas-cli.txt)) incluye `tools/list`, `resources/list`, `resources/templates/list`, `prompts/list`, la lectura de `citas://politica-cancelacion`, `consultar_disponibilidad`, una reserva válida, el rechazo `FORBIDDEN_ROLE` del gerente y `resumen_agenda`.

En la interfaz gráfica (`npx -y @modelcontextprotocol/inspector`, v2.20) se agrega un servidor `streamable-http` con la URL de QA y, en **Settings → Custom Headers**, `Authorization` y `Origin`. El token no aparece en las capturas:

* [Tools](evidencias/inspector-citas-tools.png) · [`agenda_sucursal` ejecutada como farmacéutico de la sucursal 1](evidencias/inspector-citas-agenda-sucursal.png) · [Resources](evidencias/inspector-citas-resources.png) · [Prompts](evidencias/inspector-citas-prompts.png)

### Hallazgo reproducible

* **El rechazo del prompt `resumen_agenda` para un cliente no explica el motivo.** Inspector recibe `{"code":"server_error","message":"Error rendering prompt resumen_agenda"}` y no el mensaje de rol que sí devuelven las herramientas. El acceso se niega igual, así que no es un problema de seguridad; solo el mensaje es poco claro. Para repetirlo: `prompts/get --prompt-name resumen_agenda --prompt-args sucursal=1 fecha=<día>` con un token de cliente.

## 3. Pipeline en ambiente limpio y contra otra base

El código, el entorno de Python y la base son nuevos. El único cambio de configuración es `FASE2_DATABASE_URL`.

```bash
# Farmacia QA nueva (procedimiento de docs/qa/farmacia-segunda-instancia.md, puerto 5446)
docker volume create farmacia_qa26_datos
docker run -d --name farmacia-qa26 -e POSTGRES_DB=farmacia -e POSTGRES_USER=postgres \
  -e POSTGRES_PASSWORD="$QA_ADMIN_PASSWORD" -p 127.0.0.1:5446:5432 -v farmacia_qa26_datos:/var/lib/postgresql/data postgres:16
# 01_esquema.sql, 02_datos_ejemplo.sql, db/roles.sql (claves por variables) y 03_verificar.sql → 10/10 OK en 4.1 s

# Clon y venv nuevos (39.8 s)
git clone <repositorio> limpio && cd limpio
python3 -m venv .venv && .venv/bin/pip install -r requirements-fase2.txt -r requirements-abandono.txt

# Corrida (31.4 s)
export PATH="$PWD/.venv/bin:$PATH"
export FASE2_DATABASE_URL="postgresql://robotin_gerente:$QA_GERENTE_PASSWORD@127.0.0.1:5446/farmacia"
python -m fase2.pipeline --config fase2/config.integrado.example.yaml --run-id qa-limpio-001

# Limpieza
docker rm -f farmacia-qa26 && docker volume rm farmacia_qa26_datos
```

| Etapa | Estado | Duración |
| --- | --- | ---: |
| limpieza | completada | 1.6 s |
| pronóstico (elige `ridge` entre baseline, Ridge, bosque y SARIMA) | completada | 22.5 s |
| compras | completada | 0.3 s |
| reglas (8 reglas, acierto@5 = 1.0) | completada | 0.5 s |
| abandono | completada | 6.3 s |

* `manifest.json`: `run_id` `qa-limpio-001`, `fecha_corte` `2026-11-29`, `es_fixture: false`, `abandono-v1.0.0-20261129` y `reglas-v1.0.0`. Los cuatro SHA-256 del manifiesto coinciden con los archivos.
* El pipeline corre `fase2/validar_salidas.py` antes de empaquetar, así que una corrida completada ya pasó la validación del contenido.
* **Reproducibilidad:** sin contar el `run_id`, `reglas.json`, las métricas de reglas (con margen) y las métricas de abandono son iguales a las de `pc2-final-002` ([`fase2/docs/evidencias/corrida-pc2/`](../../fase2/docs/evidencias/corrida-pc2/)). El ONNX da las mismas etiquetas y probabilidades en 500 entradas (diferencia máxima `0.0`); solo cambia el nombre interno del grafo.
* Compras termina sin órdenes por la misma razón que en `pc2-final-002`: `inventario_disponibilidad_verificada: false` deja las 76 series en `sin_correspondencia.csv` con su motivo.

## 4. Guías relacionadas

* Despliegue y uso de Citas: [`servers/citas/README.md`](../../servers/citas/README.md)
* Pipeline, configuración y cambio de base: [`fase2/README.md`](../../fase2/README.md)
* Segunda instancia de Farmacia y roles: [`farmacia-segunda-instancia.md`](farmacia-segunda-instancia.md)
