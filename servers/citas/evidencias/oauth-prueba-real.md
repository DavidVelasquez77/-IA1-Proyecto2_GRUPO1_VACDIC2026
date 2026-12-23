# Evidencia #31 · Invitación y cancelación con un calendario OAuth de prueba

Prueba del 20 de diciembre de 2026 en PC3. Se usaron la cuenta de prueba autorizada con `python -m servers.citas.oauth_autorizar` y el calendario «Sucursal Demo 1». Había invitaciones activas (`CITAS_INVITACIONES=si`) con `CITAS_RECORDATORIO_MIN=60`. La base de Citas fue local, con el esquema de prueba y `db/citas.sql`. Los correos, IDs de calendario y tokens están ocultos o se omiten.

## 1. Reserva confirmada con invitación

`agendar_cita` como cliente 15 (`toma_presion`, sucursal 1):

```json
{"estado": "confirmada", "cita_id": 1, "cliente_id": 15, "servicio_id": "toma_presion", "sucursal_id": 1,
 "sucursal": "Sucursal Demo Centro", "inicio": "2026-12-22T08:00:00-06:00", "fin": "2026-12-22T08:15:00-06:00",
 "calendar_sincronizado": true, "invitacion": {"estado": "enviada", "recordatorio_min": 60}}
```

Evento leído con `events.get` en el calendario de la sucursal:

| Campo | Valor |
| --- | --- |
| Eventos de la cita | 1 (ID determinista de la cita 1) |
| `status` | `confirmed` |
| `summary` | `Cita Robotín: Toma de presión arterial` |
| `attendees` | 1 invitado (el correo de prueba del cliente), `responseStatus: needsAction` |
| `reminders` | `useDefault: false`, `email` y `popup` a 60 minutos |

El buzón de prueba recibió **una sola** invitación:

![Invitación recibida en el buzón de prueba](13-citas-invitacion.jpg)

## 2. Cancelación

`cancelar_cita(cita_id=1)` como cliente 15:

```json
{"estado": "cancelada", "cita_id": 1, "calendar_sincronizado": true}
```

* `events.get` ya no devuelve un evento activo para la cita.
* `mis_citas` del cliente 15 queda en `sin_resultados`.
* El buzón de prueba recibió el aviso de cancelación (`sendUpdates=all`):

![Aviso de cancelación recibido en el buzón de prueba](12-citas-cancelada.jpg)

## 3. Qué se puede comprobar sobre el recordatorio

El recordatorio de 60 minutos queda guardado en el evento de la cuenta organizadora, como muestra la tabla de la sección 1. Google no impone esos recordatorios al invitado: el cliente recibe los de su propio calendario cuando acepta o agrega el evento. Gmail muestra «Este evento aún no está en tu calendario» porque el remitente era nuevo para el buzón de prueba.
