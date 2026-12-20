# Servidor MCP: Medicina (`servers/medicina/`)

Servidor MCP de la tarjeta **Medicina** (PC1 · Issue `#5`, `RBT-M2-02`) construido con el SDK oficial de MCP para Python (`Streamable HTTP` en `/mcp`, puerto `8001`), validación Pydantic y motor lógico determinista en **SWI-Prolog 9+ vía `janus_swi`**.

> **Aviso académico:** Este servidor modela escenarios y pacientes ficticios con fines exclusivamente académicos en el Laboratorio de IA 1. No sustituye el criterio diagnóstico ni terapéutico de un profesional de la salud.

---

## 1. Reutilización y adaptación de *Logic Detective* (Proyecto 1)

Se inspeccionó el motor Prolog de *Logic Detective* (`backend/prolog/` en el repositorio hermano del Proyecto 1) y se adaptaron sus módulos al dominio de Farmacia/Robotín en [prolog/](prolog/):

- **De `alarmas.pl` → [prolog/alarmas.pl](prolog/alarmas.pl):** prioridad absoluta de signos de alarma (`referencia_prioritaria`, destino `medico` o `emergencias`, `recomendaciones: []`) antes de habilitar recomendaciones terapéuticas.
- **De `compatibilidad.pl` y `diagnostico.pl` → [prolog/diagnostico.pl](prolog/diagnostico.pl):** evaluación basada en criterios mínimos cumplidos, exclusiones explícitas trazables (`regla_id`) y puntaje por reglas sin lógica clínica en Python.
- **De `farmacia.pl` y `farmacia_filtros.pl` → [prolog/farmacia_clinica.pl](prolog/farmacia_clinica.pl) e [prolog/interacciones.pl](prolog/interacciones.pl):** filtros independientes de alergia/reactividad cruzada, contraindicación por diagnóstico, edad, embarazo e interacciones; generación de candidatos seguros para `sugerir_alternativa` y estado explícito `informacion_insuficiente` ante ausencia de fuente oficial.
- **Fachada `janus_swi` → [prolog/motor.pl](prolog/motor.pl):** reemplaza los puentes de PySwip por predicados deterministas JSON-friendly consumidos desde [prolog_adapter.py](prolog_adapter.py) con bloqueo `threading.RLock()`.

---

## 2. Separación estricta de fuentes clínicas

1. **`auxiliar_paquete` ([prolog/hechos_auxiliar.pl](prolog/hechos_auxiliar.pl)):**
   - Contiene exclusivamente las 12 enfermedades (`7` comunes y `5` ficticias del universo Marvel), los `19` productos y las `17` relaciones `producto_enfermedad` extraídas de `db/farmacia/paquete/02_datos_ejemplo.sql`.
   - Declara explícitamente `sin_fuente_oficial` para `dosis_oficial`, `contraindicaciones_oficiales` e `interacciones_oficiales` porque no existen en el SQL inicial.
2. **`academico_fixture` ([prolog/reglas_academicas.pl](prolog/reglas_academicas.pl)):**
   - Reglas sintéticas trazables (`regla_id`) para pruebas de diagnóstico, alarmas, contraindicaciones, alergias, interacciones y alternativas compatibles con `tests/fixtures/medicina/`.
3. **Datos pendientes del auxiliar:**
   - `dosis_oficial_ficha/4` permanece vacío (`disponible: false`, `valor: null`, `fuente_oficial: null`).
   - La ausencia de ficha oficial nunca se interpreta como autorización clínica ni como *"sin interacciones"*: responde `informacion_insuficiente`.

---

## 3. Contrato e interfaz desacoplada para `#9` (`InventoryProvider`)

- [inventory.py](inventory.py) define el protocolo `InventoryProvider` y la clase compartida `InventoryService`, encargada de:
  - construir consultas seguras sobre `farmacia.vw_inventario_vigente` (`build_inventory_sql`),
  - paginar de forma determinista con cursor `(producto_id, sucursal_id)` ante `truncado: true`,
  - conservar evidencia en `sucursales_sin_existencias` antes de filtrar `items` con `existencias > 0`,
  - distinguir `existencias_cero`, `existencias_cero_todas_sucursales`, `no_encontrado` e `INVENTORY_UNAVAILABLE`,
  - evitar fusionar `producto_id` o presentaciones distintas (`requiere_precision: true`).
- En `#5` opera `FixtureInventoryProvider` ([fixtures/inventario_simulado.json](fixtures/inventario_simulado.json)). En `#9` se integra `BaseDatosMCPInventoryProvider` contra `BASE_DATOS_MCP_URL` (`sub="svc-medicina"`, `rol="farmaceutico"`, auto-renovación de JWT HS256 antes de vencer) vía `INVENTORY_MODE=mcp`, manteniendo intacto `INVENTORY_MODE=fixture` para pruebas aisladas y CI.

---

## 3.1 Integración real de inventario (`#9` · `INVENTORY_MODE=mcp`)

Variables de entorno configurables en `servers/medicina/.env` y `servers/medicina/compose.yaml`:

- `INVENTORY_MODE`: `fixture` (pruebas aisladas/CI) o `mcp` (cliente real Streamable HTTP hacia Base de datos).
- `BASE_DATOS_MCP_URL`: endpoint `/mcp` del servidor Base de datos (ej. `http://pc2-diego.tailnet.example:8004/mcp` por Tailscale o `http://host.docker.internal:8004/mcp` en Docker local).
- `BASE_DATOS_TIMEOUT_MS`: timeout HTTP/MCP en milisegundos (por defecto `7000`, superior al `DB_QUERY_TIMEOUT_MS=5000` de Base de datos).
- `MEDICINA_SERVICE_SUB`: identidad de servicio con prefijo `svc-` (por defecto `svc-medicina`, firma JWT HS256 con `iss="robotin"`, `rol="farmaceutico"` y sin `sucursal_id`, renovado automáticamente antes de expirar).
- `MEDICINA_SERVICE_ORIGIN`: encabezado `Origin` opcional enviado en las llamadas de servicio (ej. `http://pc1-gahel.tailnet.example:8001`).

### Reproducir integración contra `servers/basedatos/` (local o PC2 Tailscale)

```bash
# 1) Con Base de datos levantado (local en :8004 o en PC2 vía Tailscale),
#    ejecutar la suite compartida de contrato contra :8004/mcp:
docker run --rm --add-host=host.docker.internal:host-gateway \
  -e PYTHONPATH=/app \
  -e BASE_DATOS_TEST_MCP_URL=http://host.docker.internal:8004/mcp \
  -e BASE_DATOS_TEST_JWT_SECRET="<mismo-secreto-hs256-compartido>" \
  -e BASE_DATOS_TEST_ORIGIN=http://pc1-gahel.tailnet.example:8001 \
  robotin-medicina:test pytest -v servers/medicina/tests/test_inventory_mcp_integration.py

# 2) Para desarrollo aislado o CI sin Base de datos externo, conservar INVENTORY_MODE=fixture:
docker run --rm -e PYTHONPATH=/app robotin-medicina:test pytest -v servers/medicina/tests
```

Evidencia contrastada contra `farmacia.vw_inventario_vigente` y PostgreSQL 16 en [evidencias/inventario-real-verificacion.json](evidencias/inventario-real-verificacion.json).

---

## 4. Despliegue Docker, pruebas y MCP Inspector

### Levantar el servidor en Docker (PC1)

```bash
cp servers/medicina/.env.example servers/medicina/.env
# Editar servers/medicina/.env definiendo ROBOTIN_JWT_SECRET (>= 16 caracteres)

docker compose -f servers/medicina/compose.yaml --env-file servers/medicina/.env up -d --build --wait
curl -sS http://127.0.0.1:8001/healthz
```

### Ejecutar `plunit` y `pytest` dentro del contenedor (`SWI-Prolog 9+` + `janus_swi`)

```bash
docker build -f servers/medicina/Dockerfile -t robotin-medicina:test .
docker run --rm robotin-medicina:test python -c "import janus_swi; print(janus_swi.query_once('X is 1+1'))"
docker run --rm robotin-medicina:test swipl -g "run_tests, halt(0)" -t "halt(1)" servers/medicina/prolog/tests/medicina_tests.plt
docker run --rm -e PYTHONPATH=/app robotin-medicina:test pytest -v servers/medicina/tests
```

### Generar token temporal y abrir MCP Inspector (sin guardar tokens en Git)

```bash
# 1) Emitir un JWT temporal de 5 min con el mismo secreto del contenedor
ROBOTIN_JWT_SECRET="<tu-secreto-local>" python servers/medicina/scripts/token_prueba.py --sub 2 --rol farmaceutico --sucursal-id 2

# 2) Abrir MCP Inspector (transporte Streamable HTTP -> URL http://127.0.0.1:8001/mcp)
npx @modelcontextprotocol/inspector
```

En MCP Inspector:
- **Transport Type:** `Streamable HTTP`
- **URL:** `http://127.0.0.1:8001/mcp`
- **Authentication / Custom Header:** `Authorization: Bearer <token-temporal>`
- Si usas el proxy web local en `http://localhost:6274`, ya viene incluido por defecto en `ALLOWED_ORIGINS` de `compose.yaml` y `.env.example`.

Evidencia preliminar automatizada en [evidencias/verificacion-mcp-local.json](evidencias/verificacion-mcp-local.json).
