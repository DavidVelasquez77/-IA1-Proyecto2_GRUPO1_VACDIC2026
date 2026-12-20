"""Abstracción desacoplada de inventario (#5 + punto de extensión limpio para #9)."""

from __future__ import annotations

import json
import re
import threading
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol
from urllib.parse import urlsplit

import anyio
import httpx
import jwt
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import MCPError

VISTA_INVENTARIO = "farmacia.vw_inventario_vigente"
COLUMNAS_INVENTARIO = (
    "producto_id",
    "producto",
    "principio_activo",
    "presentacion",
    "requiere_receta",
    "sucursal_id",
    "sucursal",
    "region",
    "estado_sucursal",
    "fecha_vigencia",
    "existencias",
)


class InventoryUnavailableError(RuntimeError):
    """El proveedor remoto de Base de datos no respondió o falló."""


@dataclass(frozen=True)
class InventoryRow:
    """Registro vigente alineado exactamente con las 11 columnas de vw_inventario_vigente."""

    producto_id: int
    producto: str
    principio_activo: str
    presentacion: str
    requiere_receta: bool
    sucursal_id: int
    sucursal: str
    region: str
    estado_sucursal: str
    fecha_vigencia: str
    existencias: int

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> InventoryRow:
        return cls(
            producto_id=int(data["producto_id"]),
            producto=str(data["producto"]),
            principio_activo=str(data["principio_activo"]),
            presentacion=str(data["presentacion"]),
            requiere_receta=bool(data["requiere_receta"]),
            sucursal_id=int(data["sucursal_id"]),
            sucursal=str(data["sucursal"]),
            region=str(data["region"]),
            estado_sucursal=str(data["estado_sucursal"]),
            fecha_vigencia=str(data["fecha_vigencia"]),
            existencias=int(data["existencias"]),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "producto_id": self.producto_id,
            "producto": self.producto,
            "principio_activo": self.principio_activo,
            "presentacion": self.presentacion,
            "requiere_receta": self.requiere_receta,
            "sucursal_id": self.sucursal_id,
            "sucursal": self.sucursal,
            "region": self.region,
            "estado_sucursal": self.estado_sucursal,
            "fecha_vigencia": self.fecha_vigencia,
            "existencias": self.existencias,
        }

    def to_zero_evidence_dict(self) -> dict[str, Any]:
        return {
            "producto_id": self.producto_id,
            "producto": self.producto,
            "principio_activo": self.principio_activo,
            "presentacion": self.presentacion,
            "sucursal_id": self.sucursal_id,
            "sucursal": self.sucursal,
            "fecha_vigencia": self.fecha_vigencia,
            "existencias": self.existencias,
        }


@dataclass(frozen=True)
class InventoryPage:
    """Una página retornada por Base de datos (`consultar`)."""

    rows: list[InventoryRow]
    limite_aplicado: int
    truncado: bool


class InventoryProvider(Protocol):
    """Interfaz que #9 implementará contra `BASE_DATOS_MCP_URL` sin tocar las tools."""

    async def fetch_page(
        self,
        medicamento: str,
        sucursal: str | None,
        cursor: tuple[int, int] | None,
        limit: int,
    ) -> InventoryPage:
        """Consulta una página ordenada determinísticamente por (producto_id, sucursal_id)."""


_UNSAFE_SQL_TOKENS = re.compile(r"(;|--|/\*|\*/|\$)")


def sanitize_sql_filter_value(raw: str, field_name: str) -> str:
    """Valida un término de búsqueda antes de construir el literal SQL seguro."""
    cleaned = raw.strip()
    if not cleaned or len(cleaned) > 120:
        raise ValueError(f"{field_name} tiene longitud inválida para consulta")
    if _UNSAFE_SQL_TOKENS.search(cleaned) or any(ord(ch) < 32 for ch in cleaned):
        raise ValueError(f"{field_name} contiene caracteres no permitidos")
    return cleaned.replace("'", "''")


def build_inventory_sql(
    medicamento: str,
    sucursal: str | None = None,
    cursor: tuple[int, int] | None = None,
) -> str:
    """Construye la sentencia SELECT de solo lectura conforme a contracts/medicina.md §4."""
    med_lit = sanitize_sql_filter_value(medicamento, "medicamento")
    clauses = [f"(LOWER(producto) = LOWER('{med_lit}') OR LOWER(principio_activo) = LOWER('{med_lit}'))"]
    if sucursal is not None:
        suc_lit = sanitize_sql_filter_value(sucursal, "sucursal")
        clauses.append(f"LOWER(sucursal) = LOWER('{suc_lit}')")
    if cursor is not None:
        pid, sid = int(cursor[0]), int(cursor[1])
        clauses.append(f"(producto_id, sucursal_id) > ({pid}, {sid})")
    cols = ", ".join(COLUMNAS_INVENTARIO)
    where_sql = " AND ".join(clauses)
    return f"SELECT {cols} FROM {VISTA_INVENTARIO} WHERE {where_sql} ORDER BY producto_id, sucursal_id"


def _norm_compare(text: str) -> str:
    """Normaliza espacios, acentos y guiones bajos para empate flexible de fixtures."""
    lowered = text.strip().lower().replace("_", " ")
    decomposed = unicodedata.normalize("NFD", lowered)
    without_marks = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", without_marks)


class FixtureInventoryProvider:
    """Proveedor en memoria respaldado por archivo JSON ficticio (usado en #5 y pruebas)."""

    def __init__(self, fixture_path: Path, *, force_unavailable: bool = False) -> None:
        self.fixture_path = Path(fixture_path)
        self.force_unavailable = force_unavailable
        data = json.loads(self.fixture_path.read_text(encoding="utf-8"))
        self._unavailable_triggers = {_norm_compare(x) for x in data.get("unavailable_triggers", [])}
        self._rows = sorted(
            (InventoryRow.from_dict(r) for r in data.get("rows", [])),
            key=lambda row: (row.producto_id, row.sucursal_id),
        )

    async def fetch_page(
        self,
        medicamento: str,
        sucursal: str | None,
        cursor: tuple[int, int] | None,
        limit: int,
    ) -> InventoryPage:
        med_norm = _norm_compare(medicamento)
        if self.force_unavailable or med_norm in self._unavailable_triggers:
            raise InventoryUnavailableError(
                "El servidor MCP de Base de datos no respondió dentro del tiempo límite; no es posible confirmar existencias."
            )

        suc_norm = _norm_compare(sucursal) if sucursal is not None else None
        matched = [
            row
            for row in self._rows
            if (med_norm in {_norm_compare(row.producto), _norm_compare(row.principio_activo)})
            and (suc_norm is None or _norm_compare(row.sucursal) == suc_norm)
            and (cursor is None or (row.producto_id, row.sucursal_id) > cursor)
        ]
        page_rows = matched[:limit]
        truncado = len(matched) > limit
        return InventoryPage(rows=page_rows, limite_aplicado=limit, truncado=truncado)


class UnavailableInventoryProvider:
    """Proveedor auxiliar para simular indisponibilidad total en pruebas."""

    async def fetch_page(
        self,
        medicamento: str,
        sucursal: str | None,
        cursor: tuple[int, int] | None,
        limit: int,
    ) -> InventoryPage:
        raise InventoryUnavailableError(
            "El servidor MCP de Base de datos no respondió dentro del tiempo límite; no es posible confirmar existencias."
        )


def _iter_leaf_exceptions(exc: BaseException) -> list[BaseException]:
    """Desenvuelve ExceptionGroup/BaseExceptionGroup para diagnosticar fallos de red/HTTP."""
    if isinstance(exc, BaseExceptionGroup):
        leaves: list[BaseException] = []
        for sub in exc.exceptions:
            leaves.extend(_iter_leaf_exceptions(sub))
        return leaves
    return [exc]


def _extract_mcp_query_output(result: Any) -> dict[str, Any]:
    """Extrae y valida QueryOutput desde structuredContent o content JSON del tool consultar."""
    is_error = bool(getattr(result, "is_error", False) or getattr(result, "isError", False))
    if is_error:
        raise InventoryUnavailableError(
            "El servidor MCP de Base de datos rechazó la consulta de inventario vigente."
        )

    payload = getattr(result, "structured_content", None)
    if payload is None:
        payload = getattr(result, "structuredContent", None)
    if payload is None:
        for block in getattr(result, "content", None) or []:
            text = getattr(block, "text", None)
            if isinstance(text, str) and text.strip():
                try:
                    payload = json.loads(text)
                    break
                except json.JSONDecodeError as exc:
                    raise InventoryUnavailableError(
                        "El servidor MCP de Base de datos devolvió JSON inválido."
                    ) from exc

    if not isinstance(payload, dict):
        raise InventoryUnavailableError(
            "El servidor MCP de Base de datos devolvió una estructura inesperada."
        )

    required_keys = {
        "columnas",
        "filas",
        "total_filas",
        "limite_aplicado",
        "truncado",
        "sql_ejecutado",
    }
    if not required_keys.issubset(payload.keys()):
        raise InventoryUnavailableError(
            "La respuesta de Base de datos no contiene el esquema completo de consultar."
        )

    columnas = payload["columnas"]
    filas = payload["filas"]
    truncado = payload["truncado"]
    limite_aplicado = payload["limite_aplicado"]
    total_filas = payload["total_filas"]
    sql_ejecutado = payload["sql_ejecutado"]

    if (
        not isinstance(columnas, list)
        or not all(isinstance(col, str) for col in columnas)
        or not isinstance(filas, list)
        or not isinstance(truncado, bool)
        or not isinstance(limite_aplicado, int)
        or isinstance(limite_aplicado, bool)
        or not isinstance(total_filas, int)
        or isinstance(total_filas, bool)
        or not isinstance(sql_ejecutado, str)
    ):
        raise InventoryUnavailableError(
            "Tipos inválidos en QueryOutput de Base de datos."
        )

    if not set(COLUMNAS_INVENTARIO).issubset(set(columnas)):
        raise InventoryUnavailableError(
            "La respuesta de Base de datos omitió columnas obligatorias de farmacia.vw_inventario_vigente."
        )

    return payload


def _parse_inventory_rows(payload: dict[str, Any]) -> list[InventoryRow]:
    """Convierte las filas tabulares de QueryOutput en objetos InventoryRow validados."""
    columnas: list[str] = payload["columnas"]
    filas: list[Any] = payload["filas"]
    rows: list[InventoryRow] = []

    for raw_row in filas:
        if not isinstance(raw_row, list) or len(raw_row) != len(columnas):
            raise InventoryUnavailableError(
                "Una fila de Base de datos no coincide con las columnas declaradas."
            )
        row_map = dict(zip(columnas, raw_row, strict=True))
        for int_key in ("producto_id", "sucursal_id", "existencias"):
            val = row_map.get(int_key)
            if not isinstance(val, int) or isinstance(val, bool):
                raise InventoryUnavailableError(
                    f"Columna entera inválida en inventario vigente: {int_key}"
                )
        if row_map["existencias"] < 0:
            raise InventoryUnavailableError("Existencias negativas inválidas en inventario vigente.")
        if not isinstance(row_map.get("requiere_receta"), bool):
            raise InventoryUnavailableError("Columna booleana inválida en inventario vigente: requiere_receta")
        for str_key in ("producto", "principio_activo", "presentacion", "sucursal", "region", "estado_sucursal", "fecha_vigencia"):
            if not isinstance(row_map.get(str_key), str) or not row_map[str_key].strip():
                raise InventoryUnavailableError(
                    f"Columna de texto inválida o nula en inventario vigente: {str_key}"
                )
        rows.append(InventoryRow.from_dict(row_map))
    return rows


class BaseDatosMCPInventoryProvider:
    """Proveedor real de inventario hacia Base de datos (`:8004/mcp`) vía Streamable HTTP."""

    def __init__(
        self,
        base_url: str,
        *,
        jwt_secret: str,
        jwt_issuer: str = "robotin",
        service_sub: str = "svc-medicina",
        service_origin: str = "",
        timeout_seconds: float = 7.0,
        token_ttl_seconds: int = 300,
        renew_margin_seconds: int = 30,
        clock: Callable[[], float] | None = None,
    ) -> None:
        cleaned_url = base_url.strip()
        parsed = urlsplit(cleaned_url)
        if (
            parsed.scheme.lower() not in {"http", "https"}
            or not parsed.netloc
            or parsed.query
            or parsed.fragment
            or not parsed.path.rstrip("/").endswith("/mcp")
        ):
            raise ValueError("BASE_DATOS_MCP_URL debe ser una URL http(s)://... válida terminando en /mcp")
        cleaned_secret = jwt_secret.strip()
        if len(cleaned_secret) < 16:
            raise ValueError("ROBOTIN_JWT_SECRET es obligatorio y debe tener al menos 16 caracteres")
        cleaned_sub = service_sub.strip()
        if not cleaned_sub.startswith("svc-"):
            raise ValueError("MEDICINA_SERVICE_SUB debe iniciar con 'svc-'")
        if token_ttl_seconds < 30 or token_ttl_seconds > 300:
            raise ValueError("token_ttl_seconds debe estar entre 30 y 300 segundos")

        self.base_url = cleaned_url.rstrip("/")
        self._jwt_secret = cleaned_secret
        self.jwt_issuer = jwt_issuer.strip() or "robotin"
        self.service_sub = cleaned_sub
        self.service_origin = service_origin.strip().rstrip("/")
        self.timeout_seconds = float(timeout_seconds)
        self.token_ttl_seconds = token_ttl_seconds
        self.renew_margin_seconds = min(renew_margin_seconds, max(1, token_ttl_seconds // 3))
        self._clock = clock or time.time
        self._token_lock = threading.Lock()
        self._cached_token: str | None = None
        self._cached_exp: int = 0

    def get_service_token(self) -> str:
        """Devuelve un JWT HS256 vigente de servicio y lo renueva automáticamente antes de vencer."""
        now_int = int(self._clock())
        with self._token_lock:
            if (
                self._cached_token is not None
                and now_int < (self._cached_exp - self.renew_margin_seconds)
            ):
                return self._cached_token

            exp = now_int + self.token_ttl_seconds
            claims = {
                "iss": self.jwt_issuer,
                "sub": self.service_sub,
                "rol": "farmaceutico",
                "iat": now_int,
                "exp": exp,
            }
            token = jwt.encode(claims, self._jwt_secret, algorithm="HS256")
            self._cached_token = token
            self._cached_exp = exp
            return token

    async def fetch_page(
        self,
        medicamento: str,
        sucursal: str | None,
        cursor: tuple[int, int] | None,
        limit: int,
    ) -> InventoryPage:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 500:
            raise ValueError("El límite de paginación debe ser un entero entre 1 y 500")

        sql = build_inventory_sql(medicamento, sucursal, cursor)
        headers = {"Authorization": f"Bearer {self.get_service_token()}"}
        if self.service_origin:
            headers["Origin"] = self.service_origin

        timeout = httpx.Timeout(self.timeout_seconds)
        try:
            with anyio.fail_after(self.timeout_seconds):
                async with httpx.AsyncClient(headers=headers, timeout=timeout) as http_client:
                    async with streamable_http_client(
                        self.base_url,
                        http_client=http_client,
                        terminate_on_close=False,
                    ) as (read, write):
                        async with ClientSession(read, write) as session:
                            await session.initialize()
                            result = await session.call_tool(
                                "consultar",
                                {"sql": sql, "limite": limit},
                                read_timeout_seconds=self.timeout_seconds,
                            )
        except InventoryUnavailableError:
            raise
        except TimeoutError as exc:
            raise InventoryUnavailableError(
                "El servidor MCP de Base de datos excedió el tiempo límite; no es posible confirmar existencias."
            ) from exc
        except BaseException as exc:
            leaves = _iter_leaf_exceptions(exc)
            for leaf in leaves:
                if isinstance(leaf, (TimeoutError, httpx.TimeoutException)):
                    raise InventoryUnavailableError(
                        "El servidor MCP de Base de datos excedió el tiempo límite; no es posible confirmar existencias."
                    ) from exc
                if isinstance(leaf, httpx.HTTPStatusError):
                    status = leaf.response.status_code
                    if status in (401, 403):
                        raise InventoryUnavailableError(
                            f"El servidor MCP de Base de datos rechazó la autorización de servicio (HTTP {status})."
                        ) from exc
                    raise InventoryUnavailableError(
                        f"El servidor MCP de Base de datos respondió error HTTP {status}."
                    ) from exc
                if isinstance(leaf, (httpx.HTTPError, MCPError)):
                    raise InventoryUnavailableError(
                        "El servidor MCP de Base de datos no respondió o devolvió un error de protocolo."
                    ) from exc
            if isinstance(exc, Exception):
                raise InventoryUnavailableError(
                    "No fue posible comunicarse con el servidor MCP de Base de datos."
                ) from exc
            raise

        payload = _extract_mcp_query_output(result)
        rows = _parse_inventory_rows(payload)
        return InventoryPage(
            rows=rows,
            limite_aplicado=int(payload["limite_aplicado"]),
            truncado=bool(payload["truncado"]),
        )


class InventoryService:
    """Reglas compartidas de consumo de inventario sobre cualquier InventoryProvider."""

    def __init__(
        self,
        provider: InventoryProvider,
        *,
        page_limit: int = 100,
        max_pages: int = 5,
    ) -> None:
        self.provider = provider
        self.page_limit = page_limit
        self.max_pages = max_pages

    async def revisar_existencias(
        self,
        medicamento: str,
        sucursal: str | None = None,
        *,
        page_limit: int | None = None,
        max_pages: int | None = None,
    ) -> dict[str, Any]:
        eff_limit = page_limit or self.page_limit
        eff_max_pages = max_pages or self.max_pages
        cursor: tuple[int, int] | None = None
        collected: dict[tuple[int, int], InventoryRow] = {}
        paginas = 0
        truncado = False

        try:
            while paginas < eff_max_pages:
                paginas += 1
                page = await self.provider.fetch_page(medicamento, sucursal, cursor, eff_limit)
                for row in page.rows:
                    collected[(row.producto_id, row.sucursal_id)] = row
                truncado = page.truncado
                if not page.truncado or not page.rows:
                    break
                last = page.rows[-1]
                cursor = (last.producto_id, last.sucursal_id)
        except InventoryUnavailableError:
            return {
                "estado": "servicio_indisponible",
                "error_code": "INVENTORY_UNAVAILABLE",
                "disponible_servicio": False,
                "vista": VISTA_INVENTARIO,
                "items": [],
                "message": "El servidor MCP de Base de datos no respondió dentro del tiempo límite; no es posible confirmar existencias.",
            }
        except Exception:
            return {
                "estado": "servicio_indisponible",
                "error_code": "INVENTORY_UNAVAILABLE",
                "disponible_servicio": False,
                "vista": VISTA_INVENTARIO,
                "items": [],
                "message": "No fue posible consultar el inventario vigente en Base de datos.",
            }

        all_rows = sorted(collected.values(), key=lambda row: (row.producto_id, row.sucursal_id))
        resultado_parcial = truncado

        if not all_rows:
            return {
                "estado": "sin_resultados",
                "motivo": "no_encontrado",
                "vista": VISTA_INVENTARIO,
                "requiere_precision": False,
                "paginas_consultadas": paginas,
                "resultado_parcial": resultado_parcial,
                "truncado": truncado,
                "total_filas_consultadas": 0,
                "items": [],
                "sucursales_sin_existencias": [],
                "total_filas": 0,
            }

        distinct_products = {(row.producto_id, row.presentacion) for row in all_rows}
        requiere_precision = len(distinct_products) > 1
        positive_rows = [row for row in all_rows if row.existencias > 0]
        zero_rows = [row for row in all_rows if row.existencias == 0]

        if sucursal is not None:
            if not positive_rows:
                return {
                    "estado": "sin_resultados",
                    "motivo": "existencias_cero",
                    "vista": VISTA_INVENTARIO,
                    "requiere_precision": requiere_precision,
                    "paginas_consultadas": paginas,
                    "resultado_parcial": resultado_parcial,
                    "truncado": truncado,
                    "total_filas_consultadas": len(all_rows),
                    "items": [row.to_dict() for row in all_rows],
                    "sucursales_sin_existencias": [row.to_zero_evidence_dict() for row in zero_rows],
                    "total_filas": len(all_rows),
                }
            return {
                "estado": "resultado_valido",
                "motivo": "multiples_productos_sin_fusionar" if requiere_precision else None,
                "vista": VISTA_INVENTARIO,
                "requiere_precision": requiere_precision,
                "paginas_consultadas": paginas,
                "resultado_parcial": resultado_parcial,
                "truncado": truncado,
                "total_filas_consultadas": len(all_rows),
                "items": [row.to_dict() for row in positive_rows],
                "sucursales_sin_existencias": [row.to_zero_evidence_dict() for row in zero_rows],
                "total_filas": len(positive_rows),
            }

        # Consulta sin sucursal (todas las sucursales): conserva evidencia de existencias=0 antes de filtrar
        if not positive_rows:
            return {
                "estado": "sin_resultados",
                "motivo": "existencias_cero_todas_sucursales",
                "vista": VISTA_INVENTARIO,
                "requiere_precision": requiere_precision,
                "paginas_consultadas": paginas,
                "resultado_parcial": resultado_parcial,
                "truncado": truncado,
                "total_filas_consultadas": len(all_rows),
                "items": [],
                "sucursales_sin_existencias": [row.to_zero_evidence_dict() for row in zero_rows],
                "total_filas": 0,
            }

        return {
            "estado": "resultado_valido",
            "motivo": "multiples_productos_sin_fusionar" if requiere_precision else None,
            "vista": VISTA_INVENTARIO,
            "requiere_precision": requiere_precision,
            "paginas_consultadas": paginas,
            "resultado_parcial": resultado_parcial,
            "truncado": truncado,
            "total_filas_consultadas": len(all_rows),
            "items": [row.to_dict() for row in positive_rows],
            "sucursales_sin_existencias": [row.to_zero_evidence_dict() for row in zero_rows],
            "total_filas": len(positive_rows),
        }
