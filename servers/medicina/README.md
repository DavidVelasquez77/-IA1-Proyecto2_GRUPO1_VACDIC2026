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

## 2. Separación estricta de fuentes clínicas y cobertura farmacológica

El motor Prolog distingue cuatro niveles de procedencia sin mezclar datos académicos simulados, hechos oficiales ni faltantes:

1. **`auxiliar_paquete` ([prolog/hechos_auxiliar.pl](prolog/hechos_auxiliar.pl)):**
   - Contiene exclusivamente las `12` enfermedades (`7` comunes y `5` ficticias del universo Marvel), los `19` productos (`aux_producto/6`) y las `17` relaciones `producto_enfermedad` extraídas de `db/farmacia/paquete/02_datos_ejemplo.sql`.
2. **`fuente_oficial_verificable` ([prolog/reglas_academicas.pl](prolog/reglas_academicas.pl)):**
   - Fichas clínicas, contraindicaciones, interacciones, límites etarios/gestacionales y `dosis_oficial_ficha/5` respaldados por monografías oficiales con enlace directo (`url_fuente`) a **MedlinePlus / U.S. NLM**, **DailyMed / U.S. FDA** y **OMS / UNICEF**.
   - Solo se asigna `dosis_referencia.disponible = true` cuando el catálogo especifica concentración inequívoca **y** el contexto clínico del paciente (`edad`, `peso_kg`, diagnóstico) coincide con la población respaldada (`dosis_contexto_regla/5`). En pacientes pediátricos (`<12` años o `<40 kg` para amoxicilina) las dosis adultas devuelven `disponible: false` (`valor: null`, `fuente_oficial: null`, `url_fuente: null`) sin inventar cálculo pediátrico.
3. **`academico_fixture` ([prolog/reglas_academicas.pl](prolog/reglas_academicas.pl)):**
   - Reglas y compuestos sintéticos de prueba (`faringitis_demo`, `resfriado_demo`, `dolor_fiebre_demo`, `compuesto_analgesico_demo`, `betalactamico_demo`) compatibles con `tests/fixtures/medicina/`.
4. **Datos pendientes o ficticios sin respaldo clínico real:**
   - Los `4` compuestos ficticios del paquete Marvel (`gammaglobulina_estabilizada`, `resonador_sonico_oral`, `acido_ascorbico_vibranio`, `antidoto_de_latveria`), los `2` artículos no farmacológicos (`no_aplica`) y los `3` productos reales sin concentración definida mantienen `dosis_referencia.disponible: false`.
   - En interacciones y embarazo, cualquier compuesto ausente de fuente documentada responde **`informacion_insuficiente`** en lugar de asumir seguridad o inventar dosis.

### 2.1 Matriz de cobertura farmacológica (19 productos de `aux_producto/6`)

| ID | Producto | Principio activo | Presentación | Indicaciones (`aux_producto_enfermedad` + demo) | Contraindicaciones / alergia registradas | Interacciones documentadas | Restricciones (`edad` / `embarazo`) | Dosis de referencia (`disponible`) | Procedencia / enlace oficial |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Aspirina | `acido_acetilsalicilico` | tabletas 500 mg x 20 | `dolor_de_cabeza`, `dolor_fiebre_demo` | Gastritis, dengue, úlcera péptica activa; alergia AINE/salicilatos | `warfarina` (alta), `ibuprofeno` (moderada) | `<18` descartado (Reye); embarazo `no` | `true` (`>=18`): 500–1,000 mg c/4–6 h; máx. 4,000 mg/24 h | `auxiliar_paquete` · [DailyMed Aspirin 500 mg](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=0ae64cdb-4ea0-23af-e054-00144ff88e88) / [MedlinePlus](https://medlineplus.gov/druginfo/meds/a682878.html) |
| 2 | Ácido acetilsalicílico | `acido_acetilsalicilico` | tabletas 500 mg x 20 | `dolor_de_cabeza`, `dolor_fiebre_demo` | Gastritis, dengue, úlcera péptica activa; alergia AINE/salicilatos | `warfarina` (alta), `ibuprofeno` (moderada) | `<18` descartado (Reye); embarazo `no` | `true` (`>=18`): 500–1,000 mg c/4–6 h; máx. 4,000 mg/24 h | `auxiliar_paquete` · [DailyMed Aspirin 500 mg](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=0ae64cdb-4ea0-23af-e054-00144ff88e88) / [MedlinePlus](https://medlineplus.gov/druginfo/meds/a682878.html) |
| 3 | Acetaminofén | `paracetamol` | tabletas 500 mg x 24 | `gripe`, `dolor_de_cabeza`, `dolor_fiebre_demo`, `resfriado_demo` | Hepatopatía grave; alergia directa o `paracetamol_fenilefrina` | `warfarina` uso prolongado (moderada), `paracetamol_fenilefrina` duplicidad (alta) | Dosis tab 500 mg restringida a `>=12` años (`<12` devuelve `disponible: false`); embarazo `si` | `true` solo `>=12`: 1,000 mg (2 tab) c/4–6 h; máx. 4,000 mg/24 h | `auxiliar_paquete` · [DailyMed Acetaminophen 500 mg](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=38db0b09-37f8-4fed-903e-81e89486b39b) / [MedlinePlus](https://medlineplus.gov/druginfo/meds/a681004.html) |
| 4 | Ibuprofeno | `ibuprofeno` | tabletas 400 mg x 20 | `dolor_de_cabeza`, `dolor_fiebre_demo` | Gastritis, dengue, úlcera péptica activa; alergia AINE | `warfarina` (alta), `acido_acetilsalicilico` (moderada) | `<12` descartado (tab 400 mg); dosis 400 mg restringida a adultos `>=18` (`12–17` devuelve `disponible: false`); embarazo `no` | `true` solo adultos (`>=18`): 400 mg c/4–6 h; no exceder 3,200 mg/día | `auxiliar_paquete` · [DailyMed Ibuprofen 400 mg](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=8ea0e303-3967-4d71-8255-ac42a841ce28) / [MedlinePlus](https://medlineplus.gov/druginfo/meds/a682159.html) |
| 5 | Antigripal | `paracetamol_fenilefrina` | sobres x 10 | `gripe` | Hipertensión arterial, hepatopatía grave; alergia a `paracetamol`, `para_aminofenol` o `fenilefrina` | `paracetamol` (alta), `alcohol` (alta) | `<12` descartado; embarazo `no` | `false` (`null`) · Pendiente: sobre sin concentración mg/sobre | `auxiliar_paquete` · dosis pendiente |
| 6 | Jarabe para la tos | `dextrometorfano` | frasco 120 ml | `gripe` | Sin contraindicaciones diagnósticas adicionales cargadas | `fluoxetina` (alta), `dimenhidrinato` (moderada) | `<6` descartado; embarazo `pendiente_fuente_oficial` (`informacion_insuficiente`) | `false` (`null`) · Pendiente: frasco sin concentración mg/5 mL | `auxiliar_paquete` · dosis pendiente |
| 7 | Pañuelos desechables | `no_aplica` | caja x 100 | Ninguna (`no_aplica`) | No aplica (artículo no farmacológico) | No aplica | No aplica | `false` (no farmacológico) | `auxiliar_paquete` (`no_aplica`) |
| 8 | Vitamina C | `acido_ascorbico` | tabletas efervescentes x 10 | Ninguna en `aux_producto_enfermedad` | Nefrolitiasis por oxalato / hemocromatosis en dosis altas | Conocido en matriz sin pares graves propios cargados | Sin corte etario duro; embarazo `pendiente_fuente_oficial` | `false` (`null`) · Pendiente: concentración mg/tableta no declarada en catálogo | `auxiliar_paquete` (ficha completa; dosis pendiente por concentración) |
| 9 | Suero oral | `sales_de_rehidratacion` | sobre 1 L | `diarrea_aguda` | Obstrucción intestinal, íleo paralítico o vómitos incoercibles | Conocido en matriz sin pares medicamentosos de riesgo | Válido en pediatría y adultos según banda etaria OMS; embarazo `si` | `true` · 1 sobre en 1 L; a demanda sin deshidratación o 75 mL/kg en 4 h con deshidratación leve-moderada | `auxiliar_paquete` · [OMS Treatment of Diarrhoea](https://iris.who.int/handle/10665/43209) |
| 10 | Omeprazol | `omeprazol` | cápsulas 20 mg x 14 | `gastritis` | Sin contraindicación en las 12 enfermedades base (alarmas digestivas priorizan referencia) | `clopidogrel` (moderada) | `<18` descartado (OTC 20 mg); embarazo `pendiente_fuente_oficial` | `true` (`>=18`): 20 mg 1 vez/día antes de comer (esquema OTC 14 días) | `auxiliar_paquete` · [DailyMed Omeprazole 20 mg](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=e7ccf584-acc2-49f4-9e0e-f35eebeb1fb1) / [MedlinePlus](https://medlineplus.gov/druginfo/meds/a693050.html) |
| 11 | Amoxicilina | `amoxicilina` | cápsulas 500 mg x 21 (`receta`) | `faringitis_bacteriana` | Alergia cruzada a `penicilina` y `betalactamico` | `warfarina`, `metotrexato`, `probenecid` (moderadas) | Requiere receta; dosis adulta limitada a `>=12` y `>=40 kg`; embarazo `si` | `true` (`>=12` y `>=40 kg` bajo receta): 500 mg c/12 h (o 250 mg c/8 h) leve-moderada; 500 mg c/8 h (u 875 mg c/12 h) grave | `auxiliar_paquete` · [DailyMed Amoxicillin 500 mg](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=62bb4ef1-bda3-597b-e063-6294a90a4425) / [MedlinePlus](https://medlineplus.gov/druginfo/meds/a685001.html) |
| 12 | Loratadina | `loratadina` | tabletas 10 mg x 10 | `alergia_estacional`, `resfriado_demo` | Sin contraindicación diagnóstica específica cargada | Conocido en matriz sin pares de riesgo cargados | `<12` descartado (tab 10 mg); embarazo `pendiente_fuente_oficial` | `true` (`>=12`): 10 mg (1 tab) 1 vez/día (máx. 10 mg/24 h) | `auxiliar_paquete` · [DailyMed Loratadine 10 mg](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=62bb2f56-3291-887d-e063-6394a90a7690) / [MedlinePlus](https://medlineplus.gov/druginfo/meds/a697038.html) |
| 13 | Metformina | `metformina` | tabletas 850 mg x 30 (`receta`) | `diabetes_tipo_2` | Insuficiencia renal grave (`eGFR < 30`), cetoacidosis diabética | `contraste_yodado` (alta), `alcohol` (alta) | `<18` descartado (tab 850 mg adulto); embarazo `requiere_evaluacion_medica` (no se descarta de forma absoluta); requiere receta | `true` (`>=18` bajo receta): inicio 850 mg 1 vez/día con alimentos; máx. 2,550 mg/día | `auxiliar_paquete` · [DailyMed Metformin 850 mg](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=48846f1d-54df-479f-9f24-4c9adb1f8829) / [MedlinePlus](https://medlineplus.gov/druginfo/meds/a696005.html) |
| 14 | Bloqueador solar | `no_aplica` | tubo 120 ml | Ninguna (`no_aplica`) | No aplica (artículo no farmacológico) | No aplica | No aplica | `false` (no farmacológico) | `auxiliar_paquete` (`no_aplica`) |
| 15 | Suero Antigamma | `gammaglobulina_estabilizada` | ampolla 10 ml (`receta`) | `fiebre_gamma` (ficticia) | Ficticio: sin fuente clínica oficial | Desconocido (`informacion_insuficiente`) | Pendiente (`informacion_insuficiente` en embarazo) | `false` (`null`) | `auxiliar_paquete` · entidad ficticia |
| 16 | Simbiolax | `resonador_sonico_oral` | cápsulas x 10 (`receta`) | `simbiosis_parasitaria` (ficticia) | Ficticio: sin fuente clínica oficial | Desconocido (`informacion_insuficiente`) | Pendiente (`informacion_insuficiente` en embarazo) | `false` (`null`) | `auxiliar_paquete` · entidad ficticia |
| 17 | Vibranium-C | `acido_ascorbico_vibranio` | tabletas efervescentes x 10 | `fatiga_de_vibranio` (ficticia) | Ficticio: sin fuente clínica oficial | Desconocido (`informacion_insuficiente`) | Pendiente (`informacion_insuficiente` en embarazo) | `false` (`null`) | `auxiliar_paquete` · entidad ficticia |
| 18 | Multiversina | `dimenhidrinato` | tabletas 50 mg x 12 | `mareo_multiversal` (ficticia) | Glaucoma de ángulo cerrado; alergia a `difenhidramina` / `etanolamina` | `alcohol` (alta), `dextrometorfano` (moderada) | `<12` descartado (tab 50 mg); dosis real bloqueada para `mareo_multiversal`; embarazo `pendiente_fuente_oficial` | `true` en recurso general (`>=12` en cinetosis/vértigo: 50–100 mg c/4–6 h, máx. 400 mg/24 h); `false` al evaluar `mareo_multiversal` | `auxiliar_paquete` · [DailyMed Dimenhydrinate 50 mg](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=c4077301-db6c-473d-beb3-232d7134a13a) / [MedlinePlus](https://medlineplus.gov/druginfo/meds/a607046.html) |
| 19 | Latverina | `antidoto_de_latveria` | tabletas x 7 (`receta`) | `fiebre_de_doom` (ficticia) | Ficticio: sin fuente clínica oficial | Desconocido (`informacion_insuficiente`) | Pendiente (`informacion_insuficiente` en embarazo) | `false` (`null`) | `auxiliar_paquete` · entidad ficticia |

### 2.2 Fuentes oficiales verificables y limitaciones pendientes

- **Fichas SPL y manuales directos consultados (2026-12-21):**
  - Acetaminofén (`paracetamol`): [DailyMed SPL Acetaminophen 500 mg](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=38db0b09-37f8-4fed-903e-81e89486b39b) · [MedlinePlus — Acetaminophen](https://medlineplus.gov/druginfo/meds/a681004.html)
  - Ibuprofeno (`ibuprofeno`): [DailyMed SPL Ibuprofen 400 mg](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=8ea0e303-3967-4d71-8255-ac42a841ce28) · [MedlinePlus — Ibuprofen](https://medlineplus.gov/druginfo/meds/a682159.html)
  - Ácido acetilsalicílico (`acido_acetilsalicilico`): [DailyMed SPL Aspirin 500 mg](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=0ae64cdb-4ea0-23af-e054-00144ff88e88) · [MedlinePlus — Aspirin](https://medlineplus.gov/druginfo/meds/a682878.html)
  - Omeprazol (`omeprazol`): [DailyMed SPL Omeprazole 20 mg Capsule](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=e7ccf584-acc2-49f4-9e0e-f35eebeb1fb1) · [MedlinePlus — Omeprazole](https://medlineplus.gov/druginfo/meds/a693050.html)
  - Loratadina (`loratadina`): [DailyMed SPL Loratadine 10 mg](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=62bb2f56-3291-887d-e063-6394a90a7690) · [MedlinePlus — Loratadine](https://medlineplus.gov/druginfo/meds/a697038.html)
  - Amoxicilina (`amoxicilina`): [DailyMed SPL Amoxicillin 500 mg Capsule](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=62bb4ef1-bda3-597b-e063-6294a90a4425) · [MedlinePlus — Amoxicillin](https://medlineplus.gov/druginfo/meds/a685001.html)
  - Metformina (`metformina`): [DailyMed SPL Metformin HCl 850 mg](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=48846f1d-54df-479f-9f24-4c9adb1f8829) · [MedlinePlus — Metformin](https://medlineplus.gov/druginfo/meds/a696005.html)
  - Suero oral (`sales_de_rehidratacion`): [OMS / WHO IRIS — The treatment of diarrhoea (WHO/FCH/CAH/05.1)](https://iris.who.int/handle/10665/43209)
  - Dimenhidrinato (`dimenhidrinato`): [DailyMed SPL Dimenhydrinate 50 mg](https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid=c4077301-db6c-473d-beb3-232d7134a13a) · [MedlinePlus — Dimenhydrinate](https://medlineplus.gov/druginfo/meds/a607046.html)
- **Limitaciones pendientes documentadas explícitamente:**
  - `Antigripal` (`paracetamol_fenilefrina` sobres x 10), `Jarabe para la tos` (`dextrometorfano` frasco 120 ml) y `Vitamina C` (`acido_ascorbico` tabletas efervescentes x 10) permanecen con `dosis_referencia.disponible = false` hasta que el catálogo detalle miligramos exactos por sobre, 5 mL o tableta.
  - Los cuatro compuestos ficticios del universo Marvel (`gammaglobulina_estabilizada`, `resonador_sonico_oral`, `acido_ascorbico_vibranio`, `antidoto_de_latveria`) y los compuestos sintéticos `*_demo` mantienen `dosis_referencia.disponible = false` e interacciones en `informacion_insuficiente`.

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
python servers/medicina/scripts/validar_fuentes.py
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
python servers/medicina/scripts/validar_fuentes.py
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
