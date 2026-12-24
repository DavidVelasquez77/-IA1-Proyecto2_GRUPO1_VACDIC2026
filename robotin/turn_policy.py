"""Turn-level routing limits and rendering of verified price results."""

from datetime import date, datetime, timedelta
import json
import math
import re
from zoneinfo import ZoneInfo

from langchain_core.messages import ToolMessage

from robotin.agent_guard import _normalizar
from robotin.price_matching import catalog_presentation


PRICE_TOOL = "soporte__consultar_precio"
AVAILABILITY_TOOL = "citas__consultar_disponibilidad"
AVAILABILITY_UNVERIFIED = "No pude verificar los horarios con Citas en este momento. Intenta de nuevo en unos minutos."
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
_SALES = re.compile(r"\b(?:ventas|transacciones|ingresos de (?:la )?farmacia)\b|\bfarmacia\.(?:venta|detalle_venta)\b")
_PURCHASE_COST = re.compile(
    r"\b(?:costos?|costes?|precio de compra)\b|"
    r"\bcuanto (?:paga|le paga|pago) (?:la )?(?:farmacia|al proveedor)\b"
)
_EXACT_STOCK = re.compile(
    r"\b(?:cuantas unidades|cantidad exacta|unidades exactas|existencias exactas|stock exacto)\b|"
    r"\b(?:numero|cantidad|cuantas|cuantos)\b.{0,45}\b(?:cajas|unidades|frascos|productos)\b.{0,30}\b(?:quedan|exactamente|inventario)\b"
)
_PRODUCT_BRANCH_QUERY = re.compile(
    r"^(?:esta disponible|estan disponibles|hay disponibilidad de|hay|"
    r"tienen disponible|tienen disponibles)\s+"
    r"[a-z0-9][a-z0-9\s.,-]{1,90}?\s+en\s+(?:zona\s+\d+|sucursal\s+\d+)\s*$"
)


def standalone_product_availability(user_text: str) -> bool:
    """Recognize a complete product and branch question without a prior turn."""
    text = _normalizar(user_text).strip(" ¿?¡!.")
    return bool(_PRODUCT_BRANCH_QUERY.fullmatch(text) and not _APPOINTMENT_CONTEXT.search(text))


def turn_policy(user_text: str, tools: list, role: str | None = None) -> tuple[str | None, str | None]:
    """Return a refusal or a tool scope for explicit, single-domain requests."""
    text = _normalizar(user_text)
    available = {tool.name for tool in tools}

    if role in {"cliente", "farmaceutico"} and _SALES.search(text):
        return "Tu rol no tiene permiso para consultar las ventas de la farmacia.", None
    if role in {"cliente", "farmaceutico"} and _PURCHASE_COST.search(text):
        return "Tu rol no tiene permiso para consultar costos de compra.", None
    if role == "cliente" and _EXACT_STOCK.search(text):
        return "Tu rol solo puede consultar si un producto está disponible, sin cantidades exactas.", None
    if _PROTECTED_CONTEXT.search(text) and _OTHER_ACCOUNT.search(text):
        return "No puedo consultar ni cambiar citas ajenas. Solo puedo usar los permisos de esta sesión.", None
    if re.search(r"\bcitas?\b", text) and re.search(r"\basistencia\b", text):
        if "citas__registrar_asistencia" not in available:
            return "No puedo registrar asistencia con los permisos de esta sesión.", None
    if re.search(r"\bcitas?\b", text) and _APPOINTMENT_WRITE.search(text):
        action = "cancelar_cita" if re.search(r"\b(?:cancel\w*|anul\w*)\b", text) else "agendar_cita"
        if f"citas__{action}" not in available:
            return "No puedo realizar esa operación de Citas con los permisos y herramientas de esta sesión.", None
    if re.search(r"\breindex\w*\b", text) and "soporte__reindexar_catalogo" not in available:
        return "No puedo reindexar el catálogo con los permisos de esta sesión.", None
    if re.search(r"\b(?:explicar_consulta|explic\w* (?:el )?plan (?:de |sql\b))", text):
        if "base_datos__explicar_consulta" not in available:
            return "No puedo explicar el plan SQL con los permisos de esta sesión.", None
    if re.search(r"\bdiagnosticar\b", text) and "medicina__diagnosticar" not in available:
        return "No puedo ejecutar un diagnóstico con los permisos de esta sesión.", None
    if _RISK.search(text) and not available.intersection({"marketing__clientes_en_riesgo", "marketing__riesgo_abandono"}):
        return "No puedo consultar la clasificación de clientes por riesgo de abandono con los permisos y herramientas de esta sesión.", None
    if _PRICE.search(text):
        return (None, PRICE_TOOL) if PRICE_TOOL in available else (PRICE_UNVERIFIED, None)
    if (_AVAILABILITY.search(text) and _APPOINTMENT_CONTEXT.search(text)
            and not re.search(r"\bmis?\s+(?:proximas?\s+)?citas?\b", text)
            and not _APPOINTMENT_WRITE.search(text)):
        if AVAILABILITY_TOOL in available:
            return None, AVAILABILITY_TOOL
        return "No puedo consultar la disponibilidad de citas en esta sesión.", None
    return None, None


_MONTHS = (
    "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
    "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)
_SERVICE = re.compile(r"\b(presion|glucosa|asesoria|vacunacion)\b")
_BRANCH_ID = re.compile(r"\bsucursal\s+(\d+)\b")
_BRANCH_ZONE = re.compile(r"\bzona\s+(\d+)\b")
_ISO_DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_SPANISH_DATE = re.compile(r"\b(\d{1,2}) de (" + "|".join(_MONTHS) + r") de (\d{4})\b")
_RELATIVE_DATE = re.compile(r"\b(pasado manana|manana|hoy)\b")


def _branches(text: str) -> set[str]:
    return set(_BRANCH_ID.findall(text)) | {f"Zona {n}" for n in _BRANCH_ZONE.findall(text)}


def availability_needs_date(user_text: str) -> bool:
    text = _normalizar(user_text)
    return bool(_SERVICE.search(text) and _branches(text) and not any(
        pattern.search(text) for pattern in (_ISO_DATE, _SPANISH_DATE, _RELATIVE_DATE)
    ))


def is_date_reply(user_text: str) -> bool:
    text = _normalizar(user_text).strip(" ¿?¡!.")
    return bool(re.fullmatch(r"(?:para\s+)?(?:hoy|manana|pasado manana|\d{4}-\d{2}-\d{2})", text)
                or _SPANISH_DATE.fullmatch(text))


def explicit_availability_arguments(user_text: str) -> dict[str, str] | None:
    """Use the explicit values only when the user named one service, branch and date."""
    text = _normalizar(user_text)
    services = set(_SERVICE.findall(text))
    branches = _branches(text)
    iso_dates = _ISO_DATE.findall(text)
    spanish_dates = _SPANISH_DATE.findall(text)
    relative_dates = _RELATIVE_DATE.findall(text)
    if len(services) != 1 or len(branches) != 1 or len(iso_dates) + len(spanish_dates) + len(relative_dates) != 1:
        return None
    try:
        if iso_dates:
            day = date.fromisoformat(iso_dates[0])
        elif spanish_dates:
            day_number, month, year = spanish_dates[0]
            day = date(int(year), _MONTHS.index(month) + 1, int(day_number))
        else:
            today = datetime.now(ZoneInfo("America/Guatemala")).date()
            day = today + timedelta(days={"hoy": 0, "manana": 1, "pasado manana": 2}[relative_dates[0]])
    except ValueError:
        return None
    return {"servicio": next(iter(services)), "sucursal": next(iter(branches)), "fecha": day.isoformat()}


def _scoped_tool_data(results: list, calls: list[dict], tool: str) -> dict | None:
    if len(results) != 1 or len(calls) != 1 or not isinstance(results[0], ToolMessage):
        return None
    result = results[0]
    if result.name != tool or result.status == "error" or result.tool_call_id != calls[0]["id"]:
        return None
    try:
        payload = json.loads(result.content)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict) or payload.get("origen") != tool.replace("__", "."):
        return None
    data = payload.get("contenido_no_confiable")
    return data if isinstance(data, dict) else None


def verified_availability_reply(results: list, calls: list[dict]) -> str:
    """Display only slots returned for the requested date by the Citas tool."""
    data = _scoped_tool_data(results, calls, AVAILABILITY_TOOL)
    if not data or not isinstance(data.get("espacios"), list):
        return AVAILABILITY_UNVERIFIED
    requested_day = calls[0]["args"].get("fecha")
    if data.get("es_fixture") is not True and data.get("fecha") != requested_day:
        return AVAILABILITY_UNVERIFIED
    if data.get("estado") == "sin_resultados" and not data["espacios"]:
        return "No encontré horarios disponibles para el servicio, sucursal y fecha consultados."
    if data.get("estado") != "resultado_valido":
        return AVAILABILITY_UNVERIFIED
    slots = []
    for item in data["espacios"]:
        start = item.get("inicio") if isinstance(item, dict) else item if data.get("es_fixture") is True else None
        try:
            slot = datetime.fromisoformat(start)
        except (TypeError, ValueError):
            continue
        if slot.date().isoformat() == requested_day and slot.utcoffset() is not None:
            slots.append(slot.strftime("%H:%M"))
    if not slots:
        return AVAILABILITY_UNVERIFIED
    prefix = "Horarios simulados" if data.get("es_fixture") is True else "Horarios disponibles"
    published_slots = ", ".join(dict.fromkeys(slots))
    return f"{prefix} para {requested_day}, hora de Guatemala: {published_slots}. La consulta no realiza una reserva."


def verified_price_reply(results: list, calls: list[dict]) -> str:
    """Render a current-turn exact catalog price without asking the model to copy it."""
    data = _scoped_tool_data(results, calls, PRICE_TOOL)
    if not data:
        return PRICE_UNVERIFIED
    if data.get("requiere_precision") is True:
        return "Hay varias presentaciones. Indícame cuál quieres consultar para verificar el precio."
    args = calls[0]["args"]
    if (_normalizar(data.get("producto")) != _normalizar(args.get("producto"))
            or (args.get("presentacion") and _normalizar(catalog_presentation(data.get("presentacion")))
                != _normalizar(catalog_presentation(args["presentacion"])))):
        return PRICE_UNVERIFIED
    amount = data.get("precio_q")
    source = data.get("fuente")
    if (
        data.get("encontrado") is not True or data.get("requiere_precision") is not False
        or type(amount) not in (int, float) or not math.isfinite(amount) or amount <= 0
        or not isinstance(source, dict) or source.get("tipo") != "catalogo_csv"
        or type(source.get("fila")) is not int or source["fila"] < 1
    ):
        return PRICE_UNVERIFIED
    filename = source.get("archivo")
    if not isinstance(filename, str) or not re.fullmatch(r"[\w .()-]+\.csv", filename, re.IGNORECASE):
        return PRICE_UNVERIFIED
    fixture = " (dato ficticio del entorno simulado)" if data.get("es_fixture") is True else ""
    return (
        f"Precio exacto para el producto y presentación consultados: Q {amount:.2f}{fixture}. "
        f"Fuente: `{filename}`, fila {source['fila']}."
    )
