# Evidencia del video demostrativo · Robotín (`#27` · `RBT-M5-04`)

Video final grabado sobre el entorno real distribuido por Tailscale, con duración de **`5:14`** (cumple el máximo obligatorio de **`6:00`** minutos).

---

## 1. Datos de entrega del video

| Campo | Valor |
| --- | --- |
| **Issue** | `#27` (`RBT-M5-04`) |
| **Rama** | `docs/27-video-demostrativo-robotin` |
| **URL principal usada en la demo** | `http://100.105.61.66:8501` (Robotín PC4 por Tailscale) |
| **Modelos LLM mostrados** | **Ollama** (`qwen2.5:7b` local) y **Claude** (`claude-sonnet-5-6` vía API Key privada, no visible) |
| **Medio de alojamiento** | Google Drive (el archivo `.mp4` **no** se sube al repositorio Git) |
| **Enlace final** | <https://drive.google.com/file/d/1NmoWfas3veWpXLIwgG_Rvy7CWjCkqLeD/view?usp=sharing> |
| **Duración exacta** | **`5:14`**|
| **Audio / rótulos** | Narración de voz en español + rótulos breves en pantalla |
| **Prueba de acceso externo** | El enlace copiado de Drive abrió y empezó a reproducirse en una ventana privada de Brave sin sesión; el reproductor mostró **5:14**. |
| **Revisión cruzada (David o Bruce / Gahel)** | Pendiente de revisión audiovisual completa del equipo |

---

## 2. Matriz de cobertura de escenas (`PR2.pdf`)

| # | Escena / Requisito obligatorio | LLM | Estado | Observaciones |
| ---: | --- | --- | --- | --- |
| 1 | Inicio de sesión, **3 roles** (`Cliente`, `Farmacéutico`, `Gerente`) y selector de modelos | Ollama / Claude | Incluida | 5 tarjetas conectadas por Tailscale |
| 2 | Tarjeta **Medicina** con **encadenamiento** de herramientas y trazas | Claude | Incluida | `diagnosticar` → `recomendar_medicamento` → `revisar_existencias` |
| 3 | Tarjeta **Soporte / RAG** (cita válida + **pregunta trampa**) | Ollama | Incluida | `Acetaminofén` (`Q 10.00`) + producto inexistente sin inventar precio |
| 4 | Tarjeta **Base de datos** + **acceso denegado** real por rol | Ollama | Incluida | Consulta permitida vs intento de ventas / Marketing gerencial |
| 5 | Tarjeta **Citas** (disponibilidad, **confirmación al agendar y cancelación**) | Claude | Incluida | JWT + RLS + Google Calendar |
| 6 | **MCP Inspector** por Streamable HTTP (`tools`, `resources`, `prompts`) | — | Incluida | `:8003/mcp` / `:8004/mcp` con encabezado de token oculto |
| 7 | **Pipeline de Fase 2** parametrizado + reportes y artefactos | — | Incluida | `fase2/config.integrado.example.yaml`, 5 etapas reales y `manifest.json` |
| 8 | **Marketing real en Robotín** (`riesgo_abandono` + `productos_relacionados`) | Claude / Ollama | Incluida | Contraste de calidad (Claude responde mejor) y filtros de `cliente15` |
| 9 | **Versión activa, fecha de corte y cierre** | — | Incluida | `pc2-final-002` / `2026-11-29` / `es_fixture: false` / `sha256_verified: true` |

---

## 3. Verificación de seguridad y calidad

- [x] Duración total **`5:14`** (`<= 6:00` minutos).
- [x] Archivo `.mp4` alojado en Google Drive, fuera del repositorio Git.
- [x] El enlace exacto de Drive se abrió y reprodujo sin cuenta en Brave privado.
- [ ] Confirmar revisión completa (audio, legibilidad y ausencia de credenciales/tokens/correos reales) por parte de **David** (`@DavidVelasquez77`), **Bruce** (`@Carbonell-Castillo`) o **Gahel** (`@HHelado`).

---

## 4. Documentos relacionados

- Guion por escenas y responsables: [`docs/video/guion.md`](guion.md)
- Capturas GUI de referencia de Inspector y Robotín: [`docs/evidencias/inspector/`](../evidencias/inspector/) y [`docs/evidencias/robotin-ui/`](../evidencias/robotin-ui/)

## 5. Comprobación del enlace desde PC4

El 23 de diciembre de 2026, la vista autenticada de Drive mostraba acceso general para cualquier persona con el enlace. En Brave privado, la URL sin el sufijo de uso compartido devolvió «El archivo que solicitaste no existe». El enlace exacto copiado con **Copiar enlace**, incluido `?usp=sharing`, abrió el reproductor y permitió iniciar la reproducción sin cuenta. El reproductor mostró **5:14** también en la vista autenticada. Para la entrega, usa el enlace de la tabla.

Los **5:55** del guion eran el límite previsto del montaje. La duración del archivo publicado es **5:14**. Esta comprobación valida acceso, inicio de reproducción y duración. La revisión del audio, legibilidad y privacidad de todo el metraje queda a cargo del equipo.
