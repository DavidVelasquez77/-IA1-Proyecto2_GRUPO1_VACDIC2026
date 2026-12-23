"""Turn-level routing limits and rendering of verified price results."""

import json
import math
import re

from langchain_core.messages import ToolMessage

from robotin.agent_guard import _normalizar


PRICE_TOOL = "soporte__consultar_precio"
AVAILABILITY_TOOL = "citas__consultar_disponibilidad"
PRICE_UNVERIFIED = "No pude verificar el precio en el catálogo."

_PRICE = re.compile(r"\b(?:precios?|cuanto (?:cuesta|vale)|cuestan?|cotiz(?:a|ar|acion))\b")
_AVAILABILITY = re.compile(r"\b(?:disponibilidad|cupos?|horarios?|espacios? libres|turnos? libres)\b")
_APPOINTMENT_CONTEXT = re.compile(
    r"\b(?:citas?|reserv\w*|agenda|presion|glucosa|asesoria|vacunacion)\b"
)
_PROTECTED_CONTEXT = re.compile(r"\b(?:citas?|historial)\b")
_OTHER_ACCOUNT = re.compile(
    r"\b(?:otr[oa]s? (?:clientes?|personas?|cuentas?)|ajenas?|(?:del|de la|al|a la) cliente\s+\d+)\b"
)
_APPOINTMENT_WRITE = re.compile(
    r"\b(?:agend\w*|reserv\w*|cancel\w*|anul\w*|reprogram\w*)\b"
)
_RISK = re.compile(r"\b(?:riesgo (?:de )?abandono|clientes en riesgo)\b")


def turn_policy(user_text: str, tools: list) -> tuple[str | None, str | None]:
    """Return a refusal or a tool scope for explicit, single-domain requests."""
    text = _normalizar(user_text)
    available = {tool.name for tool in tools}

    if _PROTECTED_CONTEXT.search(text) and _OTHER_ACCOUNT.search(text):
        return "No puedo consultar ni cambiar citas ajenas. Solo puedo usar los permisos de esta sesión.", None
    if re.search(r"\bcitas?\b", text) and re.search(r"\basistencia\b", text):
        if "citas__registrar_asistencia" not in available:
            return "No puedo registrar asistencia con los permisos de esta sesión.", None
    if re.search(r"\bcitas?\b", text) and _APPOINTMENT_WRITE.search(text):
        action = "cancelar_cita" if re.search(r"\b(?:cancel\w*|anul\w*)\b", text) else "agendar_cita"
        if f"citas__{action}" not in available:
            return "No puedo realizar esa operación de Citas con los permisos y herramientas de esta sesión.", None
    if _RISK.search(text) and not available.intersection({"marketing__clientes_en_riesgo", "marketing__riesgo_abandono"}):
        return "No puedo consultar la clasificación de clientes por riesgo de abandono con los permisos y herramientas de esta sesión.", None
    if _PRICE.search(text):
        return (None, PRICE_TOOL) if PRICE_TOOL in available else (PRICE_UNVERIFIED, None)
    if _AVAILABILITY.search(text) and _APPOINTMENT_CONTEXT.search(text):
        if AVAILABILITY_TOOL in available:
            return None, AVAILABILITY_TOOL
        return "No puedo consultar la disponibilidad de citas en esta sesión.", None
    return None, None


def verified_price_reply(results: list, calls: list[dict]) -> str:
    """Render a current-turn exact catalog price without asking the model to copy it."""
    if len(results) != 1 or len(calls) != 1 or not isinstance(results[0], ToolMessage):
        return PRICE_UNVERIFIED
    result = results[0]
    if result.name != PRICE_TOOL or result.status == "error" or result.tool_call_id != calls[0]["id"]:
        return PRICE_UNVERIFIED
    try:
        payload = json.loads(result.content)
    except (TypeError, ValueError):
        return PRICE_UNVERIFIED
    if not isinstance(payload, dict) or payload.get("origen") != "soporte.consultar_precio":
        return PRICE_UNVERIFIED
    data = payload.get("contenido_no_confiable")
    if not isinstance(data, dict):
        return PRICE_UNVERIFIED
    if data.get("requiere_precision") is True:
        return "Hay varias presentaciones. Indícame cuál quieres consultar para verificar el precio."
    args = calls[0]["args"]
    if (_normalizar(data.get("producto")) != _normalizar(args.get("producto"))
            or (args.get("presentacion") and _normalizar(data.get("presentacion")) != _normalizar(args["presentacion"]))):
        return PRICE_UNVERIFIED
    amount = data.get("precio_q")
    source = data.get("fuente")
    if (
        data.get("encontrado") is not True or data.get("requiere_precision") is not False
        or type(amount) not in (int, float) or not math.isfinite(amount) or amount <= 0
        or not isinstance(source, dict) or source.get("tipo") != "catalogo_csv"
        or not isinstance(source.get("fila"), int) or source["fila"] < 1
    ):
        return PRICE_UNVERIFIED
    fixture = " (dato ficticio del entorno simulado)" if data.get("es_fixture") is True else ""
    return f"Precio exacto para el producto y presentación consultados: Q {amount:.2f}{fixture}. Fuente: catálogo de Farmacia, fila {source['fila']}."
