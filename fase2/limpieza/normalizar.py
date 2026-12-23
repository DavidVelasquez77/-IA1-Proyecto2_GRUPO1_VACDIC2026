"""Conversión controlada de texto a cada tipo. Nada se adivina: lo dudoso se informa."""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

# America/Guatemala no usa horario de verano.
ZONA = timezone(timedelta(hours=-6), "America/Guatemala")

_ESPACIOS = re.compile(r"\s+")
_ENTERO = re.compile(r"^[+-]?\d+(\.0+)?$")
_DECIMAL = re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)$")
_CORREO = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_ISO_ESTRUCTURA = re.compile(r"^\d{4}-\d{1,2}-\d{1,2}([ T]\d{1,2}:\d{2}(:\d{2})?)?$")
_FECHA_SUELTA = re.compile(r"^(\d{1,4})[-/.](\d{1,2})[-/.](\d{1,4})")
VERDADEROS = {"si", "true", "1", "verdadero", "s"}
FALSOS = {"no", "false", "0", "falso", "n"}


class ValorInvalido(ValueError):
    """El valor no se puede convertir al tipo de la columna."""


class FechaImposible(ValorInvalido):
    """Coincide con un formato aceptado, pero la fecha no existe (R05)."""


class FechaAmbigua(ValorInvalido):
    """No coincide con un formato configurado o admite varias lecturas (R06)."""

    def __init__(self, mensaje: str, interpretaciones: list[str] | None = None) -> None:
        super().__init__(mensaje)
        self.interpretaciones = interpretaciones or []


def sin_acentos(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c))


def texto(crudo: str | None) -> str | None:
    """R03: recorta y colapsa espacios. Vacío equivale a nulo."""
    if crudo is None:
        return None
    limpio = _ESPACIOS.sub(" ", crudo).strip()
    return limpio or None


def entero(valor: str) -> int:
    """R02: solo enteros exactos; "15.0" se acepta, "15.5" no."""
    if not _ENTERO.match(valor):
        raise ValorInvalido(f"'{valor}' no es un entero exacto")
    return int(Decimal(valor))


def decimal(valor: str) -> Decimal:
    if not _DECIMAL.match(valor):
        raise ValorInvalido(f"'{valor}' no es un número decimal")
    try:
        return Decimal(valor).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except InvalidOperation:
        raise ValorInvalido(f"'{valor}' no es un número decimal") from None


def booleano(valor: str) -> bool:
    """R08: tabla explícita de representaciones."""
    clave = sin_acentos(valor).casefold()
    if clave in VERDADEROS:
        return True
    if clave in FALSOS:
        return False
    raise ValorInvalido(f"'{valor}' no es un booleano reconocido")


def correo_valido(valor: str) -> bool:
    return bool(_CORREO.match(valor))


def _patron(formato: str) -> re.Pattern[str]:
    partes = {"%Y": r"\d{4}", "%m": r"\d{1,2}", "%d": r"\d{1,2}", "%H": r"\d{1,2}", "%M": r"\d{1,2}", "%S": r"\d{1,2}", "%y": r"\d{2}"}
    regex = re.escape(formato)
    for codigo, sub in partes.items():
        regex = regex.replace(re.escape(codigo), sub)
    return re.compile(f"^{regex}$")


def _interpretaciones(valor: str) -> list[str]:
    """Lecturas posibles de una fecha sin formato declarado, solo para el reporte."""
    m = _FECHA_SUELTA.match(valor)
    if not m:
        return []
    a, b, c = m.groups()
    lecturas = []
    for dia, mes, anio in ((a, b, c), (b, a, c), (c, b, a)):
        anio_n = int(anio) + (2000 if len(anio) == 2 else 0)
        try:
            lecturas.append(date(anio_n, int(mes), int(dia)).isoformat())
        except ValueError:
            continue
    return sorted(set(lecturas))


def momento(valor: str, formatos: list[str]) -> datetime:
    """R04-R06: ISO 8601 o un formato configurado. Sin desfase se interpreta en Guatemala."""
    try:
        leido = datetime.fromisoformat(valor)
    except ValueError:
        leido = None
    if leido is None:
        candidatos: list[datetime] = []
        imposible = False
        for formato in formatos:
            if not _patron(formato).match(valor):
                continue
            try:
                candidatos.append(datetime.strptime(valor, formato))
            except ValueError:
                imposible = True
        distintos = sorted(set(candidatos))
        if len(distintos) > 1:
            raise FechaAmbigua(f"'{valor}' admite varias lecturas", [d.isoformat() for d in distintos])
        if not distintos:
            # Año-mes-día con estructura ISO no es ambiguo: si no parseó, la fecha no existe.
            if imposible or _ISO_ESTRUCTURA.match(valor):
                raise FechaImposible(f"'{valor}' no existe en el calendario")
            raise FechaAmbigua(f"'{valor}' no coincide con un formato configurado", _interpretaciones(valor))
        leido = distintos[0]
    if leido.tzinfo is None:
        leido = leido.replace(tzinfo=ZONA)
    return leido.astimezone(ZONA)


def es_iso(valor: str) -> bool:
    try:
        datetime.fromisoformat(valor)
        return True
    except ValueError:
        return False
