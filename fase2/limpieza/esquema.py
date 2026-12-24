"""Columnas, tipos y llaves de los cinco CSV según fase2/docs/diccionario-datos.md."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Columna:
    nombre: str
    tipo: str  # entero, texto, dimension, fecha, timestamp, booleano, decimal, correo
    obligatoria: bool = True
    pii: bool = False
    minimo: Decimal | None = None
    minimo_exclusivo: bool = False
    maximo: Decimal | None = None


@dataclass(frozen=True)
class Tabla:
    nombre: str
    pk: str
    columnas: tuple[Columna, ...]
    referencias: tuple[tuple[str, str], ...] = ()  # (columna, tabla padre)

    @property
    def encabezado(self) -> list[str]:
        return [c.nombre for c in self.columnas]


CERO = Decimal("0")

TABLAS: dict[str, Tabla] = {
    "sucursal": Tabla(
        "sucursal",
        "sucursal_id",
        (
            Columna("sucursal_id", "entero"),
            Columna("nombre", "texto"),
            Columna("region", "dimension"),
            Columna("fecha_apertura", "fecha"),
            Columna("estado", "dimension"),
        ),
    ),
    "cliente": Tabla(
        "cliente",
        "cliente_id",
        (
            Columna("cliente_id", "entero"),
            Columna("nombre", "texto", pii=True),
            Columna("genero", "dimension", obligatoria=False),
            Columna("fecha_nacimiento", "fecha", obligatoria=False),
            Columna("correo", "correo", obligatoria=False, pii=True),
            Columna("municipio", "dimension", obligatoria=False),
            Columna("afiliado_lealtad", "booleano"),
            Columna("fecha_registro", "fecha"),
        ),
    ),
    "producto": Tabla(
        "producto",
        "producto_id",
        (
            Columna("producto_id", "entero"),
            Columna("nombre", "texto"),
            Columna("principio_activo", "texto"),
            Columna("laboratorio", "texto"),
            Columna("presentacion", "texto"),
            Columna("categoria", "dimension"),
            Columna("precio_venta", "decimal", minimo=CERO, minimo_exclusivo=True),
            Columna("costo", "decimal", minimo=CERO),
            Columna("requiere_receta", "booleano"),
        ),
    ),
    "venta": Tabla(
        "venta",
        "venta_id",
        (
            Columna("venta_id", "entero"),
            Columna("fecha", "timestamp"),
            Columna("sucursal_id", "entero"),
            Columna("cliente_id", "entero", obligatoria=False),
            Columna("total", "decimal", minimo=CERO),
        ),
        referencias=(("sucursal_id", "sucursal"), ("cliente_id", "cliente")),
    ),
    "detalle_venta": Tabla(
        "detalle_venta",
        "detalle_id",
        (
            Columna("detalle_id", "entero"),
            Columna("venta_id", "entero"),
            Columna("producto_id", "entero"),
            Columna("cantidad", "entero", minimo=CERO, minimo_exclusivo=True),
            Columna("precio_unitario", "decimal", minimo=CERO, minimo_exclusivo=True),
            Columna("descuento", "decimal", minimo=CERO, maximo=Decimal("100")),
        ),
        referencias=(("venta_id", "venta"), ("producto_id", "producto")),
    ),
}

# Orden de proceso: primero los padres, para verificar referencias con filas ya limpias.
ORDEN = ("sucursal", "cliente", "producto", "venta", "detalle_venta")

# Dominios cerrados: un valor fuera de ellos se reporta y no se fuerza.
DOMINIOS = {("sucursal", "estado"): {"abierta", "cerrada"}, ("cliente", "genero"): {"femenino", "masculino"}}
