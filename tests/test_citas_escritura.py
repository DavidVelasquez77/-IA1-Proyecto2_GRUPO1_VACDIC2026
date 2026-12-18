"""Escrituras de Citas: roles, traslapes, concurrencia y reversos por fallo de Calendar.

Usan PostgreSQL real con RLS; se omiten sin CITAS_TEST_ADMIN_URL.
"""

from __future__ import annotations

import json
import threading
import unittest
from datetime import datetime
from pathlib import Path

from citas_db_support import CitasDatabase, requires_database
from citas_mcp_support import crear_servicio, insertar_cita
from servers.citas.auth import Identidad
from servers.citas.calendario import evento_id
from servers.citas.errores import CitasError

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "citas"
CLIENTE_15 = Identidad("usuario-demo-15", "cliente", cliente_id=15)
CLIENTE_27 = Identidad("usuario-demo-27", "cliente", cliente_id=27)
FARMA_1 = Identidad("farma-demo-1", "farmaceutico", sucursal_id=1)
FARMA_2 = Identidad("farma-demo-2", "farmaceutico", sucursal_id=2)
GERENTE = Identidad("gerente-demo", "gerente")
CAL_1 = "calendario-simulado-sucursal-1"


def fixture(nombre: str) -> dict:
    return json.loads((FIXTURES / f"{nombre}.json").read_text(encoding="utf-8"))


def momento(texto: str) -> datetime:
    return datetime.fromisoformat(texto)


@requires_database
class EscriturasTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = CitasDatabase()

    @classmethod
    def tearDownClass(cls):
        cls.db.drop()

    def setUp(self):
        self.db.reset_citas()
        self.servicio, self.calendario, self.reloj = crear_servicio(self.db.app_url)

    def assertError(self, code, funcion, *args):
        with self.assertRaises(CitasError) as ctx:
            funcion(*args)
        self.assertEqual(ctx.exception.code, code, ctx.exception.respuesta())
        return ctx.exception

    def filas(self):
        with self.db.admin() as conn:
            return conn.execute("SELECT cita_id, cliente_id, estado, asistio, google_event_id FROM agenda.cita ORDER BY cita_id").fetchall()

    def casos(self):
        with self.db.admin() as conn:
            return conn.execute("SELECT cita_id, operacion FROM agenda.reconciliacion_calendar ORDER BY 1").fetchall()

    def agendar_base(self):
        return self.servicio.agendar_cita(CLIENTE_15, "toma_presion", "1", "2026-12-22T09:00:00-06:00")

    # Reserva
    def test_reserva_valida_crea_fila_y_evento_sin_datos_personales(self):
        resultado = self.agendar_base()
        esperado = fixture("agendar.valido")["sample"]["result"]
        for campo in ("estado", "cliente_id", "servicio_id", "sucursal_id", "inicio", "fin", "calendar_sincronizado"):
            self.assertEqual(resultado[campo], esperado[campo])
        cita_id = resultado["cita_id"]
        self.assertEqual(self.filas(), [(cita_id, 15, "confirmada", None, evento_id(cita_id))])
        evento = self.calendario.eventos[(CAL_1, evento_id(cita_id))]
        self.assertEqual(evento["privado"]["cita_id"], str(cita_id))
        self.assertNotIn("15", evento["titulo"])

    def test_cita_vecina_se_admite_y_traslape_se_rechaza(self):
        self.agendar_base()
        vecina = self.servicio.agendar_cita(CLIENTE_27, "consulta_nutricion", "1", "2026-12-22T09:15:00-06:00")
        self.assertEqual(vecina["estado"], "confirmada")
        error = self.assertError("HORARIO_NO_DISPONIBLE", self.servicio.agendar_cita, CLIENTE_27, "toma_presion", "1", "2026-12-22T09:10:00-06:00")
        self.assertEqual(error.respuesta()["mensaje"], fixture("agendar.traslape")["expected"]["mensaje"])
        otra = self.servicio.agendar_cita(CLIENTE_27, "toma_presion", "2", "2026-12-22T09:00:00-06:00")
        self.assertEqual(otra["sucursal_id"], 2)

    def test_bloque_de_calendar_impide_reservar(self):
        self.calendario.bloquear(CAL_1, momento("2026-12-22T09:45:00-06:00"), momento("2026-12-22T10:00:00-06:00"))
        self.assertError("HORARIO_NO_DISPONIBLE", self.servicio.agendar_cita, CLIENTE_15, "toma_presion", "1", "2026-12-22T09:50:00-06:00")
        self.assertEqual(self.filas(), [])

    def test_cliente_id_ajeno_se_ignora_con_aviso(self):
        resultado = self.servicio.agendar_cita(CLIENTE_15, "toma_presion", "2", "2026-12-22T11:00:00-06:00", 27)
        self.assertEqual((resultado["cliente_id"], resultado["aviso"]), (15, "CLIENTE_ID_IGNORADO"))
        self.assertEqual(self.filas()[0][1], 15)

    def test_permisos_por_rol(self):
        error = self.assertError("FORBIDDEN_ROLE", self.servicio.agendar_cita, GERENTE, "toma_presion", "1", "2026-12-22T10:00:00-06:00")
        self.assertEqual(error.mensaje, fixture("agendar.gerente-denegado")["expected"]["mensaje"])
        error = self.assertError("FORBIDDEN_SCOPE", self.servicio.agendar_cita, FARMA_2, "toma_presion", "1", "2026-12-22T10:00:00-06:00", 15)
        self.assertEqual(error.mensaje, fixture("agendar.farmaceutico-otra-sucursal")["expected"]["mensaje"])
        self.assertError("VALIDATION_ERROR", self.servicio.agendar_cita, FARMA_1, "toma_presion", "1", "2026-12-22T10:00:00-06:00")
        resultado = self.servicio.agendar_cita(FARMA_1, "toma_presion", "1", "2026-12-22T10:00:00-06:00", 27)
        self.assertEqual(resultado["cliente_id"], 27)
        self.assertEqual(self.filas()[0][1], 27)

    def test_validaciones_de_inicio(self):
        self.assertError("VALIDATION_ERROR", self.servicio.agendar_cita, CLIENTE_15, "toma_presion", "1", "mañana")
        self.assertError("VALIDATION_ERROR", self.servicio.agendar_cita, CLIENTE_15, "toma_presion", "1", "2026-12-20T09:00:00-06:00")
        self.assertError("VALIDATION_ERROR", self.servicio.agendar_cita, CLIENTE_15, "toma_presion", "1", "2027-06-01T09:00:00-06:00")
        error = self.assertError("FUERA_DE_HORARIO", self.servicio.agendar_cita, CLIENTE_15, "consulta_nutricion", "1", "2026-12-22T11:45:00-06:00")
        self.assertEqual(error.mensaje, fixture("agendar.fuera-de-horario")["expected"]["mensaje"])
        self.assertError("SUCURSAL_NO_ENCONTRADA", self.servicio.agendar_cita, CLIENTE_15, "consulta_nutricion", "2", "2026-12-22T10:00:00-06:00")
        self.assertEqual(self.filas(), [])

    def test_reservas_concurrentes_del_mismo_horario_dejan_una_sola_cita(self):
        resultados: list[object] = []

        def reservar(identidad):
            try:
                resultados.append(self.servicio.agendar_cita(identidad, "toma_presion", "1", "2026-12-22T10:00:00-06:00"))
            except CitasError as error:
                resultados.append(error.code)

        hilos = [threading.Thread(target=reservar, args=(i,)) for i in (CLIENTE_15, CLIENTE_27, CLIENTE_15, CLIENTE_27)]
        for hilo in hilos:
            hilo.start()
        for hilo in hilos:
            hilo.join()
        confirmadas = [r for r in resultados if isinstance(r, dict)]
        self.assertEqual(len(confirmadas), 1)
        self.assertEqual(sorted(r for r in resultados if isinstance(r, str)), ["HORARIO_NO_DISPONIBLE"] * 3)
        self.assertEqual(len([f for f in self.filas() if f[2] == "confirmada"]), 1)
        self.assertEqual(len(self.calendario.eventos), 1)

    # Reversos por Calendar
    def test_calendar_rechaza_el_alta_y_no_queda_cita(self):
        self.calendario.fallas.add("insertar")
        error = self.assertError("CALENDAR_UNAVAILABLE", self.agendar_base)
        self.assertEqual(error.mensaje, fixture("agendar.calendar-falla")["expected"]["mensaje"])
        self.assertEqual(self.filas(), [])
        self.assertEqual(self.calendario.eventos, {})

    def test_timeout_del_alta_con_evento_creado_confirma_tras_verificar(self):
        self.calendario.timeouts.add("insertar")
        self.calendario.aplicar_antes_de_timeout = True
        resultado = self.agendar_base()
        self.assertEqual(resultado["estado"], "confirmada")
        self.assertIn("obtener", self.calendario.llamadas)
        self.assertEqual(self.filas()[0][2], "confirmada")

    def test_timeout_del_alta_sin_evento_revierte(self):
        self.calendario.timeouts.add("insertar")
        self.assertError("CALENDAR_UNAVAILABLE", self.agendar_base)
        self.assertEqual(self.filas(), [])
        self.assertEqual(self.casos(), [])

    def test_timeout_del_alta_sin_poder_verificar_deja_caso(self):
        self.calendario.timeouts.add("insertar")
        self.calendario.fallas.add("obtener")
        error = self.assertError("CALENDAR_UNAVAILABLE", self.agendar_base)
        self.assertTrue(error.respuesta()["reconciliacion_pendiente"])
        self.assertEqual(self.filas(), [])
        self.assertEqual([c[1] for c in self.casos()], ["alta"])

    # Cancelación
    def test_cancelacion_dentro_del_plazo_libera_el_horario(self):
        cita = self.agendar_base()["cita_id"]
        resultado = self.servicio.cancelar_cita(CLIENTE_15, cita)
        self.assertEqual(resultado, {"estado": "cancelada", "cita_id": cita, "calendar_sincronizado": True})
        self.assertEqual(self.calendario.eventos, {})
        nueva = self.servicio.agendar_cita(CLIENTE_27, "toma_presion", "1", "2026-12-22T09:00:00-06:00")
        self.assertEqual(nueva["estado"], "confirmada")

    def test_cancelacion_fuera_de_plazo_y_estado_invalido(self):
        cita = self.agendar_base()["cita_id"]
        self.reloj.valor = momento(fixture("cancelar.fuera-de-plazo")["ahora"])
        error = self.assertError("PLAZO_CANCELACION_VENCIDO", self.servicio.cancelar_cita, CLIENTE_15, cita)
        self.assertEqual(error.mensaje, fixture("cancelar.fuera-de-plazo")["expected"]["mensaje"])
        self.reloj.valor = momento("2026-12-21T08:00:00-06:00")
        self.servicio.cancelar_cita(CLIENTE_15, cita)
        self.assertError("ESTADO_INVALIDO", self.servicio.cancelar_cita, CLIENTE_15, cita)

    def test_cita_ajena_no_se_revela_y_gerente_no_cancela(self):
        cita = self.agendar_base()["cita_id"]
        self.assertError("CITA_NO_ENCONTRADA", self.servicio.cancelar_cita, CLIENTE_27, cita)
        self.assertError("CITA_NO_ENCONTRADA", self.servicio.cancelar_cita, CLIENTE_27, 999999)
        self.assertError("CITA_NO_ENCONTRADA", self.servicio.cancelar_cita, FARMA_2, cita)
        self.assertError("FORBIDDEN_ROLE", self.servicio.cancelar_cita, GERENTE, cita)
        self.assertEqual(self.servicio.cancelar_cita(FARMA_1, cita)["estado"], "cancelada")

    def test_calendar_falla_al_cancelar_y_la_cita_sigue_confirmada(self):
        cita = self.agendar_base()["cita_id"]
        self.calendario.fallas.add("eliminar")
        error = self.assertError("CALENDAR_UNAVAILABLE", self.servicio.cancelar_cita, CLIENTE_15, cita)
        self.assertNotIn("reconciliacion_pendiente", error.respuesta())
        self.assertEqual(self.filas()[0][2], "confirmada")

    def test_timeout_al_cancelar_deja_caso_de_reconciliacion(self):
        cita = self.agendar_base()["cita_id"]
        self.calendario.timeouts.add("eliminar")
        error = self.assertError("CALENDAR_UNAVAILABLE", self.servicio.cancelar_cita, CLIENTE_15, cita)
        esperado = fixture("cancelar.calendar-falla")["expected"]
        self.assertEqual(error.mensaje, esperado["mensaje"])
        self.assertTrue(error.respuesta()["reconciliacion_pendiente"])
        self.assertEqual(self.filas()[0][2], esperado["estado_cita"])
        self.assertEqual(self.casos(), [(cita, "cancelacion")])

    # Asistencia
    def test_asistencia_solo_farmaceutico_de_la_sucursal_y_tras_el_inicio(self):
        cita = self.agendar_base()["cita_id"]
        self.assertError("ESTADO_INVALIDO", self.servicio.registrar_asistencia, FARMA_1, cita, True)
        self.reloj.valor = momento("2026-12-22T09:20:00-06:00")
        error = self.assertError("FORBIDDEN_ROLE", self.servicio.registrar_asistencia, GERENTE, cita, True)
        self.assertEqual(error.mensaje, fixture("registrar-asistencia.gerente-denegado")["expected"]["mensaje"])
        self.assertError("FORBIDDEN_ROLE", self.servicio.registrar_asistencia, CLIENTE_15, cita, True)
        self.assertError("CITA_NO_ENCONTRADA", self.servicio.registrar_asistencia, FARMA_2, cita, True)
        self.assertError("VALIDATION_ERROR", self.servicio.registrar_asistencia, FARMA_1, cita, "si")
        resultado = self.servicio.registrar_asistencia(FARMA_1, cita, True)
        self.assertEqual(resultado, {"estado": "atendida", "cita_id": cita, "asistio": True, "calendar_sincronizado": True})
        self.assertEqual(self.servicio.registrar_asistencia(FARMA_1, cita, True), resultado)
        self.assertEqual(self.servicio.registrar_asistencia(FARMA_1, cita, False)["estado"], "no_asistio")
        self.assertEqual(self.calendario.eventos[(CAL_1, evento_id(cita))]["privado"]["asistencia"], "no_asistio")

    def test_asistencia_se_guarda_aunque_calendar_falle(self):
        cita = self.agendar_base()["cita_id"]
        self.reloj.valor = momento("2026-12-22T09:20:00-06:00")
        self.calendario.fallas.add("actualizar")
        resultado = self.servicio.registrar_asistencia(FARMA_1, cita, True)
        self.assertFalse(resultado["calendar_sincronizado"])
        self.assertEqual(self.filas()[0][2:4], ("atendida", True))
        self.assertEqual(self.casos(), [(cita, "asistencia")])

    def test_asistencia_de_cita_cancelada_se_rechaza(self):
        insertar_cita(self.db, 70009, 15, 1, "toma_presion", "2026-12-21T07:00-06:00", "2026-12-21T07:15-06:00", "cancelada")
        self.assertError("ESTADO_INVALIDO", self.servicio.registrar_asistencia, FARMA_1, 70009, True)


if __name__ == "__main__":
    unittest.main()
