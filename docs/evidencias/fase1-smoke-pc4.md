# Verificación distribuida desde PC4 · 21 de diciembre de 2026

- Login real con cuentas de prueba de cliente, farmacéutico y gerente mediante Farmacia.
- Medicina, Soporte, Marketing y Base de datos respondieron al descubrimiento MCP. Citas no respondió durante esta pasada: PC3 estaba apagada, según su responsable, y Tailscale la mostraba desconectada.
- Como cliente se verificó `base_datos.listar_vistas` y el bloqueo de `explicar_consulta` por permisos. La consulta real de Medicina a inventario devolvió 78 unidades de acetaminofén en Zona 10.
- Con el servidor actualizado de Medicina, la referencia de ibuprofeno quedó deshabilitada para la prueba de 12 años y habilitada para la de 30; la ficha incluyó el enlace DailyMed.
- Se forzó una URL local cerrada para Soporte. Las otras tarjetas disponibles siguieron respondiendo. Al restaurar la URL real, Soporte volvió a estar en línea. Citas permaneció desconectada durante esta prueba.
- La prueba anterior de reserva y cancelación en el calendario aislado de PC3 está documentada en [la guía distribuida](../arquitectura-distribuida.md). Para repetirla o verificar las cinco tarjetas simultáneamente, Bruce debe encender PC3 y levantar Citas.

No se guardaron credenciales ni tokens. La prueba de caída forzó una URL en el cliente, sin apagar servicios de los compañeros.
