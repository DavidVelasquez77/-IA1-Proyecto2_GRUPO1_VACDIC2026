"""Fechas, zona horaria e intervalos [inicio, fin) de la sección 4 del contrato."""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta, timezone

from .errores import CitasError

# Guatemala no usa horario de verano: el desfase fijo evita depender de tzdata.
ZONA = timezone(timedelta(hours=-6), "America/Guatemala")
NOMBRE_ZONA = "America/Guatemala"
_FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}$")

Intervalo = tuple[datetime, datetime]


def parse_fecha(texto: object, campo: str = "fecha") -> date:
    if not isinstance(texto, str) or not _FECHA.match(texto):
        raise CitasError("VALIDATION_ERROR", "La fecha debe tener el formato YYYY-MM-DD.", campo)
    try:
        return date.fromisoformat(texto)
    except ValueError:
        raise CitasError("VALIDATION_ERROR", "La fecha no existe en el calendario.", campo) from None


def parse_inicio(texto: object, campo: str = "inicio") -> datetime:
    if not isinstance(texto, str) or "T" not in texto:
        raise CitasError("VALIDATION_ERROR", "El inicio debe ser ISO 8601, por ejemplo 2026-12-22T09:00:00-06:00.", campo)
    try:
        valor = datetime.fromisoformat(texto)
    except ValueError:
        raise CitasError("VALIDATION_ERROR", "El inicio debe ser ISO 8601, por ejemplo 2026-12-22T09:00:00-06:00.", campo) from None
    if valor.tzinfo is None:
        valor = valor.replace(tzinfo=ZONA)
    return valor.astimezone(ZONA)


def iso(valor: datetime) -> str:
    return valor.astimezone(ZONA).isoformat()


def local(fecha: date, hora: time) -> datetime:
    return datetime.combine(fecha, hora, tzinfo=ZONA)


def rango_dia(fecha: date) -> Intervalo:
    inicio = local(fecha, time(0))
    return inicio, inicio + timedelta(days=1)


def traslapa(a: Intervalo, b: Intervalo) -> bool:
    """Intervalos semiabiertos: 09:00-09:30 y 09:30-10:00 no se traslapan."""
    return a[0] < b[1] and b[0] < a[1]


def cabe_en_bloques(intervalo: Intervalo, fecha: date, bloques: list[tuple[time, time]]) -> bool:
    return any(local(fecha, ini) <= intervalo[0] and intervalo[1] <= local(fecha, fin) for ini, fin in bloques)


def espacios(
    fecha: date,
    bloques: list[tuple[time, time]],
    duracion_min: int,
    paso_min: int,
    ocupados: list[Intervalo],
    desde: datetime | None = None,
) -> list[Intervalo]:
    """Espacios donde cabe la duración completa, avanzando en pasos desde hora_inicio."""
    duracion = timedelta(minutes=duracion_min)
    paso = timedelta(minutes=paso_min)
    libres: list[Intervalo] = []
    for ini, fin in sorted(bloques):
        cursor = local(fecha, ini)
        limite = local(fecha, fin)
        while cursor + duracion <= limite:
            candidato = (cursor, cursor + duracion)
            if (desde is None or cursor > desde) and not any(traslapa(candidato, o) for o in ocupados):
                libres.append(candidato)
            cursor += paso
    return libres
