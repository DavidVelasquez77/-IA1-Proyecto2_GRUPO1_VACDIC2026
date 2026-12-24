"""Reglas de negocio de Citas. El servidor MCP solo traduce entre esta capa y el protocolo."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from .auth import Identidad
from .calendario import Calendario, CalendarioError, CalendarioTimeout, evento_id
from .config import Config
from .correos import DirectorioCorreos, correo_valido
from .errores import SOLO_LECTURA_GERENTE, CitasError
from .repositorio import Repositorio, Transaccion
from .tiempo import NOMBRE_ZONA, ZONA, cabe_en_bloques, espacios, iso, parse_fecha, parse_inicio, rango_dia, traslapa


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
        correos: DirectorioCorreos | None = None,
    ) -> None:
        self.config = config
        self.repo = repositorio
        self.calendario = calendario
        self.reloj = reloj
        self.correos = correos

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
        if not calendarios or any(not c or not c.strip() or c.strip().upper().startswith("REEMPLAZAR") for c in calendarios):
            raise CitasError("CALENDAR_UNAVAILABLE")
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

    # Escrituras (Robotín pide confirmación antes; aquí se vuelve a autorizar y validar todo)
    def _reconciliar(self, identidad: Identidad, cita_id: int | None, evento: str | None, operacion: str, detalle: str,
                     calendario: str | None) -> bool:
        """Registra un caso pendiente en una transacción aparte; si la base no responde, devuelve False."""
        try:
            with self.repo.transaccion(identidad) as tx:
                tx.registrar_reconciliacion(cita_id, evento, operacion, detalle, calendario)
            return True
        except CitasError:
            return False

    @staticmethod
    def _cita_id(valor: object) -> int:
        if not isinstance(valor, int) or isinstance(valor, bool) or valor <= 0:
            raise CitasError("VALIDATION_ERROR", "cita_id debe ser un entero positivo.", "cita_id")
        return valor

    def agendar_cita(self, identidad: Identidad, servicio: object, sucursal: object, inicio: object,
                     cliente_id: object = None) -> dict[str, Any]:
        self._exigir_rol(identidad, {"cliente", "farmaceutico"})
        servicio_txt = _texto(servicio, "servicio")
        sucursal_txt = _texto(sucursal, "sucursal")
        momento = parse_inicio(inicio)
        aviso = None
        if identidad.rol == "cliente":
            if cliente_id is not None and cliente_id != identidad.cliente_id:
                aviso = "CLIENTE_ID_IGNORADO"
            dueno = identidad.cliente_id
        else:
            if not isinstance(cliente_id, int) or isinstance(cliente_id, bool) or cliente_id <= 0:
                raise CitasError("VALIDATION_ERROR", "El farmacéutico debe indicar el cliente_id del cliente.", "cliente_id")
            dueno = cliente_id
        ahora = self.reloj()
        if momento <= ahora:
            raise CitasError("VALIDATION_ERROR", "El inicio ya pasó.", "inicio")
        self._validar_rango_fecha(momento.date(), "inicio")

        evento = None
        evento_creado = False
        calendario = None
        cita_id = None
        try:
            with self.repo.transaccion(identidad) as tx:
                srv = self._servicio(tx, servicio_txt)
                suc = self._sucursal(tx, sucursal_txt, srv["servicio_id"])
                self._exigir_sucursal_propia(identidad, suc["sucursal_id"])
                fin = momento + timedelta(minutes=srv["duracion_min"])
                intervalo = (momento, fin)
                dia = momento.date()
                tx.bloquear_dia(suc["sucursal_id"], dia)
                if not cabe_en_bloques(intervalo, dia, tx.bloques(srv["servicio_id"], suc["sucursal_id"], dia.isoweekday())):
                    raise CitasError("FUERA_DE_HORARIO", campo="inicio")
                if tx.ocupacion(suc["sucursal_id"], momento, fin):
                    raise CitasError("HORARIO_NO_DISPONIBLE", campo="inicio")
                if any(traslapa(intervalo, b) for b in self._ocupado_calendar(tx, suc["sucursal_id"], momento, fin)):
                    raise CitasError("HORARIO_NO_DISPONIBLE", campo="inicio")
                cita_id = tx.siguiente_cita_id()
                evento = evento_id(cita_id)
                calendario = tx.calendario_de(srv["servicio_id"], suc["sucursal_id"])
                tx.insertar_cita(
                    {
                        "cita_id": cita_id,
                        "cliente_id": dueno,
                        "sucursal_id": suc["sucursal_id"],
                        "servicio_id": srv["servicio_id"],
                        "inicio": momento,
                        "fin": fin,
                        "google_event_id": evento,
                        "creada_por": identidad.rol,  # el paquete solo admite cliente o farmaceutico
                    }
                )
                evento_creado = self._crear_evento(identidad, calendario, evento, cita_id, srv, suc, intervalo)
        except CitasError as error:
            if error.code == "DB_UNAVAILABLE" and evento_creado:
                # El COMMIT pudo aplicarse aunque la conexión fallara: se comprueba antes de borrar el evento.
                guardada = self._cita_guardada(identidad, cita_id)
                if guardada is None:
                    # Sin base no se puede decidir ni registrar: se conserva el evento (no se pierde una cita real).
                    raise CitasError("DB_UNAVAILABLE", reconciliacion_pendiente=False) from None
                if not guardada:
                    try:
                        self.calendario.eliminar(calendario, evento)
                        detalle = "commit fallido; evento eliminado"
                    except CalendarioError:
                        detalle = "commit fallido; eliminar evento pendiente"
                    pendiente = self._reconciliar(identidad, cita_id, evento, "alta", detalle, calendario)
                    raise CitasError("DB_UNAVAILABLE", reconciliacion_pendiente=pendiente) from None
            else:
                raise
        respuesta = {
            "estado": "confirmada",
            "cita_id": cita_id,
            "cliente_id": dueno,
            "servicio_id": srv["servicio_id"],
            "sucursal_id": suc["sucursal_id"],
            "sucursal": suc["sucursal_nombre"],
            "inicio": iso(momento),
            "fin": iso(fin),
            "calendar_sincronizado": True,
        }
        if aviso:
            respuesta["aviso"] = aviso
        if self.config.invitaciones:
            # Solo después del COMMIT: nunca se invita a una cita que no quedó guardada.
            respuesta["invitacion"] = self._invitar(identidad, dueno, calendario, evento, cita_id)
            if respuesta["invitacion"]["estado"] != "enviada" and "aviso" not in respuesta:
                respuesta["aviso"] = "SIN_INVITACION"  # contracts/citas.md §9
        return respuesta

    def _ya_invitado(self, calendario: str, evento: str, correo: str) -> bool:
        presentes = self.calendario.invitados(calendario, evento)
        return presentes is not None and correo.lower() in presentes

    def _invitar(self, identidad: Identidad, cliente_id: int, calendario: str, evento: str, cita_id: int) -> dict[str, Any]:
        """Invita al cliente y fija el recordatorio. Un fallo aquí no deshace la cita confirmada."""
        correo = self.correos.correo_de(cliente_id) if self.correos else None
        if not correo_valido(correo):
            return {"estado": "sin_correo", "mensaje": MENSAJE_SIN_CORREO}
        enviada = {"estado": "enviada", "recordatorio_min": self.config.recordatorio_min}
        try:
            if not self._ya_invitado(calendario, evento, correo):
                self.calendario.invitar(calendario, evento, correo, self.config.recordatorio_min)
            return enviada
        except CalendarioTimeout:
            # Antes de reintentar se comprueba si Google sí aplicó la invitación.
            try:
                if self._ya_invitado(calendario, evento, correo):
                    return enviada
            except CalendarioError:
                pass
            detalle, estado = "timeout al invitar; comprobar y reintentar", "pendiente"
        except CalendarioError:
            detalle, estado = "error del proveedor al invitar; reintentar", "no_enviada"
        # El detalle nunca incluye el correo.
        pendiente = self._reconciliar(identidad, cita_id, evento, "invitacion", detalle, calendario)
        return {"estado": estado, "mensaje": MENSAJE_INVITACION_PENDIENTE, "reconciliacion_pendiente": pendiente}

    def _cita_guardada(self, identidad: Identidad, cita_id: int) -> bool | None:
        try:
            with self.repo.transaccion(identidad) as tx:
                return tx.cita_visible(cita_id)
        except CitasError:
            return None

    def _crear_evento(self, identidad: Identidad, calendario: str, evento: str, cita_id: int,
                      srv: dict[str, Any], suc: dict[str, Any], intervalo) -> bool:
        """Crea el evento sin datos personales. Un timeout se verifica con obtener antes de decidir."""
        privado = {"cita_id": str(cita_id), "servicio_id": srv["servicio_id"], "sucursal_id": str(suc["sucursal_id"])}
        try:
            self.calendario.insertar(calendario, evento, intervalo[0], intervalo[1], f"Cita Robotín: {srv['nombre']}", privado)
            return True
        except CalendarioTimeout:
            try:
                if self.calendario.obtener(calendario, evento) is not None:
                    return True
            except CalendarioError:
                pass
            # La cita se revierte; si el evento aparece más tarde, la reconciliación lo elimina.
            pendiente = self._reconciliar(identidad, cita_id, evento, "alta", "timeout al crear; eliminar si aparece", calendario)
            raise CitasError("CALENDAR_UNAVAILABLE", MENSAJE_ALTA, reconciliacion_pendiente=pendiente) from None
        except CalendarioError:
            raise CitasError("CALENDAR_UNAVAILABLE", MENSAJE_ALTA) from None

    def cancelar_cita(self, identidad: Identidad, cita_id: object) -> dict[str, Any]:
        self._exigir_rol(identidad, {"cliente", "farmaceutico"})
        cita_id = self._cita_id(cita_id)
        eliminado = False
        evento = None
        calendario = None
        try:
            with self.repo.transaccion(identidad) as tx:
                cita = tx.cita_para_cambio(cita_id)
                if cita is None:
                    raise CitasError("CITA_NO_ENCONTRADA", campo="cita_id")
                if cita["estado"] != "confirmada":
                    raise CitasError("ESTADO_INVALIDO", "Solo se pueden cancelar citas confirmadas.", "cita_id")
                plazo = cita["plazo_cancelacion_horas"]
                if self.reloj() > cita["inicio"] - timedelta(hours=plazo):
                    raise CitasError(
                        "PLAZO_CANCELACION_VENCIDO", f"El servicio permite cancelar hasta {plazo} horas antes del inicio.", "cita_id"
                    )
                evento = cita["google_event_id"]
                if evento:
                    calendario = tx.calendario_de(cita["servicio_id"], cita["sucursal_id"])
                    try:
                        self.calendario.eliminar(calendario, evento)
                    except CalendarioTimeout:
                        # El evento pudo haberse eliminado: la cita sigue confirmada y queda el caso.
                        raise _Pendiente("timeout al eliminar; comprobar evento") from None
                    except CalendarioError:
                        raise CitasError("CALENDAR_UNAVAILABLE", MENSAJE_CAMBIO) from None
                    eliminado = True
                tx.actualizar_cita(cita_id, "cancelada", cita["asistio"])
        except _Pendiente as caso:
            pendiente = self._reconciliar(identidad, cita_id, evento, "cancelacion", str(caso), calendario)
            raise CitasError("CALENDAR_UNAVAILABLE", MENSAJE_CAMBIO, reconciliacion_pendiente=pendiente) from None
        except CitasError as error:
            if error.code == "DB_UNAVAILABLE" and eliminado:
                pendiente = self._reconciliar(identidad, cita_id, evento, "cancelacion", "evento eliminado; commit fallido", calendario)
                raise CitasError("DB_UNAVAILABLE", reconciliacion_pendiente=pendiente) from None
            raise
        return {"estado": "cancelada", "cita_id": cita_id, "calendar_sincronizado": True}

    def registrar_asistencia(self, identidad: Identidad, cita_id: object, asistio: object) -> dict[str, Any]:
        self._exigir_rol(identidad, {"farmaceutico"})
        cita_id = self._cita_id(cita_id)
        if not isinstance(asistio, bool):
            raise CitasError("VALIDATION_ERROR", "asistio debe ser true o false.", "asistio")
        estado = "atendida" if asistio else "no_asistio"
        with self.repo.transaccion(identidad) as tx:
            cita = tx.cita_para_cambio(cita_id)
            if cita is None:
                raise CitasError("CITA_NO_ENCONTRADA", campo="cita_id")
            if cita["estado"] == "cancelada":
                raise CitasError("ESTADO_INVALIDO", "No se registra asistencia de una cita cancelada.", "cita_id")
            if cita["inicio"] > self.reloj():
                raise CitasError("ESTADO_INVALIDO", "La cita aún no ha comenzado.", "cita_id")
            tx.actualizar_cita(cita_id, estado, asistio)
            calendario = tx.calendario_de(cita["servicio_id"], cita["sucursal_id"])
        sincronizado = True
        if cita["google_event_id"]:
            try:
                self.calendario.actualizar_privado(calendario, cita["google_event_id"], {"asistencia": estado})
            except CalendarioError:
                # PostgreSQL es la fuente de verdad: el dato queda guardado y se reintenta en la reconciliación.
                sincronizado = False
                self._reconciliar(identidad, cita_id, cita["google_event_id"], "asistencia", f"marcar {estado}", calendario)
        return {"estado": estado, "cita_id": cita_id, "asistio": asistio, "calendar_sincronizado": sincronizado}


class _Pendiente(Exception):
    """Respuesta incierta de Calendar que obliga a revertir y dejar un caso de reconciliación."""


MENSAJE_ALTA = "No se pudo crear el evento en el calendario. La cita no quedó reservada."
MENSAJE_SIN_CORREO = "La cita quedó reservada, pero el cliente no tiene un correo válido registrado; no se envió invitación."
MENSAJE_INVITACION_PENDIENTE = "La cita quedó reservada; la invitación por correo no se pudo confirmar y queda para reintento."
MENSAJE_CAMBIO = "No se pudo actualizar el calendario. La cita sigue confirmada; intente de nuevo."
