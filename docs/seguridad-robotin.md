# Seguridad del agente y contenido MCP

## Controles

- La sesión autenticada determina el rol. El gateway vuelve a comprobar permisos antes de cada llamada y los servidores aplican sus propios controles.
- Los nombres, descripciones y esquemas expuestos al modelo proceden del catálogo local revisado en `robotin/tool_catalog.json`. El servidor remoto no puede cambiar esas instrucciones mediante metadatos.
- El gateway valida argumentos contra el esquema local, rechaza campos adicionales y limita el tamaño de la solicitud. La tarjeta y la herramienta quedan fijadas por el backend.
- Los resultados MCP se entregan como datos identificados por su origen, con límite de tamaño. Los prompts y recursos permanecen fuera de las instrucciones del sistema.
- Antes de enviar mensajes al modelo se ocultan credenciales configuradas, tokens reconocibles y correos. Los patrones cubren casos conocidos y requieren revisión para datos privados nuevos.
- Las escrituras requieren confirmación desde la interfaz, vinculada a la sesión y los argumentos, con vencimiento y un solo uso.

## Verificación

Desde la raíz del repositorio, con las dependencias de Robotín instaladas, ejecutar

```text
python -m unittest discover -s tests -p "test_robotin_security.py" -v
python -m unittest discover -s tests -p "test_robotin*.py" -v
```

Las pruebas incluyen metadatos hostiles, resultados con instrucciones falsas, suplantación de rol, intentos de confirmar escrituras desde el modelo, argumentos inesperados y filtrado de credenciales.

## Mantenimiento y límites

Cuando cambie un contrato MCP, revisar sus esquemas y descripciones antes de actualizar el catálogo local, ejecutar las pruebas y comprobar una llamada real. El catálogo inicial se contrastó con `docs/catalogo-mcp.json` y la matriz de roles.

El modelo todavía puede interpretar incorrectamente texto hostil y solicitar lecturas que su rol permita. Los filtros de texto no detectan todos los datos sensibles. Mantener mínimos los permisos, revisar las trazas y limitar la información enviada a proveedores externos. La clave HS256 compartida permite firmar tokens a quienes la poseen, por lo que debe mantenerse privada y ser suficientemente aleatoria. Para un despliegue de mayor riesgo conviene separar la emisión y verificación con claves asimétricas y definir alcances por servicio.
