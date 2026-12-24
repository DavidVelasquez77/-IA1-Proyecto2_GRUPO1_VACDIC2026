# Guion del video demostrativo · Robotín (`#27` · `RBT-M5-04`)

**Proyecto:** Robotín · Inteligencia Artificial 1 (USAC, Grupo 1, Diciembre 2026)  
**Rama:** `docs/27-video-demostrativo-robotin`  
**Duración máxima obligatoria (`PR2.pdf`):** **6:00 minutos** (objetivo de edición: **5:45–5:55**)  
**Formato:** Narración de voz clara + rótulos breves en pantalla (sin exponer contraseñas, tokens JWT, claves API de Anthropic, correos reales ni rutas privadas).  
**URL principal de Robotín (PC4 por Tailscale):** `http://100.105.61.66:8501`

Los tiempos de las escenas son los del guion de edición. El [archivo final verificado](evidencia.md) dura **5:14**.

---

## 1. Arquitectura, dos modelos LLM y responsables por escena

Al estar los cuatro equipos unidos en la red privada de **Tailscale** (`taile87106.ts.net`), el recorrido completo se graba desde una sola PC conectando a los servicios reales. Además, Robotín integra un **selector en vivo entre dos proveedores LLM** en su interfaz (`robotin/app.py`): **Ollama local (`qwen2.5:7b`)** y **Claude vía API Key (`claude-sonnet-5-6`)** (la clave API vive solo en el entorno privado de PC4 y nunca se muestra). En la demo se alterna entre ambos para evidenciar que **Claude ofrece respuestas mucho más precisas, mejor encadenamiento y redacción**, mientras Ollama permite operar localmente sin costo de API.

| Escena | Tiempo | Qué se muestra | Proveedor LLM | Responsable del componente |
| --- | --- | --- | --- | --- |
| 1. Presentación, 3 roles y selector LLM | `0:00–0:32` | Panel con las 5 tarjetas en línea por Tailscale, selector **Ollama / Claude** e inicio de sesión para **Cliente**, **Farmacéutico** y **Gerente** | — | David (PC4 · Robotín) |
| 2. Medicina (encadenamiento + trazas) | `0:32–1:12` | Como `farm.zona10`: consulta ficticia con síntomas, edad, peso y sucursal que encadena `diagnosticar` → `recomendar_medicamento` → `revisar_existencias` (panel de trazas visible) | **Claude** | Gahel (PC1 · Medicina) + Diego (PC2 · Inventario) |
| 3. Soporte / RAG (cita + pregunta trampa) | `1:12–1:46` | Pregunta válida con precio exacto (`Acetaminofén` `Q 10.00`, citando catálogo) y pregunta trampa (producto inexistente donde no inventa precio) | **Ollama** | Gahel (PC1 · Soporte) |
| 4. Base de datos + Acceso denegado | `1:46–2:22` | Consulta permitida al catálogo público; luego como `cliente15`, intento de leer ventas / herramienta gerencial de Marketing mostrando rechazo real en las 3 capas | **Ollama** | Diego (PC2 · BD / `roles.sql` / Marketing) |
| 5. Citas (agendar y cancelar) | `2:22–3:12` | Como `cliente15`: consultar disponibilidad, diálogo de confirmación al agendar y cancelación posterior (JWT + RLS + Google Calendar) | **Claude** | Bruce (PC3 · Citas) |
| 6. MCP Inspector | `3:12–3:45` | Base de datos (`:8004/mcp`) y/o Marketing (`:8003/mcp`) por Streamable HTTP mostrando listas de `tools`, `resources` y `prompts` (token oculto) | — | Diego (PC2) · Apoyo Fase 1: David |
| 7. Pipeline de Fase 2 | `3:45–4:25` | Ejecución/configuración parametrizada (`fase2/config.integrado.example.yaml`, 5 etapas reales), reportes HTML y artefactos (`model.onnx`, `reglas.json`, `manifest.json`) | — | Bruce (`#22`) + David (`#23`/`#33`) + Gahel (`#18`/`#32`) + Diego (`#19`) |
| 8. Modelos reales + contraste Ollama vs Claude | `4:25–5:28` | `riesgo_abandono` / `clientes_en_riesgo` como `gerente` (**Claude** — destacando mayor claridad y seguimiento) y `productos_relacionados` como `cliente15` (**Ollama** o **Claude**, excluyendo receta/sin stock) | **Claude** y **Ollama** | Diego (PC2 · Marketing `#20`) + David (PC4 · Robotín) |
| 9. Versión activa y cierre | `5:28–5:55` | `/healthz` o `marketing://modelos/abandono` confirmando `pc2-final-002`, `fecha_corte = 2026-11-29`, `es_fixture: false` y `sha256_verified: true`; cierre | — | Diego (PC2) |

---

## 2. Mapeo contra los requisitos de `PR2.pdf` y la tabla de evaluación

| # | Requisito obligatorio (tabla `PR2.pdf`) | Escena | Cubierto |
| ---: | --- | --- | --- |
| 1 | Duración máxima **6 minutos** | Guion hasta `5:55`. Video publicado `5:14`. | Sí |
| 2 | Los **tres roles** (`Cliente`, `Farmacéutico`, `Gerente`) | Escena 1 (`0:00–0:32`) | Sí |
| 3 | **Una pregunta por cada una de las 5 tarjetas** | Escenas 2, 3, 4, 5 y 8 | Sí |
| 4 | **Una pregunta que encadena herramientas** (con trazas) | Escena 2 (`0:32–1:12`) | Sí |
| 5 | **Una pregunta trampa** (sin inventar precios/datos) | Escena 3 (`1:12–1:46`) | Sí |
| 6 | **Una cita agendada y cancelada** (con confirmación) | Escena 5 (`2:22–3:12`) | Sí |
| 7 | **Un acceso denegado** real por rol | Escena 4 (`1:46–2:22`) | Sí |
| 8 | **Un servidor en MCP Inspector** (`tools`, `resources`, `prompts`) | Escena 6 (`3:12–3:45`) | Sí |
| 9 | **El pipeline de la Fase 2** (parametrizado + reportes/artefactos) | Escena 7 (`3:45–4:25`) | Sí |
| 10 | **Consulta de riesgo de abandono y de productos relacionados en Robotín** (versión/corte y filtros) | Escenas 8 y 9 (`4:25–5:55`) | Sí |
| + | *Extra implementado:* **Comparación de 2 modelos LLM** (Ollama local vs Claude API Key) | Escenas 1, 2, 3, 5 y 8 | Sí |

---

## 3. Otros opcionales (solo si sobran segundos bajo 6:00)

1. Invitaciones/recordatorios con **Google Calendar OAuth** en Citas (2–4 s en Escena 5).
2. **Memoria persistente por usuario** en Robotín (`robotin/memory.py`).
3. **Órdenes de compra CSV por proveedor** (`#32`) y comparación **SARIMA** (`#33`) mencionados brevemente en Escena 7.

---

## 4. Checklist de seguridad antes de subir el video

- [ ] No se muestran contraseñas, `ROBOTIN_JWT_SECRET`, tokens JWT ni la **API Key de Anthropic/Claude**.
- [ ] No aparecen correos personales reales, IDs privados de Google Calendar ni rutas sensibles locales.
- [ ] Todos los casos clínicos, clientes y citas usan únicamente datos ficticios del paquete de prueba.
- [ ] El archivo `.mp4` **no** se sube al repositorio Git (se aloja en Google Drive con acceso de lectura para el evaluador).
- [ ] Duración final verificada `<= 6:00` y audio/zoom legibles.
