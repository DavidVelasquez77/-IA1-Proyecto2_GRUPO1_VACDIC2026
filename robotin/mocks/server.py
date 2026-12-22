from __future__ import annotations

import argparse
import inspect
import json
import os
import re
from pathlib import Path
from typing import Any

import jwt
import uvicorn
from fastmcp import FastMCP

from robotin.config import REPO_ROOT, load_settings


_WRITE_COUNTS: dict[tuple[str, str], int] = {}


def reset_write_counts() -> None:
    _WRITE_COUNTS.clear()


def write_call_count(card: str, tool: str) -> int:
    return _WRITE_COUNTS.get((card, tool), 0)


def _fixture(name: str) -> dict[str, Any]:
    path = REPO_ROOT / "tests" / "fixtures" / "mcp" / name
    return json.loads(path.read_text(encoding="utf-8"))


PARAMETERS: dict[str, dict[str, tuple[tuple[str, type, Any], ...]]] = {
    "medicina": {
        "diagnosticar": (("sintomas", list[str], inspect.Parameter.empty), ("edad", int, inspect.Parameter.empty), ("peso_kg", float, inspect.Parameter.empty), ("embarazo", bool, inspect.Parameter.empty), ("alergias", list[str], inspect.Parameter.empty), ("medicamentos_actuales", list[str], inspect.Parameter.empty)),
        "recomendar_medicamento": (("diagnostico", str, inspect.Parameter.empty), ("edad", int, inspect.Parameter.empty), ("peso_kg", float, inspect.Parameter.empty), ("embarazo", bool, inspect.Parameter.empty), ("alergias", list[str], inspect.Parameter.empty), ("medicamentos_actuales", list[str], inspect.Parameter.empty)),
        "verificar_interacciones": (("medicamentos", list[str], inspect.Parameter.empty),),
        "revisar_existencias": (("medicamento", str, inspect.Parameter.empty), ("sucursal", str | None, None)),
        "sugerir_alternativa": (("medicamento", str, inspect.Parameter.empty), ("sucursal", str, inspect.Parameter.empty), ("datos_del_paciente", dict[str, Any], inspect.Parameter.empty)),
    },
    "soporte": {
        "buscar_producto": (("consulta", str, inspect.Parameter.empty), ("k", int, 5)),
        "consultar_precio": (("producto", str, inspect.Parameter.empty), ("presentacion", str | None, None)),
        "consultar_politica": (("pregunta", str, inspect.Parameter.empty),),
        "reindexar_catalogo": (("ruta", str | None, None),),
        "buscar_en_internet": (("consulta", str, inspect.Parameter.empty),),
    },
    "marketing": {
        "evaluar_k": (("k_min", int, 2), ("k_max", int, 10)),
        "segmentar_clientes": (("k", int, inspect.Parameter.empty), ("variables", list[str] | None, None)),
        "describir_segmento": (("segmento_id", int, inspect.Parameter.empty),),
        "segmento_de_cliente": (("cliente_id", int, inspect.Parameter.empty),),
        "riesgo_abandono": (("cliente_id", int, inspect.Parameter.empty),),
        "clientes_en_riesgo": (("n", int, 20), ("segmento_id", int | None, None)),
        "productos_relacionados": (("producto", str, inspect.Parameter.empty), ("n", int, 5)),
        "proponer_campana": (("segmento_id", int, inspect.Parameter.empty), ("objetivo", str | None, None)),
    },
    "base_datos": {
        "listar_vistas": (),
        "describir_vista": (("nombre", str, inspect.Parameter.empty),),
        "consultar": (("sql", str, inspect.Parameter.empty), ("limite", int, 100)),
        "explicar_consulta": (("sql", str, inspect.Parameter.empty),),
    },
    "citas": {
        "listar_servicios": (),
        "consultar_disponibilidad": (("servicio", str, inspect.Parameter.empty), ("sucursal", str, inspect.Parameter.empty), ("fecha", str, inspect.Parameter.empty)),
        "agendar_cita": (("servicio", str, inspect.Parameter.empty), ("sucursal", str, inspect.Parameter.empty), ("inicio", str, inspect.Parameter.empty), ("cliente_id", int | None, None)),
        "mis_citas": (),
        "cancelar_cita": (("cita_id", int, inspect.Parameter.empty),),
        "agenda_sucursal": (("sucursal", str, inspect.Parameter.empty), ("fecha", str, inspect.Parameter.empty)),
        "registrar_asistencia": (("cita_id", int, inspect.Parameter.empty), ("asistio", bool, inspect.Parameter.empty)),
    },
}


TOOL_DESCRIPTIONS = {
    "medicina": {
        "diagnosticar": "Evalúa síntomas ficticios. El resultado solo sirve como fixture académico.",
        "recomendar_medicamento": "Devuelve un candidato ficticio sin dosis clínica.",
        "verificar_interacciones": "Consulta pares ficticios de medicamentos.",
        "revisar_existencias": "Consulta el fixture de inventario por sucursal.",
        "sugerir_alternativa": "Devuelve el resultado ficticio de búsqueda de alternativa.",
    },
    "soporte": {
        "buscar_producto": "Busca solo el catálogo ficticio de prueba.",
        "consultar_precio": "Devuelve el precio exacto del fixture y su fuente ficticia.",
        "consultar_politica": "Busca la política ficticia de prueba.",
        "reindexar_catalogo": "Reconstruye el índice ficticio. Robotín requiere confirmación.",
        "buscar_en_internet": "No hay navegación real en este simulador.",
    },
    "marketing": {
        "evaluar_k": "Devuelve métricas ficticias de ejemplo.",
        "segmentar_clientes": "Simula una segmentación sin datos de clientes reales.",
        "describir_segmento": "Devuelve el perfil ficticio del segmento.",
        "segmento_de_cliente": "Devuelve una asignación sintética.",
        "riesgo_abandono": "Devuelve un resultado sintético de riesgo.",
        "clientes_en_riesgo": "Devuelve una lista vacía de muestra.",
        "productos_relacionados": "Devuelve el fixture compartido de reglas de asociación.",
        "proponer_campana": "Devuelve una propuesta sintética de campaña.",
    },
    "base_datos": {
        "listar_vistas": "Lista las vistas ficticias por rol.",
        "describir_vista": "Describe una vista sintética.",
        "consultar": "Simula una consulta. No ejecuta SQL ni conecta a PostgreSQL.",
        "explicar_consulta": "Simula EXPLAIN sin ejecutar SQL.",
    },
    "citas": {
        "listar_servicios": "Lista servicios de ejemplo.",
        "consultar_disponibilidad": "Devuelve espacios sintéticos para la fecha solicitada.",
        "agendar_cita": "Escritura simulada. Solo Robotín debe invocarla después de confirmar.",
        "mis_citas": "Devuelve citas ficticias para la cuenta de prueba.",
        "cancelar_cita": "Escritura simulada. Solo Robotín debe invocarla después de confirmar.",
        "agenda_sucursal": "Devuelve la agenda sintética de la sucursal.",
        "registrar_asistencia": "Escritura simulada. Solo Robotín debe invocarla después de confirmar.",
    },
}


def _response(card: str, tool: str, arguments: dict[str, Any]) -> Any:
    if card == "medicina":
        if tool == "diagnosticar":
            return {"estado": "resultado_valido", "diagnosticos": [{"enfermedad_id": "resfriado_demo", "nombre": "ENFERMEDAD-DEMO"}], "es_fixture": True, "nota": "No es un diagnóstico real."}
        if tool == "recomendar_medicamento":
            return {"estado": "resultado_valido", "medicamento": "MED-DEMO-SIN-STOCK", "dosis": None, "es_fixture": True, "nota": "No se proporciona dosis clínica."}
        if tool == "revisar_existencias":
            if arguments.get("medicamento") == "MED-DEMO-SIN-STOCK":
                return {"estado": "sin_resultados", "motivo": "existencias_cero", "items": [], "sucursales_sin_existencias": [{"producto": "MED-DEMO-SIN-STOCK", "sucursal": arguments.get("sucursal", "SUC-DEMO"), "existencias": 0}], "es_fixture": True}
            return _fixture("medicina.success.json")["sample"]["result"]
        if tool == "sugerir_alternativa":
            return {"estado": "resultado_valido", "alternativa": "MED-ALTERNATIVO-DEMO", "existencias": 2, "es_fixture": True, "nota": "Alternativa solo ficticia; idoneidad clínica no evaluada."}
        if tool == "verificar_interacciones":
            return {"estado": "resultado_valido", "pares": [], "es_fixture": True, "nota": "Sin datos de interacción en el fixture."}
    if card == "soporte":
        if tool == "consultar_precio":
            return _fixture("soporte.success.json")["sample"]["result"]
        if tool == "buscar_en_internet":
            return {"estado": "no_disponible", "es_fixture": True, "nota": "El simulador no navega por internet."}
        if tool == "reindexar_catalogo":
            _WRITE_COUNTS[(card, tool)] = _WRITE_COUNTS.get((card, tool), 0) + 1
            return {"estado": "completado", "documentos": 6, "fragmentos": 12, "es_fixture": True}
        return {"encontrado": False, "resultados": [], "es_fixture": True}
    if card == "marketing" and tool == "productos_relacionados":
        return _fixture("marketing.success.json")["sample"]["result"]
    if card == "marketing":
        return {"estado": "resultado_valido", "es_fixture": True, "resultado": f"Muestra sintética para {tool}."}
    if card == "base_datos":
        if tool == "listar_vistas":
            return _fixture("base_datos.success.json")["sample"]["result"]
        return {"estado": "resultado_valido", "es_fixture": True, "filas": [], "nota": "No se ejecutó SQL."}
    if card == "citas":
        if tool == "listar_servicios":
            return _fixture("citas.success.json")["sample"]["result"]
        if tool in {"agendar_cita", "cancelar_cita", "registrar_asistencia"}:
            _WRITE_COUNTS[(card, tool)] = _WRITE_COUNTS.get((card, tool), 0) + 1
            return {"estado": "completado", "cita_id": 70001, "es_fixture": True, "entrada": arguments}
        if tool == "consultar_disponibilidad":
            return {"estado": "resultado_valido", "espacios": ["09:00", "10:30"], "es_fixture": True}
        return {"estado": "resultado_valido", "citas": [], "es_fixture": True}
    return {"estado": "resultado_valido", "es_fixture": True}


def _signature(parameters: tuple[tuple[str, type, Any], ...]) -> inspect.Signature:
    fields = []
    for name, annotation, default in parameters:
        fields.append(inspect.Parameter(
            name,
            kind=inspect.Parameter.KEYWORD_ONLY,
            default=default,
            annotation=annotation,
        ))
    return inspect.Signature(fields, return_annotation=Any)


def register_tools(server: FastMCP, card: str) -> None:
    for name, parameters in PARAMETERS[card].items():
        async def handler(_name: str = name, **arguments: Any) -> Any:
            return _response(card, _name, arguments)

        # Expose the published keyword arguments as the MCP input schema.
        handler.__signature__ = _signature(parameters)  # type: ignore[attr-defined]
        handler.__annotations__ = {field: kind for field, kind, _ in parameters}
        handler.__name__ = f"{card}_{name}"
        server.tool(name=name, description=TOOL_DESCRIPTIONS[card][name])(handler)


def _resource_values(card: str) -> dict[str, str]:
    values = {
        "medicina": {
            "medicina://enfermedades": "[{\"enfermedad_id\":\"resfriado_demo\",\"es_fixture\":true}]",
            "medicina://signos-alarma": "Fixture médico ficticio. No usar para pacientes.",
        },
        "soporte": {
            "soporte://indice": "{\"documentos\":6,\"fragmentos\":12,\"es_fixture\":true}",
            "soporte://documentos": "[{\"id\":\"doc-demo-1\",\"nombre\":\"politica-demo.md\"}]",
        },
        "marketing": {
            "marketing://variables": "Variables sintéticas RFM para demostración.",
            "marketing://segmentacion/actual": "{\"k\":2,\"silueta\":0.5,\"es_fixture\":true}",
            "marketing://modelos/abandono": "{\"modelo_version\":\"fixture-v1\",\"es_fixture\":true}",
            "marketing://reglas-asociacion": "{\"reglas_version\":\"fixture-v1\",\"es_fixture\":true}",
        },
        "base_datos": {
            "bd://vistas": "[{\"nombre\":\"farmacia.vw_catalogo_publico\",\"es_fixture\":true}]",
        },
        "citas": {
            "citas://servicios": "[{\"servicio\":\"SERVICIO-DEMO\",\"duracion_minutos\":30,\"es_fixture\":true}]",
            "citas://politica-cancelacion": "Política ficticia. Confirmar reglas con el contrato real de Citas.",
        },
    }
    return values[card]


def register_resources(server: FastMCP, card: str) -> None:
    for uri, content in _resource_values(card).items():
        def make_resource_handler(value: str):
            async def resource_handler() -> str:
                return value

            return resource_handler

        resource_handler = make_resource_handler(content)
        resource_handler.__name__ = f"resource_{card}_{len(uri)}"
        server.resource(uri)(resource_handler)

    template_uris = {
        "medicina": ["medicina://medicamentos/{principio_activo}"],
        "soporte": ["soporte://documentos/{id}"],
        "marketing": ["marketing://segmentos/{id}"],
        "base_datos": ["bd://vistas/{nombre}"],
        "citas": ["citas://agenda/{sucursal}/{fecha}"],
    }
    for template in template_uris[card]:
        keys = tuple(re.findall(r"\{([^{}]+)\}", template))
        params = tuple((key, str, inspect.Parameter.empty) for key in keys)

        async def template_handler(_template: str = template, **arguments: str) -> str:
            return json.dumps({"uri": _template, "argumentos": arguments, "es_fixture": True}, ensure_ascii=False)

        template_handler.__signature__ = _signature(params)  # type: ignore[attr-defined]
        template_handler.__annotations__ = {field: str for field in keys}
        template_handler.__name__ = f"resource_template_{card}_{len(template)}"
        server.resource(template)(template_handler)


PROMPT_ARGUMENTS: dict[str, dict[str, tuple[tuple[str, type, Any], ...]]] = {
    "medicina": {
        "consulta_paciente": (("sintomas", str, inspect.Parameter.empty), ("edad", str, inspect.Parameter.empty), ("sucursal", str, inspect.Parameter.empty)),
        "revisar_tratamiento": (("medicamentos_actuales", str, inspect.Parameter.empty),),
    },
    "soporte": {
        "atencion_cliente": (("pregunta", str, inspect.Parameter.empty),),
        "comparar_productos": (("producto_a", str, inspect.Parameter.empty), ("producto_b", str, inspect.Parameter.empty)),
    },
    "marketing": {
        "plan_de_campanas": (("mes", str, inspect.Parameter.empty),),
        "explicar_segmentacion": (),
        "plan_de_retencion": (("segmento_id", str, None),),
    },
    "base_datos": {"pregunta_a_sql": (("pregunta", str, inspect.Parameter.empty),)},
    "citas": {
        "agendar_guiado": (("servicio", str, inspect.Parameter.empty),),
        "resumen_agenda": (("sucursal", str, inspect.Parameter.empty), ("fecha", str, inspect.Parameter.empty)),
    },
}


def register_prompts(server: FastMCP, card: str) -> None:
    for name, parameters in PROMPT_ARGUMENTS[card].items():
        async def prompt_handler(_name: str = name, **arguments: Any) -> str:
            return (
                f"Plantilla ficticia {card}.{_name}. Argumentos de demostración: "
                f"{json.dumps(arguments, ensure_ascii=False)}. No cambia identidad, rol ni permisos."
            )

        prompt_handler.__signature__ = _signature(parameters)  # type: ignore[attr-defined]
        prompt_handler.__annotations__ = {field: kind for field, kind, _ in parameters}
        prompt_handler.__name__ = f"prompt_{card}_{name}"
        server.prompt(name=name, description=f"Plantilla sintética {name} para pruebas.")(prompt_handler)


def create_server(card: str) -> FastMCP:
    if card not in PARAMETERS:
        raise ValueError(f"Tarjeta desconocida: {card}")
    server = FastMCP(f"Robotin {card} fixture", instructions="MCP ficticio de issue #12. No conecta con datos reales.")
    register_tools(server, card)
    register_resources(server, card)
    register_prompts(server, card)
    return server


class AuthOriginMiddleware:
    def __init__(
        self,
        app: Any,
        secret: str,
        allowed_origin: str,
        denied_role: str | None = None,
        role_error_code: str = "FORBIDDEN_ROLE",
        role_error_format: str = "top_level",
    ):
        self.app = app
        self.secret = secret
        self.allowed_origin = allowed_origin
        self.denied_role = denied_role
        self.role_error_code = role_error_code
        self.role_error_format = role_error_format

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or scope.get("path", "").rstrip("/") != "/mcp":
            await self.app(scope, receive, send)
            return
        headers = {key.decode("latin1").lower(): value.decode("latin1") for key, value in scope.get("headers", [])}
        if headers.get("origin") != self.allowed_origin:
            await self._reject(
                send,
                403,
                {"error_code": "ORIGIN_NOT_ALLOWED", "message": "fixture origin rejection"},
            )
            return
        authorization = headers.get("authorization", "")
        if not authorization.startswith("Bearer "):
            await self._reject(send, 401, {"error_code": "UNAUTHORIZED", "message": "fixture token required"})
            return
        try:
            claims = jwt.decode(
                authorization.removeprefix("Bearer "),
                self.secret,
                algorithms=["HS256"],
                issuer="robotin",
                options={"require": ["exp", "iss", "sub", "rol"]},
            )
            role = claims.get("rol")
            if role not in {"cliente", "farmaceutico", "gerente"} or not claims.get("sub"):
                raise jwt.InvalidTokenError("claims")
            if role == "cliente" and not isinstance(claims.get("cliente_id"), int):
                raise jwt.InvalidTokenError("cliente_id")
            if role == "farmaceutico" and not isinstance(claims.get("sucursal_id"), int):
                raise jwt.InvalidTokenError("sucursal_id")
        except jwt.PyJWTError:
            await self._reject(send, 401, {"error_code": "UNAUTHORIZED", "message": "fixture invalid token"})
            return
        if role == self.denied_role:
            message = "FIXTURE_PRIVATE_ERROR_BODY"
            if self.role_error_format == "nested":
                payload = {"error": {"code": self.role_error_code, "message": message}}
            else:
                payload = {"error_code": self.role_error_code, "message": message}
            await self._reject(send, 403, payload)
            return
        await self.app(scope, receive, send)

    @staticmethod
    async def _reject(send: Any, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        await send({"type": "http.response.start", "status": status, "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


def main() -> None:
    parser = argparse.ArgumentParser(description="Inicia una tarjeta MCP ficticia de Robotín")
    parser.add_argument("--card", choices=sorted(PARAMETERS), required=True)
    parser.add_argument("--host", default=os.environ.get("ROBOTIN_MOCK_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    settings = load_settings()
    if not settings.jwt_secret or not settings.origin:
        raise SystemExit("Configura ROBOTIN_JWT_SECRET y ROBOTIN_ORIGIN en el entorno local")
    port = args.port or int(settings.servers[args.card]["port"])
    server = create_server(args.card)
    app = server.http_app(path="/mcp", transport="http", stateless_http=True, host_origin_protection=None)
    secured_app = AuthOriginMiddleware(app, settings.jwt_secret, settings.origin)
    print(f"MCP fixture {args.card} en http://{args.host}:{port}/mcp")
    uvicorn.run(secured_app, host=args.host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
