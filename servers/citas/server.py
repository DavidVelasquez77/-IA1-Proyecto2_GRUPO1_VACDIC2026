"""Servidor MCP de Citas: Streamable HTTP en /mcp, puerto 8005 (contracts/citas.md)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ResourceError
from mcp_types import CallToolResult, TextContent, ToolAnnotations

from .auth import CLAVE_SCOPE, AuthOriginMiddleware, Identidad
from .calendario import Calendario, CalendarioSimulado
from .config import Config, ConfigError, load_config
from .correos import DirectorioCorreos, DirectorioFijo
from .errores import CitasError
from .repositorio import Repositorio
from .servicio import CitasService

LECTURA = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)
ESCRITURA = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=True)


# Los recursos fijos son públicos para los tres roles (el middleware ya exigió un JWT válido)
# y solo leen agenda.servicio y agenda.horario_atencion, que no tienen datos de clientes.
LECTOR_CATALOGO = Identidad(sub="catalogo", rol="gerente")


class PromptError(ValueError):
    """Prompt no disponible para el rol de la identidad verificada."""


def identidad_actual(ctx: Context) -> Identidad:
    """Identidad que dejó AuthOriginMiddleware; sin ella no se atiende la llamada."""
    peticion = ctx.request_context.request
    identidad = getattr(getattr(peticion, "state", None), CLAVE_SCOPE, None)
    if not isinstance(identidad, Identidad):
        raise CitasError("FORBIDDEN_ROLE", "La llamada no trae una identidad verificada.")
    return identidad


def _resultado(ctx: Context, operacion: Callable[[Identidad], dict[str, Any]]) -> CallToolResult:
    """Ejecuta la operación y convierte CitasError en un resultado MCP con isError."""
    try:
        cuerpo = operacion(identidad_actual(ctx))
        es_error = False
    except CitasError as error:
        cuerpo = error.respuesta()
        es_error = True
    texto = json.dumps(cuerpo, ensure_ascii=False)
    return CallToolResult(content=[TextContent(type="text", text=texto)], structured_content=cuerpo, is_error=es_error)


def crear_servidor(citas: CitasService) -> MCPServer:
    mcp = MCPServer(
        "Robotin Citas",
        instructions="Citas de servicios de salud por sucursal. La identidad viene del JWT.",
        log_level="WARNING",
    )

    @mcp.tool(annotations=LECTURA)
    def listar_servicios(ctx: Context) -> CallToolResult:
        """Lista los servicios con duración, plazo de cancelación y sucursales que los atienden."""
        return _resultado(ctx, citas.listar_servicios)

    @mcp.tool(annotations=LECTURA)
    def consultar_disponibilidad(servicio: str, sucursal: str, fecha: str, ctx: Context) -> CallToolResult:
        """Espacios libres de un servicio en una sucursal y fecha (YYYY-MM-DD). No reserva."""
        return _resultado(ctx, lambda i: citas.consultar_disponibilidad(i, servicio, sucursal, fecha))

    @mcp.tool(annotations=LECTURA)
    def mis_citas(ctx: Context) -> CallToolResult:
        """Citas futuras confirmadas del cliente autenticado."""
        return _resultado(ctx, citas.mis_citas)

    @mcp.tool(annotations=LECTURA)
    def agenda_sucursal(sucursal: str, fecha: str, ctx: Context) -> CallToolResult:
        """Agenda del día de una sucursal, sin nombre ni correo de clientes."""
        return _resultado(ctx, lambda i: citas.agenda_sucursal(i, sucursal, fecha))

    @mcp.tool(annotations=ESCRITURA)
    def agendar_cita(
        servicio: str, sucursal: str, inicio: str, ctx: Context, cliente_id: int | None = None
    ) -> CallToolResult:
        """Reserva una cita. Requiere confirmación explícita del usuario antes de llamarla.

        Si el servidor tiene invitaciones activas, al reservar se envía una invitación de
        calendario al correo registrado del cliente; la confirmación debe mencionarlo.
        """
        return _resultado(ctx, lambda i: citas.agendar_cita(i, servicio, sucursal, inicio, cliente_id))

    @mcp.tool(annotations=ESCRITURA)
    def cancelar_cita(cita_id: int, ctx: Context) -> CallToolResult:
        """Cancela una cita confirmada dentro del plazo del servicio. Requiere confirmación."""
        return _resultado(ctx, lambda i: citas.cancelar_cita(i, cita_id))

    @mcp.tool(annotations=ESCRITURA)
    def registrar_asistencia(cita_id: int, asistio: bool, ctx: Context) -> CallToolResult:
        """Registra si el cliente asistió a una cita ya iniciada de su sucursal. Requiere confirmación."""
        return _resultado(ctx, lambda i: citas.registrar_asistencia(i, cita_id, asistio))

    @mcp.resource("citas://servicios", mime_type="application/json")
    def recurso_servicios() -> str:
        """Catálogo de servicios con horarios por sucursal y día ISO."""
        return json.dumps(citas.catalogo(LECTOR_CATALOGO), ensure_ascii=False)

    @mcp.resource("citas://politica-cancelacion", mime_type="text/markdown")
    def recurso_politica() -> str:
        """Regla de cancelación y plazos por servicio."""
        return citas.politica_cancelacion(LECTOR_CATALOGO)

    @mcp.resource("citas://agenda/{sucursal}/{fecha}", mime_type="application/json")
    def recurso_agenda(sucursal: str, fecha: str, ctx: Context) -> str:
        """Mismo contenido y alcance que agenda_sucursal."""
        return json.dumps(_recurso(ctx, lambda i: citas.agenda_sucursal(i, sucursal, fecha)), ensure_ascii=False)

    @mcp.prompt()
    def agendar_guiado(servicio: str, ctx: Context) -> str:
        """Guía para reservar una cita paso a paso."""
        _exigir_prompt(ctx, {"cliente", "farmaceutico"})
        return (
            f"Ayuda a reservar el servicio «{servicio}». Pasos: 1) llama a listar_servicios para confirmar el servicio; "
            "2) pide la sucursal y la fecha; 3) llama a consultar_disponibilidad; 4) propone hasta tres espacios "
            "devueltos por la herramienta; 5) pide al usuario que elija uno y muestra el resumen. "
            "En Robotín, llama a agendar_cita para preparar la solicitud con el horario elegido y pide que use "
            "el botón Confirmar acción de la interfaz. La llamada queda pendiente hasta esa confirmación. "
            "En otro cliente, obtén confirmación explícita antes de ejecutar la escritura. No afirmes que está "
            "reservada hasta recibir el resultado del servidor. Nunca inventes horarios. A un cliente nunca "
            "le pidas su cliente_id: viene de su sesión."
        )

    @mcp.prompt()
    def resumen_agenda(sucursal: str, fecha: str, ctx: Context) -> str:
        """Guía para resumir la agenda de una sucursal en una fecha."""
        _exigir_prompt(ctx, {"farmaceutico", "gerente"})
        return (
            f"Consulta la agenda de la sucursal {sucursal} para {fecha} con agenda_sucursal o el recurso "
            f"citas://agenda/{sucursal}/{fecha}. Resume las citas por servicio, asistencias y cancelaciones. "
            "Para informar espacios libres, consulta listar_servicios y luego consultar_disponibilidad para cada "
            "servicio pertinente en esa sucursal y fecha. Usa únicamente los espacios devueltos; si no puedes "
            "verificarlos, indícalo. No deduzcas disponibilidad de la ausencia de citas. Usa solo identificadores "
            "de la agenda; no pidas ni muestres nombres, correos ni otros datos personales."
        )

    return mcp


def _recurso(ctx: Context, operacion: Callable[[Identidad], Any]) -> Any:
    try:
        return operacion(identidad_actual(ctx))
    except CitasError as error:
        raise ResourceError(json.dumps(error.respuesta(), ensure_ascii=False)) from None


def _exigir_prompt(ctx: Context, roles: set[str]) -> None:
    try:
        identidad = identidad_actual(ctx)
    except CitasError as error:
        raise PromptError(error.mensaje) from None
    if identidad.rol not in roles:
        raise PromptError(json.dumps(CitasError("FORBIDDEN_ROLE").respuesta(), ensure_ascii=False))


def crear_calendario(config: Config) -> Calendario:
    if config.calendar_mode == "google":
        from .calendario_google import CalendarioGoogle

        return CalendarioGoogle.desde_archivo(config.google_credentials_file, config.calendar_timeout_s)
    if config.calendar_mode == "oauth":
        from .calendario_oauth import CalendarioGoogleOAuth

        return CalendarioGoogleOAuth.desde_archivo(config.oauth_token_file, config.calendar_timeout_s)
    return CalendarioSimulado()


def crear_directorio(config: Config) -> DirectorioCorreos | None:
    """Correos solo si las invitaciones están activas; el archivo vive fuera del repositorio."""
    if not config.invitaciones:
        return None
    return DirectorioFijo.desde_archivo(config.correos_file)


def crear_app(config: Config, servicio: CitasService | None = None) -> Any:
    """App ASGI protegida con JWT y Origin; sin estado entre peticiones."""
    if servicio is None:
        # El lock por sucursal y día se retiene mientras se llama a Google (hasta 3 llamadas con timeout).
        espera_ms = int((config.calendar_timeout_s * 3 + 5) * 1000)
        repositorio = Repositorio(config.database_url, statement_timeout_ms=espera_ms + 10000, lock_timeout_ms=espera_ms)
        servicio = CitasService(config, repositorio, crear_calendario(config), correos=crear_directorio(config))
    # Origin lo valida AuthOriginMiddleware contra ALLOWED_ORIGINS; el host lo fija el despliegue.
    app = crear_servidor(servicio).streamable_http_app(
        streamable_http_path="/mcp", stateless_http=True, host=config.host, transport_security=_seguridad_transporte()
    )
    return AuthOriginMiddleware(app, config.jwt_secret, config.allowed_origins)


def _seguridad_transporte():
    from mcp.server.transport_security import TransportSecuritySettings

    return TransportSecuritySettings(enable_dns_rebinding_protection=False)


def main() -> None:
    import uvicorn

    try:
        config = load_config()
    except ConfigError as error:
        raise SystemExit(f"Configuración de Citas incompleta: {error}") from None
    try:
        app = crear_app(config)
    except (OSError, ValueError) as error:
        # Archivos de credenciales o correos ausentes o mal formados; no se imprime su contenido.
        raise SystemExit(f"No se pudo preparar Citas: {error}") from None
    invitaciones = "con invitaciones" if config.invitaciones else "sin invitaciones"
    print(f"MCP Citas en http://{config.host}:{config.port}/mcp (calendario: {config.calendar_mode}, {invitaciones})")
    uvicorn.run(app, host=config.host, port=config.port, log_level="warning")


if __name__ == "__main__":
    main()
