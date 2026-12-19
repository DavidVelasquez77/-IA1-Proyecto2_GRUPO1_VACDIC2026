"""Errores de negocio con la forma de la sección 9 de contracts/citas.md."""

from __future__ import annotations

from typing import Any

MENSAJES = {
    "FORBIDDEN_ROLE": "Su rol no tiene acceso a esta operación de Citas.",
    "FORBIDDEN_SCOPE": "Solo puede operar citas de su sucursal.",
    "VALIDATION_ERROR": "Los datos enviados no son válidos.",
    "SERVICIO_NO_ENCONTRADO": "No existe ese servicio.",
    "SUCURSAL_NO_ENCONTRADA": "La sucursal no existe o no atiende ese servicio.",
    "FUERA_DE_HORARIO": "La sucursal no atiende ese servicio en el horario solicitado.",
    "HORARIO_NO_DISPONIBLE": "El horario solicitado ya no está disponible en esa sucursal.",
    "CITA_NO_ENCONTRADA": "No existe una cita con ese identificador en su alcance.",
    "ESTADO_INVALIDO": "La cita no está en un estado que permita esta operación.",
    "PLAZO_CANCELACION_VENCIDO": "Ya venció el plazo para cancelar esta cita.",
    "CALENDAR_UNAVAILABLE": "No se pudo consultar el calendario. Intente de nuevo.",
    "DB_UNAVAILABLE": "La base de Citas no respondió. Intente de nuevo.",
}

# Mensajes propios para el gerente, que solo lee.
SOLO_LECTURA_GERENTE = "El rol gerente tiene acceso de solo lectura a Citas."


class CitasError(Exception):
    """Error que se devuelve a Robotín como resultado MCP con isError."""

    def __init__(self, code: str, mensaje: str | None = None, campo: str | None = None, **extra: Any) -> None:
        if code not in MENSAJES:
            raise ValueError(f"Código de error desconocido: {code}")
        self.code = code
        self.mensaje = mensaje or MENSAJES[code]
        self.campo = campo
        self.extra = extra
        super().__init__(f"{code}: {self.mensaje}")

    def respuesta(self) -> dict[str, Any]:
        cuerpo: dict[str, Any] = {"estado": "error", "error_code": self.code, "mensaje": self.mensaje}
        if self.campo:
            cuerpo["campo"] = self.campo
        cuerpo["data_returned"] = False
        cuerpo.update(self.extra)
        return cuerpo
