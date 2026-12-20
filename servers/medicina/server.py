"""Servidor MCP de Medicina: Streamable HTTP en /mcp puerto 8001 (contracts/medicina.md)."""

from __future__ import annotations

import json
import unicodedata
from typing import Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ResourceError
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import CallToolResult, TextContent, ToolAnnotations
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from starlette.applications import Starlette

from .auth import (
    CLAVE_SCOPE,
    ROLES_MEDICINA_ADMITIDOS,
    AuthOriginMiddleware,
    Identidad,
    current_identity,
)
from .config import ConfigError, MedicinaConfig, load_config
from .inventory import (
    BaseDatosMCPInventoryProvider,
    FixtureInventoryProvider,
    InventoryProvider,
    InventoryService,
)
from .prolog_adapter import (
    DiagnosticarInput,
    InteraccionesInput,
    PrologEngine,
    RecomendarInput,
    RevisarExistenciasInput,
    SugerirAlternativaInput,
    ValidationFailure,
    validate_input,
)

LECTURA = ToolAnnotations(read_only_hint=True, destructive_hint=False, open_world_hint=False)


class PromptError(ValueError):
    """Error al construir o autorizar un prompt MCP."""


def _norm_key(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.strip().lower())
    without_marks = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return without_marks.replace("_", " ")


def _require_medicina_identity(ctx: Context | None = None) -> Identidad | None:
    ident = current_identity()
    if ident is None and ctx is not None:
        req = getattr(getattr(ctx, "request_context", None), "request", None)
        ident = getattr(getattr(req, "state", None), CLAVE_SCOPE, None)
    return ident


def _forbidden_payload(rol: str = "desconocido") -> dict[str, Any]:
    return {
        "estado": "permiso_denegado",
        "error_code": "FORBIDDEN_ROLE",
        "data_returned": False,
        "message": f"El rol '{rol}' no tiene acceso a las capacidades del servidor Medicina.",
    }


def _tool_response(payload: dict[str, Any], *, is_error: bool = False) -> CallToolResult:
    text = json.dumps(payload, ensure_ascii=False)
    return CallToolResult(
        content=[TextContent(type="text", text=text)],
        structured_content=payload,
        is_error=is_error,
    )


class MedicinaService:
    """Orquesta validación, Prolog y adaptador de inventario sin duplicar reglas clínicas."""

    def __init__(self, prolog: PrologEngine, inventory: InventoryService) -> None:
        self.prolog = prolog
        self.inventory = inventory

    def diagnosticar(self, raw: dict[str, Any]) -> dict[str, Any]:
        params = validate_input(DiagnosticarInput, raw)
        return self.prolog.diagnosticar(params)

    def recomendar_medicamento(self, raw: dict[str, Any]) -> dict[str, Any]:
        params = validate_input(RecomendarInput, raw)
        return self.prolog.recomendar_medicamento(params)

    def verificar_interacciones(self, raw: dict[str, Any]) -> dict[str, Any]:
        params = validate_input(InteraccionesInput, raw)
        return self.prolog.verificar_interacciones(params)

    async def revisar_existencias(self, raw: dict[str, Any]) -> dict[str, Any]:
        params = validate_input(RevisarExistenciasInput, raw)
        return await self.inventory.revisar_existencias(params.medicamento, params.sucursal)

    async def sugerir_alternativa(self, raw: dict[str, Any]) -> dict[str, Any]:
        params = validate_input(SugerirAlternativaInput, raw)
        prolog_resp = self.prolog.candidatos_alternativa(params)
        if prolog_resp.get("estado") == "referencia_prioritaria":
            return {
                "estado": "referencia_prioritaria",
                "diagnostico": prolog_resp.get("diagnostico"),
                "requiere_referencia": True,
                "destino_referencia": prolog_resp.get("destino_referencia"),
                "recomendaciones": [],
                "alternativas_disponibles": [],
                "descartados": prolog_resp.get("descartados", []),
                "aviso_academico": prolog_resp.get("aviso_academico"),
            }

        candidatos = prolog_resp.get("candidatos_seguros") or []
        if not candidatos:
            return {
                "estado": prolog_resp.get("estado", "sin_resultados"),
                "diagnostico": prolog_resp.get("diagnostico"),
                "sucursal": params.sucursal,
                "requiere_referencia": False,
                "destino_referencia": None,
                "alternativas_disponibles": [],
                "descartados": prolog_resp.get("descartados", []),
                "datos_faltantes": prolog_resp.get("datos_faltantes", []),
                "aviso_academico": prolog_resp.get("aviso_academico"),
            }

        orig_norm = _norm_key(params.medicamento)
        disponibles: list[dict[str, Any]] = []
        sin_stock_en_sucursal: list[dict[str, Any]] = []
        vistos_productos: set[tuple[int, int]] = set()
        any_parcial = False
        any_truncado = False
        any_zero_stock = False
        any_encontrado = False

        for cand in candidatos:
            principio = str(cand["principio_activo"])
            inv_resp = await self.inventory.revisar_existencias(principio, params.sucursal)
            if inv_resp.get("error_code") == "INVENTORY_UNAVAILABLE":
                return {
                    "estado": "servicio_indisponible",
                    "error_code": "INVENTORY_UNAVAILABLE",
                    "disponible_servicio": False,
                    "vista": inv_resp.get("vista"),
                    "sucursal": params.sucursal,
                    "alternativas_disponibles": [],
                    "message": inv_resp.get("message"),
                }

            if inv_resp.get("resultado_parcial"):
                any_parcial = True
            if inv_resp.get("truncado"):
                any_truncado = True

            estado_inv = inv_resp.get("estado")
            motivo_inv = inv_resp.get("motivo")
            if estado_inv == "resultado_valido":
                any_encontrado = True
                for item in inv_resp.get("items", []):
                    key = (int(item["producto_id"]), int(item["sucursal_id"]))
                    if key in vistos_productos:
                        continue
                    vistos_productos.add(key)
                    if _norm_key(str(item["producto"])) == orig_norm and int(item["existencias"]) == 0:
                        any_zero_stock = True
                        continue
                    if int(item["existencias"]) > 0 and _norm_key(str(item["producto"])) != orig_norm:
                        disponibles.append({
                            "principio_activo": cand["principio_activo"],
                            "nombre_referencia": cand["nombre_referencia"],
                            "es_simulado": cand["es_simulado"],
                            "origen_dato": cand["origen_dato"],
                            "dosis_referencia": cand["dosis_referencia"],
                            "regla_id": cand["regla_id"],
                            "justificacion": cand["justificacion"],
                            "inventario": item,
                        })
                if inv_resp.get("sucursales_sin_existencias"):
                    any_zero_stock = True
            else:
                if motivo_inv == "existencias_cero" or inv_resp.get("sucursales_sin_existencias"):
                    any_encontrado = True
                    any_zero_stock = True
                sin_stock_en_sucursal.append({
                    "principio_activo": principio,
                    "motivo": motivo_inv,
                    "sucursal": params.sucursal,
                    "resultado_parcial": bool(inv_resp.get("resultado_parcial", False)),
                })

        if not disponibles:
            if any_parcial:
                motivo_vacio = "inventario_parcial"
                aviso_vacio = (
                    "La consulta paginada de inventario alcanzó el límite de páginas configurado "
                    "sin confirmar alternativas disponibles; resultado parcial."
                )
            elif any_zero_stock or any_encontrado:
                motivo_vacio = "existencias_cero"
                aviso_vacio = (
                    "Existen candidatos seguros en Prolog, pero ninguno registra existencias positivas "
                    "en la sucursal solicitada."
                )
            else:
                motivo_vacio = "no_encontrado"
                aviso_vacio = (
                    "Ningún candidato seguro coincide con productos registrados para la sucursal solicitada."
                )
            return {
                "estado": "sin_resultados",
                "motivo": motivo_vacio,
                "diagnostico": prolog_resp.get("diagnostico"),
                "sucursal": params.sucursal,
                "requiere_referencia": False,
                "destino_referencia": None,
                "resultado_parcial": any_parcial,
                "truncado": any_truncado,
                "alternativas_disponibles": [],
                "candidatos_sin_stock": sin_stock_en_sucursal,
                "descartados": prolog_resp.get("descartados", []),
                "aviso_academico": aviso_vacio,
            }

        requiere_precision = len({(alt["inventario"]["producto_id"], alt["inventario"]["presentacion"]) for alt in disponibles}) > 1
        return {
            "estado": "resultado_valido",
            "diagnostico": prolog_resp.get("diagnostico"),
            "sucursal": params.sucursal,
            "requiere_referencia": False,
            "destino_referencia": None,
            "requiere_precision": requiere_precision,
            "resultado_parcial": any_parcial,
            "truncado": any_truncado,
            "alternativas_disponibles": disponibles,
            "descartados": prolog_resp.get("descartados", []),
            "aviso_academico": "Alternativas seguras filtradas en Prolog y confirmadas con inventario vigente; no sustituye evaluación médica profesional.",
        }


def build_inventory_provider(config: MedicinaConfig) -> InventoryProvider:
    if config.inventory_mode == "fixture":
        return FixtureInventoryProvider(config.inventory_fixture_path)
    if config.inventory_mode == "mcp":
        try:
            return BaseDatosMCPInventoryProvider(
                config.base_datos_mcp_url,
                jwt_secret=config.jwt_secret,
                jwt_issuer=config.jwt_issuer,
                service_sub=config.service_sub,
                service_origin=config.service_origin,
                timeout_seconds=config.inventory_timeout_seconds,
            )
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc
    raise ConfigError("INVENTORY_MODE debe ser 'fixture' o 'mcp'")


def create_mcp_server(service: MedicinaService) -> MCPServer:
    mcp = MCPServer(
        "Robotin Medicina",
        instructions=(
            "Servicio académico de apoyo clínico y farmacéutico con SWI-Prolog (janus_swi). "
            "Accesible únicamente para roles farmaceutico y gerente."
        ),
        log_level="WARNING",
    )

    def _guard_role(ctx: Context | None = None) -> dict[str, Any] | None:
        ident = _require_medicina_identity(ctx)
        if ident is not None and ident.rol not in ROLES_MEDICINA_ADMITIDOS:
            return _forbidden_payload(ident.rol)
        return None

    @mcp.tool(annotations=LECTURA)
    def diagnosticar(
        sintomas: list[str],
        edad: int,
        peso_kg: float,
        embarazo: bool,
        alergias: list[str],
        medicamentos_actuales: list[str],
        ctx: Context,
    ) -> CallToolResult:
        """Evalúa diagnósticos compatibles en Prolog, criterios y signos de alarma prioritarios."""
        denied = _guard_role(ctx)
        if denied is not None:
            return _tool_response(denied, is_error=True)
        try:
            res = service.diagnosticar({
                "sintomas": sintomas,
                "edad": edad,
                "peso_kg": peso_kg,
                "embarazo": embarazo,
                "alergias": alergias,
                "medicamentos_actuales": medicamentos_actuales,
            })
            return _tool_response(res)
        except ValidationFailure as exc:
            return _tool_response(exc.to_payload(), is_error=True)

    @mcp.tool(annotations=LECTURA)
    def recomendar_medicamento(
        diagnostico: str,
        edad: int,
        peso_kg: float,
        embarazo: bool,
        alergias: list[str],
        medicamentos_actuales: list[str],
        ctx: Context,
    ) -> CallToolResult:
        """Evalúa opciones seguras en Prolog y descarta fármacos por alergia, edad, embarazo o interacción."""
        denied = _guard_role(ctx)
        if denied is not None:
            return _tool_response(denied, is_error=True)
        try:
            res = service.recomendar_medicamento({
                "diagnostico": diagnostico,
                "edad": edad,
                "peso_kg": peso_kg,
                "embarazo": embarazo,
                "alergias": alergias,
                "medicamentos_actuales": medicamentos_actuales,
            })
            return _tool_response(res)
        except ValidationFailure as exc:
            return _tool_response(exc.to_payload(), is_error=True)

    @mcp.tool(annotations=LECTURA)
    def verificar_interacciones(medicamentos: list[str], ctx: Context) -> CallToolResult:
        """Evalúa todos los pares de medicamentos en Prolog y distingue falta de fuente oficial."""
        denied = _guard_role(ctx)
        if denied is not None:
            return _tool_response(denied, is_error=True)
        try:
            res = service.verificar_interacciones({"medicamentos": medicamentos})
            return _tool_response(res)
        except ValidationFailure as exc:
            return _tool_response(exc.to_payload(), is_error=True)

    @mcp.tool(annotations=LECTURA)
    async def revisar_existencias(medicamento: str, sucursal: str | None = None, ctx: Context = None) -> CallToolResult:
        """Consulta existencias vigentes en vw_inventario_vigente para una o todas las sucursales."""
        denied = _guard_role(ctx)
        if denied is not None:
            return _tool_response(denied, is_error=True)
        try:
            res = await service.revisar_existencias({"medicamento": medicamento, "sucursal": sucursal})
            is_err = res.get("error_code") == "INVENTORY_UNAVAILABLE"
            return _tool_response(res, is_error=is_err)
        except ValidationFailure as exc:
            return _tool_response(exc.to_payload(), is_error=True)

    @mcp.tool(annotations=LECTURA)
    async def sugerir_alternativa(
        medicamento: str,
        sucursal: str,
        datos_del_paciente: dict[str, Any],
        ctx: Context,
    ) -> CallToolResult:
        """Obtiene alternativas seguras en Prolog para el paciente y valida existencias en sucursal."""
        denied = _guard_role(ctx)
        if denied is not None:
            return _tool_response(denied, is_error=True)
        try:
            res = await service.sugerir_alternativa({
                "medicamento": medicamento,
                "sucursal": sucursal,
                "datos_del_paciente": datos_del_paciente,
            })
            is_err = res.get("error_code") == "INVENTORY_UNAVAILABLE"
            return _tool_response(res, is_error=is_err)
        except ValidationFailure as exc:
            return _tool_response(exc.to_payload(), is_error=True)

    @mcp.resource("medicina://enfermedades", mime_type="application/json")
    def recurso_enfermedades() -> str:
        """Lista las enfermedades modeladas con criterios diagnósticos y de exclusión."""
        denied = _guard_role()
        if denied is not None:
            raise ResourceError(json.dumps(denied, ensure_ascii=False))
        return json.dumps(service.prolog.recurso_enfermedades(), ensure_ascii=False)

    @mcp.resource("medicina://medicamentos/{principio_activo}", mime_type="application/json")
    def recurso_medicamento(principio_activo: str, ctx: Context) -> str:
        """Ficha clínica disponible del principio activo y estado de fuente oficial."""
        denied = _guard_role(ctx)
        if denied is not None:
            raise ResourceError(json.dumps(denied, ensure_ascii=False))
        ficha = service.prolog.recurso_medicamento(principio_activo)
        if not ficha.get("encontrado"):
            raise ResourceError(json.dumps(ficha, ensure_ascii=False))
        return json.dumps(ficha, ensure_ascii=False)

    @mcp.resource("medicina://signos-alarma", mime_type="application/json")
    def recurso_signos_alarma() -> str:
        """Catálogo de signos de alarma y destino de referencia prioritaria."""
        denied = _guard_role()
        if denied is not None:
            raise ResourceError(json.dumps(denied, ensure_ascii=False))
        return json.dumps(service.prolog.recurso_signos_alarma(), ensure_ascii=False)

    @mcp.prompt()
    def consulta_paciente(sintomas: str, edad: str, sucursal: str, ctx: Context) -> str:
        """Guía el encadenamiento diagnóstico -> recomendación -> existencias -> alternativa."""
        denied = _guard_role(ctx)
        if denied is not None:
            raise PromptError(json.dumps(denied, ensure_ascii=False))
        return (
            f"Atiende consulta académica en sucursal «{sucursal}» para paciente de {edad} años con síntomas «{sintomas}». "
            "Pasos obligatorios: 1) antes de concluir solicita explícitamente los datos faltantes (`peso_kg`, `embarazo`, "
            "`alergias` y `medicamentos_actuales`); 2) invoca `diagnosticar`; 3) si no hay signo de alarma, invoca "
            "`recomendar_medicamento`; 4) consulta disponibilidad real con `revisar_existencias` en la sucursal; "
            "5) si no hay existencias (`existencias == 0`), encadena `sugerir_alternativa`. Nunca inventes dosis ni "
            "recomendaciones cuando exista alarma. Cierra aclarando que es una simulación académica y no sustituye a un profesional de la salud."
        )

    @mcp.prompt()
    def revisar_tratamiento(medicamentos_actuales: str, ctx: Context) -> str:
        """Guía la revisión de interacciones medicamentosas y reporte de datos faltantes."""
        denied = _guard_role(ctx)
        if denied is not None:
            raise PromptError(json.dumps(denied, ensure_ascii=False))
        return (
            f"Revisa el tratamiento actual: «{medicamentos_actuales}». Llama a `verificar_interacciones` con al menos "
            "dos medicamentos normalizados. Reporta explícitamente cada par con interacción y su gravedad; si aparece "
            "`informacion_insuficiente` en `pares_sin_fuente_suficiente`, aclara que la ausencia de ficha no implica "
            "seguridad clínica. Cierra con el aviso académico correspondiente."
        )

    return mcp


def create_app(
    config: MedicinaConfig,
    *,
    inventory_provider: InventoryProvider | None = None,
    prolog_engine: PrologEngine | None = None,
) -> Any:
    """Construye la aplicación ASGI protegida con Capa 2 (JWT HS256, Origin, roles)."""
    prolog = prolog_engine or PrologEngine(config.prolog_dir)
    provider = inventory_provider or build_inventory_provider(config)
    inv_service = InventoryService(
        provider,
        page_limit=config.inventory_page_limit,
        max_pages=config.inventory_max_pages,
    )
    medicina_service = MedicinaService(prolog, inv_service)
    mcp = create_mcp_server(medicina_service)

    streamable_app = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        host=config.host,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )

    async def healthz(_request: Any) -> JSONResponse:
        return JSONResponse(
            {
                "status": "ok",
                "service": "medicina-mcp",
                "prolog_loaded": prolog.loaded,
                "inventory_mode": config.inventory_mode,
            }
        )

    root = Starlette(
        routes=[
            Route("/healthz", endpoint=healthz, methods=["GET"]),
            Mount("/", app=streamable_app),
        ],
        lifespan=streamable_app.router.lifespan_context,
    )

    return AuthOriginMiddleware(
        root,
        secret=config.jwt_secret,
        issuer=config.jwt_issuer,
        allowed_origins=config.allowed_origins,
        require_origin=config.require_origin,
        allowed_roles=ROLES_MEDICINA_ADMITIDOS,
    )


def main() -> None:
    import uvicorn

    try:
        config = load_config()
    except ConfigError as exc:
        raise SystemExit(f"Configuración de Medicina incompleta: {exc}") from None

    app = create_app(config)
    print(f"MCP Medicina escuchando en http://{config.host}:{config.port}/mcp (inventario: {config.inventory_mode})")
    uvicorn.run(app, host=config.host, port=config.port, log_level="warning")
