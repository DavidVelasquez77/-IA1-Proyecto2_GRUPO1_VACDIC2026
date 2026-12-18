# Contrato MCP: Medicina (`servers/medicina/`)

Contrato de diseño del issue **#1 (`RBT-M1-02`)** para el servidor MCP **Medicina** en **PC1** (Python + SDK oficial de MCP para Python + SWI-Prolog vía `janus`). Alineado con `PR2.pdf` (Módulo 2, págs. 12–14 y Figura 5), [jwt-y-capacidades.md](jwt-y-capacidades.md), [roles.yaml](roles.yaml), [servers.yaml](servers.yaml), [base-datos.md](base-datos.md) y [farmacia.md](farmacia.md).

> **Aviso de uso académico:** Este servicio modela escenarios y pacientes ficticios con fines exclusivamente académicos en el Laboratorio de IA 1. No sustituye el criterio diagnóstico ni terapéutico de un profesional de la salud.

---

## 1. Topología, transporte, seguridad y frontera Prolog/Python

* **Ubicación:** `servers/medicina/` (PC1 · Gahel).
* **Transporte y endpoint:** Streamable HTTP en `/mcp`, puerto `8001` (`MEDICINA_MCP_URL` en [servers.yaml](servers.yaml)).
* **Capa 2 (JWT y `Origin`):**
  * Exige `Authorization: Bearer <JWT>` firmado exclusivamente con **HS256** (`ROBOTIN_JWT_SECRET`), emisor `iss = "robotin"`, `exp` vigente y `rol` válido.
  * Toma `rol` y `sucursal_id` exclusivamente del token verificado; nunca confía en identificadores de rol o identidad enviados en argumentos del modelo.
  * Valida el encabezado `Origin` contra la lista configurada (`ALLOWED_ORIGINS`, incluyendo `ROBOTIN_ORIGIN`).
  * Tokens ausentes, vencidos, alterados, con algoritmo distinto a HS256 o con claims inválidos responden **HTTP `401 Unauthorized`** sin filtrar secretos ni trazas internas.
* **Control estricto por rol:**
  * Accesible únicamente para **`farmaceutico`** y **`gerente`**.
  * El rol **`cliente`** no recibe la tarjeta `medicina` en Robotín y, si invoca directamente el endpoint o intenta descubrir/ejecutar cualquier capacidad, el servidor lo rechaza en Capa 2 con código de permiso denegado (`FORBIDDEN_ROLE`, sin retornar datos clínicos ni de inventario).
* **Frontera Prolog vs. Python:**
  * **SWI-Prolog (vía `janus`, reutilizando y adaptando la base `.pl` de *Logic Detective* del Proyecto 1):** concentra el **100 %** de la inferencia clínica y farmacéutica (diagnóstico diferencial, compatibilidad, criterios de exclusión, signos de alarma y prioridad de referencia, contraindicaciones por edad/embarazo/alergias, interacciones y selección de alternativas terapéuticas).
  * **Python (`servers/medicina/`):** valida tipos, rangos y estructura de entrada, traduce los argumentos a términos seguros para `janus`, consulta existencias en tiempo real vía cliente MCP hacia **Base de datos** (`BASE_DATOS_MCP_URL`, puerto `8004/mcp`) y serializa las respuestas estructuradas MCP. **Prohibido** programar reglas clínicas o de contraindicación en `if/else` de Python o delegarlas al prompt.

---

## 2. Catálogo exacto de capacidades MCP (`5` tools, `3` resources, `2` prompts)

Los nombres coinciden exactamente con `PR2.pdf` y [roles.yaml](roles.yaml).

| Tipo | Nombre y firma | Roles permitidos | Propósito |
| --- | --- | --- | --- |
| Tool | `diagnosticar(sintomas, edad, peso_kg, embarazo, alergias, medicamentos_actuales)` | `farmaceutico`, `gerente` | Evalúa diagnósticos compatibles en Prolog, probabilidad por reglas, criterios, justificación y signos de alarma. |
| Tool | `recomendar_medicamento(diagnostico, edad, peso_kg, embarazo, alergias, medicamentos_actuales)` | `farmaceutico`, `gerente` | Obtiene opciones seguras, dosis oficial si existe y descartes justificados; prioriza referencia ante alarma. |
| Tool | `verificar_interacciones(medicamentos)` | `farmaceutico`, `gerente` | Evalúa pares de medicamentos en Prolog con gravedad y explicación, distinguiendo ausencia documental de interacción. |
| Tool | `revisar_existencias(medicamento, sucursal?)` | `farmaceutico`, `gerente` | Consulta existencias vigentes vía MCP Base de datos (`vw_inventario_vigente`) para una o todas las sucursales. |
| Tool | `sugerir_alternativa(medicamento, sucursal, datos_del_paciente)` | `farmaceutico`, `gerente` | Obtiene alternativas admisibles en Prolog para el paciente y valida existencias en `sucursal`. |
| Resource | `medicina://enfermedades` | `farmaceutico`, `gerente` | Lista enfermedades modeladas con criterios diagnósticos y de exclusión. |
| Resource (plantilla) | `medicina://medicamentos/{principio_activo}` | `farmaceutico`, `gerente` | Ficha clínica disponible del principio activo y referencia de fuente. |
| Resource | `medicina://signos-alarma` | `farmaceutico`, `gerente` | Catálogo de signos de alarma y destino de referencia (`medico` o `emergencias`). |
| Prompt | `consulta_paciente(sintomas, edad, sucursal)` | `farmaceutico`, `gerente` | Guía el encadenamiento `diagnosticar` → `recomendar_medicamento` → `revisar_existencias` → `sugerir_alternativa`, solicita datos faltantes y cierra con aviso académico. |
| Prompt | `revisar_tratamiento(medicamentos_actuales)` | `farmaceutico`, `gerente` | Guía el uso de `verificar_interacciones` y la explicación clara de riesgos. |

---

### 2.1 `diagnosticar(sintomas, edad, peso_kg, embarazo, alergias, medicamentos_actuales)`

* **Entradas:**
  * `sintomas`: `list[str]` (requerido, al menos 1 síntoma no vacío).
  * `edad`: `int` (requerido, rango válido `0 <= edad <= 120`).
  * `peso_kg`: `float` (requerido, `peso_kg > 0` y `<= 350`).
  * `embarazo`: `bool` (requerido).
  * `alergias`: `list[str]` (requerido; `[]` si no reporta).
  * `medicamentos_actuales`: `list[str]` (requerido; `[]` si no toma).
* **Salida válida (`estado: "resultado_valido"`):**
  ```json
  {
    "estado": "resultado_valido",
    "requiere_referencia": false,
    "destino_referencia": null,
    "alarmas_detectadas": [],
    "diagnosticos_compatibles": [
      {
        "enfermedad_id": "faringitis_demo",
        "nombre": "Faringitis bacteriana (ficticio)",
        "nivel_probabilidad": "alto",
        "puntaje_reglas": 0.85,
        "criterios_cumplidos": ["fiebre", "odinofagia", "exudado_amigdalar"],
        "reglas_activadas": ["r_diag_faringitis_demo"],
        "justificacion": "Cumple los 3 criterios modelados en Prolog sin exclusiones activas."
      }
    ],
    "diagnosticos_descartados": [
      {
        "enfermedad_id": "resfriado_demo",
        "motivo": "Excluida por fiebre alta y exudado amigdalar.",
        "regla_id": "r_excl_resfriado_demo"
      }
    ],
    "aviso_academico": "Resultado académico con fines de simulación; no sustituye evaluación médica profesional."
  }
  ```

### 2.2 `recomendar_medicamento(diagnostico, edad, peso_kg, embarazo, alergias, medicamentos_actuales)`

* **Entradas:**
  * `diagnostico`: `str` (requerido, no vacío).
  * `edad` (`0..120`), `peso_kg` (`> 0`), `embarazo` (`bool`), `alergias` (`list[str]`), `medicamentos_actuales` (`list[str]`).
* **Reglas de seguridad obligatorias en Prolog:**
  1. Si el contexto clínico o el diagnóstico implica un signo de alarma activo, **responde `estado: "referencia_prioritaria"`**, `requiere_referencia: true`, `recomendaciones: []`.
  2. Nunca recomienda un fármaco contraindicado por edad, embarazo, alergia (incluida reactividad cruzada) o interacción conocida.
  3. **Dosis de referencia:** se incluye **únicamente** cuando existe una ficha oficial verificable cargada desde el auxiliar; si falta fuente oficial verificable, `dosis_referencia` permanece sin documentar (`disponible: false`, `valor: null`, `fuente_oficial: null`) y, si aplica a todo el caso clínico, responde `estado: "informacion_insuficiente"`. Ningún dato de prueba simulado puede colocarse dentro de `fuente_oficial`.
* **Salida válida (`estado: "resultado_valido"` con dato de prueba simulado y dosis oficial aún sin documentar):**
  ```json
  {
    "estado": "resultado_valido",
    "diagnostico": "faringitis_demo",
    "requiere_referencia": false,
    "destino_referencia": null,
    "es_simulado": true,
    "recomendaciones": [
      {
        "principio_activo": "compuesto_analgesico_demo",
        "nombre_referencia": "Analgésico Simulado Demo",
        "dosis_referencia": {
          "disponible": false,
          "valor": null,
          "fuente_oficial": null,
          "motivo": "Dosis oficial pendiente en la base clínica del auxiliar; no se inventa dosificación."
        },
        "regla_id": "r_rec_compuesto_demo",
        "justificacion": "Opción ficticia compatible en Prolog sin alergia ni interacción activa."
      }
    ],
    "descartados": [
      {
        "principio_activo": "betalactamico_demo",
        "categoria_descarte": "alergia",
        "motivo": "Paciente ficticio reporta alergia a penicilina con reactividad cruzada simulada.",
        "regla_id": "r_desc_alergia_betalactamico_demo"
      }
    ],
    "aviso_academico": "Simulación académica con medicamento ficticio; no sustituye prescripción médica."
  }
  ```

### 2.3 `verificar_interacciones(medicamentos)`

* **Entradas:**
  * `medicamentos`: `list[str]` (requerido, mínimo `2` medicamentos para evaluar pares; con `0` o `1` elemento devuelve `VALIDATION_ERROR`).
* **Salida:**
  * Evalúa todos los pares posibles en Prolog.
  * Si un medicamento o par carece de documentación oficial en los hechos cargados, lo reporta explícitamente en `pares_sin_fuente_suficiente` con `estado: "informacion_insuficiente"` (nunca afirma *"sin interacciones"* por ausencia de registro).
  ```json
  {
    "estado": "resultado_valido",
    "pares_con_interaccion": [
      {
        "medicamento_a": "warfarina",
        "medicamento_b": "ibuprofeno",
        "gravedad": "alta",
        "explicacion": "Incremento de riesgo hemorrágico gastrointestinal y sistémico.",
        "regla_id": "r_inter_warfarina_aine_demo"
      }
    ],
    "pares_sin_interaccion_documentada": [],
    "pares_sin_fuente_suficiente": [],
    "aviso_academico": "Verificación académica basada en hechos modelados; consultar profesional ante duda clínica."
  }
  ```

### 2.4 `revisar_existencias(medicamento, sucursal?)`

* **Entradas:**
  * `medicamento`: `str` (requerido, no vacío; puede ser nombre comercial o `principio_activo`).
  * `sucursal`: `str | None` (opcional; si se omite o es `null`, consulta todas las sucursales).
* **Comportamiento acordado:**
  * Con `sucursal`: consulta únicamente esa sucursal en `farmacia.vw_inventario_vigente` y retorna sus filas (`existencias` puede ser `0`).
  * Sin `sucursal`: consulta todas las sucursales en `farmacia.vw_inventario_vigente` con `ORDER BY producto_id, sucursal_id` **sin filtrar `existencias > 0` en el SQL**, conserva la evidencia de filas con `existencias == 0` (`sucursales_sin_existencias` y `total_filas_consultadas`) antes de filtrar `items` con `existencias > 0`, y distingue explícitamente: (a) stock `0` en todas las sucursales, (b) producto inexistente (`total_filas == 0`) y (c) servicio indisponible (`INVENTORY_UNAVAILABLE`).
  * Si `Base de datos` devuelve `truncado: true`, pagina de forma determinista por `(producto_id, sucursal_id)` hasta obtener `truncado: false` o declara explícitamente `resultado_parcial: true` si alcanza el límite de páginas.
  * Si existen múltiples `producto_id` o presentaciones distintas para el mismo principio activo/nombre, **nunca fusiona existencias**; devuelve cada presentación por separado e indica `requiere_precision: true` cuando corresponde.

### 2.5 `sugerir_alternativa(medicamento, sucursal, datos_del_paciente)`

* **Entradas:**
  * `medicamento`: `str` (requerido, fármaco no disponible o descartado).
  * `sucursal`: `str` (requerido, sucursal donde se requiere disponibilidad real).
  * `datos_del_paciente`: `object` (requerido) con exactamente los 6 campos del perfil clínico:
    ```json
    {
      "diagnostico": "dolor_fiebre_demo",
      "edad": 30,
      "peso_kg": 68.0,
      "embarazo": false,
      "alergias": ["penicilina"],
      "medicamentos_actuales": []
    }
    ```
* **Flujo obligatorio:**
  1. Python valida `medicamento`, `sucursal` y todos los campos de `datos_del_paciente`.
  2. Prolog evalúa qué alternativas equivalentes (mismo principio activo u otra clase terapéutica indicada para `diagnostico`) son seguras para ese perfil (y verifica que no exista alarma activa).
  3. Para las candidatas seguras, Medicina consulta `BASE_DATOS_MCP_URL` (`farmacia.vw_inventario_vigente`) filtrando `sucursal` y `existencias > 0`.
  4. Si Base de datos falla o vence timeout, responde `INVENTORY_UNAVAILABLE` sin declarar stock cero ni autorizar entrega sin existencias confirmadas.

### 2.6 Resources y Prompts

* **`medicina://enfermedades`:** devuelve la lista de enfermedades modeladas en Prolog con `enfermedad_id`, `nombre`, `origen` (`comun` | `ficticia`), `criterios_diagnostico` y `criterios_exclusion`.
* **`medicina://medicamentos/{principio_activo}`:** plantilla que retorna la ficha disponible para el `principio_activo` (`indicaciones`, `contraindicaciones`, `interacciones`, `dosis_referencia`, `requiere_receta`, `fuente` y aviso cuando un campo sigue pendiente de fuente oficial). Si no existe el principio activo, devuelve recurso no encontrado.
* **`medicina://signos-alarma`:** devuelve los signos de alarma configurados, `regla_id` asociada y `destino_referencia` (`medico` | `emergencias`).
* **`consulta_paciente(sintomas, edad, sucursal)`:** plantilla de instrucciones para que Robotín encadene `diagnosticar` → `recomendar_medicamento` → `revisar_existencias` → (si `existencias == 0`) `sugerir_alternativa`, pregunte explícitamente datos faltantes (`peso_kg`, `embarazo`, `alergias`, `medicamentos_actuales`) antes de concluir y cierre con el aviso académico.
* **`revisar_tratamiento(medicamentos_actuales)`:** plantilla para invocar `verificar_interacciones(medicamentos_actuales)` y presentar pares interactuantes, gravedad y advertencia cuando falten datos oficiales.

---

## 3. Separación explícita de los 6 estados obligatorios y seguridad

Toda respuesta de herramienta en Medicina distingue explícitamente su `estado` (y `error_code` cuando aplica) para que ni el agente ni la UI confundan falta de stock, falta de datos clínicos, error de validación o caída de servicio:

| Nº | Estado / Código | `estado` en JSON | Cuándo ocurre | Regla estricta de salida |
| --- | --- | --- | --- | --- |
| 1 | **Resultado válido / recomendación respaldada** | `"resultado_valido"` | Prolog encuentra compatibilidad/opción segura respaldada o Base de datos responde existencias. | Incluye `reglas_activadas` / `regla_id`, `aviso_academico` y dosis oficial **solo** si existe fuente verificada. |
| 2 | **Referencia prioritaria por alarma** | `"referencia_prioritaria"` | Prolog detecta al menos un signo de alarma en síntomas o cuadro clínico. | `requiere_referencia: true`, `destino_referencia: "medico"` o `"emergencias"`, **`recomendaciones: []`** (nunca sugiere medicamento). |
| 3 | **Sin resultados** | `"sin_resultados"` | Ninguna enfermedad/alternativa cumple criterios o `revisar_existencias` obtiene `0` filas / `0` unidades vigentes. | Distingue `"sin_coincidencias_clinicas"`, `"existencias_cero"` (una sucursal con `total_filas >= 1` y `existencias: 0`), `"existencias_cero_todas_sucursales"` (sin sucursal, `total_filas >= 1` y todas en `0`) y `"no_encontrado"` (`total_filas: 0`). |
| 4 | **Información insuficiente** | `"informacion_insuficiente"` | Falta fuente clínica oficial (dosis, contraindicación o interacción no documentada) o faltan hallazgos mínimos para diagnosticar. | Nunca equivale a autorización ni a *"libre de interacciones"*; solicita o reporta el dato faltante. |
| 5 | **Parámetros inválidos** | `"error_validacion"` (`error_code: "VALIDATION_ERROR"`) | `edad < 0` o `> 120`, `peso_kg <= 0`, listas vacías donde son obligatorias, menos de 2 fármacos en interacciones o tipos incorrectos. | Rechaza antes de invocar Prolog o SQL, indicando campo y motivo exactos. |
| 6 | **Inventario indisponible / Permiso denegado** | `"servicio_indisponible"` (`error_code: "INVENTORY_UNAVAILABLE"`) / `"permiso_denegado"` (`error_code: "FORBIDDEN_ROLE"` o HTTP `401`) | Timeout/error de conexión con `BASE_DATOS_MCP_URL`, o token inválido/rol `cliente`. | `INVENTORY_UNAVAILABLE` **nunca** se traduce a `existencias: 0`; `cliente` nunca recibe datos clínicos (`data_returned: false`). |

---

## 4. Interfaz de inventario acordada con Base de datos (`#2` y `#9`)

Medicina actúa como cliente MCP autenticado hacia Base de datos (`BASE_DATOS_MCP_URL`, puerto `8004/mcp`) en Streamable HTTP usando su **token de servicio**:

* **Identidad JWT del servicio Medicina:**
  * Firma: HS256 (`ROBOTIN_JWT_SECRET`), `iss = "robotin"`, `exp` máximo 5 minutos.
  * `sub = "svc-medicina"`, `rol = "farmaceutico"` (acordado en [base-datos.md §1](base-datos.md#1-transporte-autenticación-y-reglas-de-ejecución)).
  * `Origin`: `MEDICINA_SERVICE_ORIGIN` (configurado en `ALLOWED_ORIGINS` de Base de datos según [contracts/.env.example](.env.example)).
* **Vista y columnas consumidas:** Medicina llama `consultar(sql, limite)` **exclusivamente** sobre **`farmacia.vw_inventario_vigente`** (que toma el último registro por `(producto_id, sucursal_id)` según `MAX(fecha)` vía `DISTINCT ON`; nunca consulta `farmacia.inventario` ni suma snapshots históricos):
  * `producto_id` (`integer`), `producto` (`text`), `principio_activo` (`text`), `presentacion` (`text`), `requiere_receta` (`boolean`), `sucursal_id` (`integer`), `sucursal` (`text`), `region` (`text`), `estado_sucursal` (`text`), `fecha_vigencia` (`date`), `existencias` (`integer`).

### Reglas y casos de borde de la consulta de inventario

1. **Una sucursal (`sucursal != null`):** filtra por medicamento (`LOWER(producto) = LOWER(...) OR LOWER(principio_activo) = LOWER(...)`) y `LOWER(sucursal) = LOWER(...)` con `ORDER BY producto_id, sucursal_id`. Puede retornar `1` o más filas si hay múltiples presentaciones.
2. **Todas las sucursales sin filtrar `existencias > 0` en SQL (`sucursal == null`):** omite el filtro de sucursal y **mantiene intacto el `WHERE` sin excluir `existencias = 0`**, ordenando por `producto_id, sucursal_id`. Medicina conserva en `sucursales_sin_existencias` (y `total_filas_consultadas`) las coincidencias con `existencias == 0` antes de filtrar `items` con `existencias > 0`.
3. **Distinción obligatoria entre (a) stock cero en todas las sucursales, (b) producto inexistente y (c) servicio indisponible:**
   * **(a) Stock cero en todas las sucursales:** `Base de datos` retorna `total_filas >= 1` filas en `farmacia.vw_inventario_vigente`, pero todas tienen `existencias == 0`. Medicina devuelve `estado: "sin_resultados"`, `motivo: "existencias_cero_todas_sucursales"`, `items: []` y preserva `sucursales_sin_existencias` con su `fecha_vigencia` (en consulta de una sucursal usa `motivo: "existencias_cero"`).
   * **(b) Producto o sucursal inexistente:** `Base de datos` retorna `total_filas: 0`, `filas: []`. Medicina devuelve `estado: "sin_resultados"`, `motivo: "no_encontrado"`, `items: []` y `sucursales_sin_existencias: []` (nunca lo interpreta como stock cero confirmado de un producto existente).
   * **(c) Servicio indisponible (`BASE_DATOS_MCP_URL`):** cualquier fallo HTTP, error de conexión o timeout retorna `estado: "servicio_indisponible"`, `error_code: "INVENTORY_UNAVAILABLE"` y `disponible_servicio: false` (nunca se reporta como stock `0` ni como `no_encontrado`).
4. **Manejo explícito de `truncado: true` (límite `1..500` de `base-datos.md`):** conforme a [base-datos.md §2.3](base-datos.md#23-consultar-sql-string-limite-integer--100), si `Base de datos` devuelve `truncado: true`, Medicina **no** asume que recibió todas las sucursales ni declara ausencia de stock con una página incompleta:
   * **Paginación determinista:** usando el orden estable `ORDER BY producto_id, sucursal_id`, solicita las páginas siguientes mediante cursor `(producto_id, sucursal_id) > (ultimo_producto_id, ultimo_sucursal_id)` (o `OFFSET` acumulado sobre el mismo orden determinista) hasta obtener `truncado: false` (con tope configurable por llamada, por defecto `5` páginas).
   * **Resultado parcial explícito:** si alcanza el límite máximo de páginas configurado y `Base de datos` aún devuelve `truncado: true`, Medicina marca explícitamente `"resultado_parcial": true` y `"truncado": true` en la salida y advierte que pueden existir más sucursales o presentaciones fuera del rango recuperado.
5. **Ambigüedad de múltiples `producto_id` o `presentacion`:** cuando la búsqueda por nombre parcial o `principio_activo` devuelve más de un `producto_id` o más de una `presentacion`, Medicina **no suma ni fusiona existencias**; devuelve la lista desagregada por `(producto_id, producto, presentacion, sucursal)` con `requiere_precision: true`.
6. **Construcción segura de SQL:** Python normaliza y valida la entrada (longitud, caracteres permitidos, rechazo de palabras clave/delimitadores SQL) y escapa literales simples con expresiones exactas validadas; **nunca** concatena texto libre crudo del usuario ni del modelo directo en `sql`.

```sql
SELECT producto_id, producto, principio_activo, presentacion, requiere_receta,
       sucursal_id, sucursal, region, estado_sucursal, fecha_vigencia, existencias
FROM farmacia.vw_inventario_vigente
WHERE (LOWER(producto) = LOWER('acetaminofén') OR LOWER(principio_activo) = LOWER('paracetamol'))
  AND LOWER(sucursal) = LOWER('Zona 10')
ORDER BY producto_id, sucursal_id
```

---

## 5. Decisión abierta explícita: fuente clínica oficial pendiente

Conforme al acuerdo del Grupo 1 y a [farmacia.md](farmacia.md), el paquete inicial `base_datos_robotin_estudiantes_1` ya define en PostgreSQL:
* **`farmacia.enfermedad`:** `enfermedad_id`, `nombre`, `origen` (`comun` | `ficticia`), `sintomas`, `gravedad`.
* **`farmacia.producto_enfermedad`:** relación `producto_id` ↔ `enfermedad_id`.
* **`farmacia.producto`:** `producto_id`, `nombre`, `principio_activo`, `presentacion`, `categoria`, `precio_venta`, `costo`, `requiere_receta`.

**Permanece abierto y pendiente de la actualización del auxiliar (`base_datos_robotin_Calificación`):**
1. Si se entregarán tablas o archivos adicionales con **dosis oficiales por peso/edad**, **contraindicaciones explícitas** (edad mínima/máxima, embarazo, alergias) e **interacciones medicamento-medicamento**.
2. La política oficial sobre qué campos clínicos de los nuevos escenarios académicos deben tomarse como fuente aprobada en defensa.

**Política de diseño acordada para `#1` y `#5`:**
* **Prohibido** inventar dosis, autorizar medicamentos en embarazo/pediatría sin respaldo o asumir ausencia de interacciones cuando no exista regla/fuente verificada.
* Ante ausencia de fuente oficial en un campo clínico o posológico, Medicina devuelve obligatoriamente `estado: "informacion_insuficiente"` explicando qué dato documental falta.
* Para las pruebas unitarias e integración en `#1` y `#5`, todos los ejemplos clínicos y de catálogo se marcan con `"fixture_only": true` y permanecen aislados de los hechos oficiales del auxiliar para no contaminar la base real al cambiar el paquete en calificación.
