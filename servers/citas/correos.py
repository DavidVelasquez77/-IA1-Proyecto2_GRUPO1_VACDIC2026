"""Origen del correo del cliente para las invitaciones.

El correo no viaja en el JWT ni en los argumentos de las tools. Mientras se acuerda con
David y Diego la fuente oficial, se lee de un archivo local fuera del repositorio
(CITAS_CORREOS_FILE) con el formato de `correos.example.json`. El correo nunca se
devuelve en respuestas ni se escribe en trazas o casos de reconciliación.
"""

from __future__ import annotations

import json
import re
from typing import Protocol

_CORREO = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def correo_valido(texto: object) -> bool:
    return isinstance(texto, str) and len(texto) <= 254 and bool(_CORREO.match(texto.strip()))


class DirectorioCorreos(Protocol):
    def correo_de(self, cliente_id: int) -> str | None: ...


class DirectorioFijo:
    def __init__(self, correos: dict[int, str]) -> None:
        self._correos = dict(correos)

    def correo_de(self, cliente_id: int) -> str | None:
        correo = self._correos.get(cliente_id)
        return correo.strip() if correo_valido(correo) else None

    @classmethod
    def desde_archivo(cls, ruta: str) -> DirectorioFijo:
        with open(ruta, encoding="utf-8") as archivo:
            datos = json.load(archivo)
        clientes = datos.get("clientes") if isinstance(datos, dict) else None
        if not isinstance(clientes, dict):
            raise ValueError("El archivo de correos debe tener un objeto 'clientes'")
        return cls({int(k): v for k, v in clientes.items() if str(k).isdigit()})
