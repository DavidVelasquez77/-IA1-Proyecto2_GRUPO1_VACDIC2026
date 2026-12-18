"""Servidor MCP de Citas: Streamable HTTP en /mcp, puerto 8005 (contracts/citas.md)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from fastmcp import FastMCP
from fastmcp.exceptions import PromptError, ResourceError
from fastmcp.server.dependencies import get_http_request
from fastmcp.tools import ToolResult
from mcp.types import TextContent

from .auth import CLAVE_SCOPE, AuthOriginMiddleware, Identidad
from .calendario import Calendario, CalendarioSimulado
from .config import Config, load_config
from .errores import CitasError
from .repositorio import Repositorio
from .servicio import CitasService

LECTURA = {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}
ESCRITURA = {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": True}


def identidad_actual() -> Identidad:
    """Identidad que dejó AuthOriginMiddleware; sin ella no se atiende la llamada."""
    identidad = getattr(get_http_request().state, CLAVE_SCOPE, None)
    if not isinstance(identidad, Identidad):
        raise CitasError("FORBIDDEN_ROLE", "La llamada no trae una identidad verificada.")
    return identidad


def _resultado(operacion: Callable[[Identidad], dict[str, Any]]) -> ToolResult:
    """Ejecuta la operación y convierte CitasError en un resultado MCP con isError."""
    try:
        cuerpo = operacion(identidad_actual())
        es_error = False
    except CitasError as error:
        cuerpo = error.respuesta()
        es_error = True
    texto = json.dumps(cuerpo, ensure_ascii=False)
    return ToolResult(content=[TextContent(type="text", text=texto)], structured_content=cuerpo, is_error=es_error)


def crear_servidor(citas: CitasService) -> FastMCP:
    mcp = FastMCP("Robotin Citas", instructions="Citas de servicios de salud por sucursal. La identidad viene del JWT.")

    @mcp.tool(annotations=LECTURA, output_schema=None)
    def listar_servicios() -> ToolResult:
        """Lista los servicios con duración, plazo de cancelación y sucursales que los atienden."""
        return _resultado(citas.listar_servicios)

    @mcp.tool(annotations=LECTURA, output_schema=None)
    def consultar_disponibilidad(servicio: str, sucursal: str, fecha: str) -> ToolResult:
        """Espacios libres de un servicio en una sucursal y fecha (YYYY-MM-DD). No reserva."""
        return _resultado(lambda i: citas.consultar_disponibilidad(i, servicio, sucursal, fecha))

    @mcp.tool(annotations=LECTURA, output_schema=None)
    def mis_citas() -> ToolResult:
        """Citas futuras confirmadas del cliente autenticado."""
        return _resultado(citas.mis_citas)

    @mcp.tool(annotations=LECTURA, output_schema=None)
    def agenda_sucursal(sucursal: str, fecha: str) -> ToolResult:
        """Agenda del día de una sucursal, sin nombre ni correo de clientes."""
        return _resultado(lambda i: citas.agenda_sucursal(i, sucursal, fecha))

    @mcp.tool(annotations=ESCRITURA, output_schema=None)
    def agendar_cita(servicio: str, sucursal: str, inicio: str, cliente_id: int | None = None) -> ToolResult:
        """Reserva una cita. Requiere confirmación explícita del usuario antes de llamarla."""
        return _resultado(lambda i: citas.agendar_cita(i, servicio, sucursal, inicio, cliente_id))

    @mcp.tool(annotations=ESCRITURA, output_schema=None)
    def cancelar_cita(cita_id: int) -> ToolResult:
        """Cancela una cita confirmada dentro del plazo del servicio. Requiere confirmación."""
        return _resultado(lambda i: citas.cancelar_cita(i, cita_id))

    @mcp.tool(annotations=ESCRITURA, output_schema=None)
    def registrar_asistencia(cita_id: int, asistio: bool) -> ToolResult:
        """Registra si el cliente asistió a una cita ya iniciada de su sucursal. Requiere confirmación."""
        return _resultado(lambda i: citas.registrar_asistencia(i, cita_id, asistio))

    @mcp.resource("citas://servicios", mime_type="application/json")
    def recurso_servicios() -> str:
        """Catálogo de servicios con horarios por sucursal y día ISO."""
        return json.dumps(_recurso(citas.catalogo), ensure_ascii=False)

    @mcp.resource("citas://politica-cancelacion", mime_type="text/markdown")
    def recurso_politica() -> str:
        """Regla de cancelación y plazos por servicio."""
        return _recurso(citas.politica_cancelacion)

    @mcp.resource("citas://agenda/{sucursal}/{fecha}", mime_type="application/json")
    def recurso_agenda(sucursal: str, fecha: str) -> str:
        """Mismo contenido y alcance que agenda_sucursal."""
        return json.dumps(_recurso(lambda i: citas.agenda_sucursal(i, sucursal, fecha)), ensure_ascii=False)

    @mcp.prompt()
    def agendar_guiado(servicio: str) -> str:
        """Guía para reservar una cita paso a paso."""
        _exigir_prompt({"cliente", "farmaceutico"})
        return (
            f"Ayuda a reservar el servicio «{servicio}». Pasos: 1) llama a listar_servicios para confirmar el servicio; "
            "2) pide la sucursal y la fecha; 3) llama a consultar_disponibilidad; 4) propone hasta tres espacios "
            "devueltos por la herramienta; 5) muestra un resumen y pide confirmación explícita; 6) solo entonces llama "
            "a agendar_cita. Nunca inventes horarios. A un cliente nunca le pidas su cliente_id: viene de su sesión."
        )

    @mcp.prompt()
    def resumen_agenda(sucursal: str, fecha: str) -> str:
        """Guía para resumir la agenda de una sucursal en una fecha."""
        _exigir_prompt({"farmaceutico", "gerente"})
        return (
            f"Lee el recurso citas://agenda/{sucursal}/{fecha} y resume: citas por servicio, espacios libres, "
            "asistencias registradas y cancelaciones. Usa solo los identificadores de la agenda; no pidas ni muestres "
            "nombres, correos ni otros datos personales."
        )

    return mcp


def _recurso(operacion: Callable[[Identidad], Any]) -> Any:
    try:
        return operacion(identidad_actual())
    except CitasError as error:
        raise ResourceError(json.dumps(error.respuesta(), ensure_ascii=False)) from None


def _exigir_prompt(roles: set[str]) -> None:
    try:
        identidad = identidad_actual()
    except CitasError as error:
        raise PromptError(error.mensaje) from None
    if identidad.rol not in roles:
        raise PromptError(json.dumps(CitasError("FORBIDDEN_ROLE").respuesta(), ensure_ascii=False))


def crear_calendario(config: Config) -> Calendario:
    if config.calendar_mode == "google":
        from .calendario_google import CalendarioGoogle

        return CalendarioGoogle.desde_archivo(config.google_credentials_file, config.calendar_timeout_s)
    return CalendarioSimulado()


def crear_app(config: Config, servicio: CitasService | None = None) -> Any:
    """App ASGI protegida con JWT y Origin; sin estado entre peticiones."""
    if servicio is None:
        servicio = CitasService(config, Repositorio(config.database_url), crear_calendario(config))
    app = crear_servidor(servicio).http_app(path="/mcp", transport="http", stateless_http=True, host_origin_protection=None)
    return AuthOriginMiddleware(app, config.jwt_secret, config.allowed_origins)


def main() -> None:
    import uvicorn

    config = load_config()
    print(f"MCP Citas en http://{config.host}:{config.port}/mcp (calendario: {config.calendar_mode})")
    uvicorn.run(crear_app(config), host=config.host, port=config.port, log_level="warning")


if __name__ == "__main__":
    main()
