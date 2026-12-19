"""Abstracción desacoplada de inventario (#5 + punto de extensión limpio para #9)."""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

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
