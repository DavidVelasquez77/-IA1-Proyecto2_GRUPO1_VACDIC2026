# Manual de usuario de Robotín

Proyecto 2 · Grupo 1

## 1. Abrir Robotín

El equipo responsable debe tener Farmacia, Citas y las cinco tarjetas disponibles en la red privada. En PC4 se configura el archivo de entorno privado siguiendo la [guía de red](arquitectura-distribuida.md). Las contraseñas de las cuentas de prueba se comparten por un canal privado.

Con Docker Desktop iniciado, desde la raíz del repositorio en PowerShell se puede levantar Robotín con la configuración real ya preparada.

```powershell
$envFile = Join-Path $env:LOCALAPPDATA 'Robotin\issue12.env'
docker compose --env-file $envFile -f robotin/compose.pc4.yml up -d --build --no-deps robotin
```

Abra [http://localhost:8501](http://localhost:8501). Si no abre, revise que Docker esté activo y consulte la guía de red. Para detener Robotín conserve los volúmenes de memoria y auditoría.

```powershell
docker compose --env-file $envFile -f robotin/compose.pc4.yml stop robotin
```

## 2. Iniciar sesión

Escriba el usuario y contraseña de prueba y pulse **Iniciar sesión**. Las cuentas ficticias de referencia son cliente15, farm.zona1 y gerente. Use la contraseña vigente del paquete de Farmacia. El panel lateral muestra el estado de cada tarjeta. Puede pulsar **Actualizar estado** después de que un compañero vuelva a levantar su servicio.

![Pantalla de inicio de sesión](evidencias/robotin-ui/01-login.png)

## 3. Consultar según el rol

| Rol | Ejemplos de consultas |
| --- | --- |
| Cliente | Buscar productos y precios, consultar políticas, ver productos relacionados y gestionar sus propias citas. |
| Farmacéutico | Consultar Medicina, revisar existencias, consultar Soporte y Base de datos según permisos y gestionar las citas de su sucursal. |
| Gerente | Consultar Medicina, Soporte, Marketing y vistas autorizadas. Puede consultar la agenda según permisos. |

La interfaz muestra las tarjetas y capacidades disponibles para la sesión. El cliente no puede consultar ventas ni citas de otra persona. Los ejemplos médicos son ejercicios académicos y requieren revisión profesional para cualquier uso real.

![Panel de cliente](evidencias/robotin-ui/02-panel-cliente.png)

![Panel de farmacéutico](evidencias/robotin-ui/02-panel-farmaceutico.png)

![Panel de gerente](evidencias/robotin-ui/02-panel-gerente.png)

## 4. Usar el chat y los recursos

Escriba una pregunta en **Chat** y envíela. Robotín elige la herramienta autorizada. Por ejemplo, como cliente puede pedir que liste los servicios de citas. Abra **Trazas de herramientas** para consultar la tarjeta, la operación, el resultado y el tiempo.

En **Recursos y plantillas MCP** seleccione un recurso permitido. Para una plantilla complete los campos y pulse **Consultar plantilla**. En **Prompts MCP** seleccione un prompt, complete los argumentos requeridos y pulse **Cargar prompt como contexto**. El contenido se usa en el siguiente turno del chat.

![Panel de recursos](evidencias/robotin-ui/03-recursos-prompts.png)

![Formulario de prompts](evidencias/robotin-ui/04-prompts.png)

Si el modelo excede el tiempo de espera configurado, Robotín informa el fallo y permite volver a intentar. El límite se ajusta con ROBOTIN_TURN_TIMEOUT_SECONDS. Si una tarjeta está caída, revise su estado en la barra lateral. Las demás tarjetas pueden seguir disponibles. Ante un error de una escritura con resultado incierto, compruebe el estado en el servidor antes de repetirla.

## 5. Agendar y cancelar una cita

1. Inicie sesión como cliente y consulte los servicios y horarios disponibles.
2. Solicite un servicio, sucursal y fecha disponibles en el chat.
3. Revise los datos en **Confirmación requerida**. Pulse **Confirmar acción** para enviar la reserva o **Cancelar** para descartar la solicitud pendiente.
4. Consulte sus citas para verificar la reserva. Para cancelarla, solicite la cancelación de su propia cita y confirme la acción correspondiente.

Las invitaciones de Google Calendar dependen de la configuración OAuth de PC3. Para la demostración use el calendario de prueba autorizado por el equipo.

## 6. Reindexar el catálogo

Con el servidor de Soporte preparado para la carpeta autorizada, inicie sesión como gerente y solicite reindexar el catálogo. Revise los argumentos y confirme la acción. Consulte después un producto del catálogo actualizado. La [guía de Soporte](../servers/soporte/README.md) explica las rutas permitidas y el procedimiento con Docker o CLI.

## 7. Ejecutar el pipeline con una base nueva

La Fase 2 se ejecuta fuera de la interfaz. Configure el acceso de solo lectura a la base de prueba y las rutas de salida en una copia local de la configuración del pipeline. Valide la configuración antes de ejecutar. Consulte los comandos y las condiciones de cada etapa en la [guía de Fase 2](../fase2/README.md). No incluya credenciales en archivos versionados.

## 8. Cerrar sesión

Pulse **Cerrar sesión** en la barra lateral. El historial de texto permitido puede recuperarse al volver a entrar con la misma identidad. Los contenidos de herramientas y recursos quedan excluidos de la memoria persistente según la política documentada en [Robotín](../robotin/README.md).
