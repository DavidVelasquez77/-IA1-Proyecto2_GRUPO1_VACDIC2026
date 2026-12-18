"""Reglas de negocio de Citas. El servidor MCP solo traduce entre esta capa y el protocolo."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from .auth import Identidad
from .calendario import Calendario, CalendarioError
from .config import Config
from .errores import SOLO_LECTURA_GERENTE, CitasError
from .repositorio import Repositorio, Transaccion
from .tiempo import NOMBRE_ZONA, ZONA, espacios, iso, parse_fecha, rango_dia


def ahora_local() -> datetime:
    return datetime.now(ZONA)


def _texto(valor: object, campo: str) -> str:
    if not isinstance(valor, str) or not valor.strip():
        raise CitasError("VALIDATION_ERROR", f"El campo {campo} es obligatorio y debe ser texto.", campo)
    return valor.strip()


class CitasService:
    def __init__(
        self,
        config: Config,
        repositorio: Repositorio,
        calendario: Calendario,
        reloj: Callable[[], datetime] = ahora_local,
    ) -> None:
        self.config = config
        self.repo = repositorio
        self.calendario = calendario
        self.reloj = reloj

    # Validaciones comunes
    def _exigir_rol(self, identidad: Identidad, permitidos: set[str], mensaje: str | None = None) -> None:
        if identidad.rol not in permitidos:
            if identidad.rol == "gerente" and mensaje is None:
                mensaje = SOLO_LECTURA_GERENTE
            raise CitasError("FORBIDDEN_ROLE", mensaje)

    def _validar_rango_fecha(self, fecha: date, campo: str = "fecha") -> None:
        hoy = self.reloj().astimezone(ZONA).date()
        if fecha < hoy:
            raise CitasError("VALIDATION_ERROR", "La fecha ya pasó.", campo)
        if fecha > hoy + timedelta(days=self.config.dias_maximos):
            raise CitasError(
                "VALIDATION_ERROR", f"Solo se puede consultar hasta {self.config.dias_maximos} días adelante.", campo
            )

    @staticmethod
    def _servicio(tx: Transaccion, texto: str) -> dict[str, Any]:
        servicio = tx.resolver_servicio(texto)
        if servicio is None:
            raise CitasError("SERVICIO_NO_ENCONTRADO", campo="servicio")
        return servicio

    @staticmethod
    def _sucursal(tx: Transaccion, texto: str, servicio_id: str | None = None) -> dict[str, Any]:
        sucursal = tx.resolver_sucursal(texto, servicio_id)
        if sucursal is None:
            raise CitasError("SUCURSAL_NO_ENCONTRADA", campo="sucursal")
        return sucursal

    @staticmethod
    def _exigir_sucursal_propia(identidad: Identidad, sucursal_id: int, mensaje: str | None = None) -> None:
        if identidad.rol == "farmaceutico" and identidad.sucursal_id != sucursal_id:
            raise CitasError("FORBIDDEN_SCOPE", mensaje, "sucursal")

    def _ocupado_calendar(self, tx: Transaccion, sucursal_id: int, desde: datetime, hasta: datetime):
        calendarios = tx.calendarios(sucursal_id)
        try:
            return self.calendario.freebusy(calendarios, desde, hasta)
        except CalendarioError:
            raise CitasError("CALENDAR_UNAVAILABLE") from None

    # Lecturas
    def listar_servicios(self, identidad: Identidad) -> dict[str, Any]:
        with self.repo.transaccion(identidad) as tx:
            servicios = tx.servicios()
            sucursales = tx.sucursales_de_servicios()
        salida = []
        for s in servicios:
            salida.append(
                {
                    "servicio_id": s["servicio_id"],
                    "nombre": s["nombre"],
                    "duracion_min": s["duracion_min"],
                    "plazo_cancelacion_horas": s["plazo_cancelacion_horas"],
                    "sucursales": [
                        {"sucursal_id": x["sucursal_id"], "sucursal": x["sucursal_nombre"]}
                        for x in sucursales
                        if x["servicio_id"] == s["servicio_id"]
                    ],
                }
            )
        if not salida:
            return {"estado": "sin_resultados", "servicios": []}
        return {"estado": "resultado_valido", "servicios": salida}

    def catalogo(self, identidad: Identidad) -> dict[str, Any]:
        """Recurso citas://servicios: catálogo con horarios, sin IDs de calendario."""
        base = self.listar_servicios(identidad)
        with self.repo.transaccion(identidad) as tx:
            horarios = tx.horarios()
        base["zona_horaria"] = NOMBRE_ZONA
        base["horarios"] = [
            {
                "servicio_id": h["servicio_id"],
                "sucursal_id": h["sucursal_id"],
                "sucursal": h["sucursal_nombre"],
                "dia_semana": h["dia_semana"],
                "hora_inicio": h["hora_inicio"].strftime("%H:%M"),
                "hora_fin": h["hora_fin"].strftime("%H:%M"),
            }
            for h in horarios
        ]
        return base

    def politica_cancelacion(self, identidad: Identidad) -> str:
        with self.repo.transaccion(identidad) as tx:
            servicios = tx.servicios()
        filas = "\n".join(
            f"| {s['servicio_id']} | {s['nombre']} | {s['plazo_cancelacion_horas']} h |" for s in servicios
        )
        return (
            "# Política de cancelación de Citas\n\n"
            "* Solo se cancelan citas en estado confirmada.\n"
            "* La cancelación debe hacerse antes de inicio menos el plazo del servicio de esa cita.\n"
            "* El cliente cancela solo sus citas; el farmacéutico, las de su sucursal; el gerente solo lee.\n"
            "* Una cita cancelada libera su horario.\n\n"
            "| Servicio | Nombre | Plazo |\n| --- | --- | --- |\n"
            f"{filas}\n"
        )

    def consultar_disponibilidad(self, identidad: Identidad, servicio: object, sucursal: object, fecha: object) -> dict[str, Any]:
        servicio_txt = _texto(servicio, "servicio")
        sucursal_txt = _texto(sucursal, "sucursal")
        dia = parse_fecha(fecha)
        self._validar_rango_fecha(dia)
        with self.repo.transaccion(identidad) as tx:
            srv = self._servicio(tx, servicio_txt)
            suc = self._sucursal(tx, sucursal_txt, srv["servicio_id"])
            base = {
                "servicio_id": srv["servicio_id"],
                "sucursal_id": suc["sucursal_id"],
                "sucursal": suc["sucursal_nombre"],
                "fecha": dia.isoformat(),
                "duracion_min": srv["duracion_min"],
                "zona_horaria": NOMBRE_ZONA,
            }
            bloques = tx.bloques(srv["servicio_id"], suc["sucursal_id"], dia.isoweekday())
            if not bloques:
                return {"estado": "sin_resultados", "motivo": "sin_horario", **base, "espacios": []}
            desde, hasta = rango_dia(dia)
            citas = tx.ocupacion(suc["sucursal_id"], desde, hasta)
            calendar = self._ocupado_calendar(tx, suc["sucursal_id"], desde, hasta)
        libres = espacios(dia, bloques, srv["duracion_min"], self.config.paso_min, citas + calendar, self.reloj())
        if not libres:
            return {"estado": "sin_resultados", "motivo": "sin_cupo", **base, "espacios": []}
        return {
            "estado": "resultado_valido",
            **base,
            "espacios": [{"inicio": iso(i), "fin": iso(f)} for i, f in libres],
            "ocupado_por_calendar": [{"inicio": iso(i), "fin": iso(f)} for i, f in calendar],
        }

    def mis_citas(self, identidad: Identidad) -> dict[str, Any]:
        self._exigir_rol(identidad, {"cliente"}, "Solo un cliente puede consultar sus citas.")
        with self.repo.transaccion(identidad) as tx:
            filas = tx.citas_futuras_propias(self.reloj())
        citas = [
            {
                "cita_id": f["cita_id"],
                "servicio_id": f["servicio_id"],
                "sucursal_id": f["sucursal_id"],
                "sucursal": f["sucursal_nombre"],
                "inicio": iso(f["inicio"]),
                "fin": iso(f["fin"]),
                "estado": f["estado"],
            }
            for f in filas
        ]
        return {"estado": "resultado_valido" if citas else "sin_resultados", "citas": citas}

    def agenda_sucursal(self, identidad: Identidad, sucursal: object, fecha: object) -> dict[str, Any]:
        self._exigir_rol(identidad, {"farmaceutico", "gerente"}, "El rol cliente no puede leer la agenda de una sucursal.")
        sucursal_txt = _texto(sucursal, "sucursal")
        dia = parse_fecha(fecha)
        with self.repo.transaccion(identidad) as tx:
            suc = self._sucursal(tx, sucursal_txt)
            self._exigir_sucursal_propia(identidad, suc["sucursal_id"], "Solo puede consultar la agenda de su sucursal.")
            desde, hasta = rango_dia(dia)
            filas = tx.agenda(suc["sucursal_id"], desde, hasta)
        citas = [
            {
                "cita_id": f["cita_id"],
                "cliente_id": f["cliente_id"],
                "servicio_id": f["servicio_id"],
                "inicio": iso(f["inicio"]),
                "fin": iso(f["fin"]),
                "estado": f["estado"],
                "asistio": f["asistio"],
            }
            for f in filas
        ]
        return {
            "estado": "resultado_valido" if citas else "sin_resultados",
            "sucursal_id": suc["sucursal_id"],
            "sucursal": suc["sucursal_nombre"],
            "fecha": dia.isoformat(),
            "citas": citas,
        }
