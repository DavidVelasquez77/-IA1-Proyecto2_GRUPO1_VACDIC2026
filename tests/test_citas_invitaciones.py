"""Invitaciones y recordatorios de Citas (#31) con el calendario simulado.

Usan PostgreSQL real con RLS; se omiten sin CITAS_TEST_ADMIN_URL.
"""

from __future__ import annotations

import dataclasses
import json
import unittest

from citas_db_support import CitasDatabase, requires_database
from citas_mcp_support import crear_servicio
from servers.citas.auth import Identidad
from servers.citas.correos import DirectorioFijo
from servers.citas.reconciliar import Reconciliador

CLIENTE_15 = Identidad("usuario-demo-15", "cliente", cliente_id=15)
CLIENTE_27 = Identidad("usuario-demo-27", "cliente", cliente_id=27)
FARMA_1 = Identidad("farma-demo-1", "farmaceutico", sucursal_id=1)
CAL_1 = "calendario-simulado-sucursal-1"
CORREO_15 = "cliente15@robotin.test"
INICIO = "2026-12-22T09:00:00-06:00"


@requires_database
class InvitacionesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = CitasDatabase()

    @classmethod
    def tearDownClass(cls):
        cls.db.drop()

    def setUp(self):
        self.db.reset_citas()
        self.servicio, self.calendario, _ = crear_servicio(self.db.app_url)
        self.servicio.config = dataclasses.replace(self.servicio.config, invitaciones=True, recordatorio_min=30)
        # Cliente 27 sin correo válido registrado.
        self.correos = DirectorioFijo({15: CORREO_15, 27: "sin-arroba"})
        self.servicio.correos = self.correos
        self.reconciliador = Reconciliador(self.db.reconciliador_url, self.calendario, self.correos, 30)

    def agendar(self, identidad=CLIENTE_15, cliente_id=None):
        return self.servicio.agendar_cita(identidad, "toma_presion", "1", INICIO, cliente_id)

    def evento(self, resultado):
        return self.calendario.eventos[(CAL_1, self._evento_id(resultado["cita_id"]))]

    @staticmethod
    def _evento_id(cita_id):
        from servers.citas.calendario import evento_id

        return evento_id(cita_id)

    def casos(self):
        with self.db.admin() as conn:
            return conn.execute(
                "SELECT operacion, detalle, resuelta_en IS NOT NULL FROM agenda.reconciliacion_calendar ORDER BY reconciliacion_id"
            ).fetchall()

    def estado_cita(self, cita_id):
        with self.db.admin() as conn:
            return conn.execute("SELECT estado FROM agenda.cita WHERE cita_id = %s", (cita_id,)).fetchone()[0]

    def test_reserva_confirmada_invita_con_recordatorio(self):
        resultado = self.agendar()
        self.assertEqual(resultado["estado"], "confirmada")
        self.assertEqual(resultado["invitacion"], {"estado": "enviada", "recordatorio_min": 30})
        self.assertNotIn("aviso", resultado)
        evento = self.evento(resultado)
        self.assertEqual(evento["invitados"], [CORREO_15])
        self.assertEqual(evento["recordatorio_min"], 30)
        self.assertEqual(self.calendario.correos_enviados, [("invitacion", self._evento_id(resultado["cita_id"]))])
        # El correo nunca aparece en la respuesta de la tool.
        self.assertNotIn(CORREO_15, json.dumps(resultado))

    def test_farmaceutico_invita_al_cliente_indicado(self):
        resultado = self.agendar(FARMA_1, 15)
        self.assertEqual(resultado["invitacion"]["estado"], "enviada")
        self.assertEqual(self.evento(resultado)["invitados"], [CORREO_15])

    def test_correo_ausente_reserva_sin_invitacion(self):
        resultado = self.agendar(CLIENTE_27)
        self.assertEqual(resultado["estado"], "confirmada")
        self.assertEqual(resultado["invitacion"]["estado"], "sin_correo")
        self.assertEqual(resultado["aviso"], "SIN_INVITACION")
        self.assertIn("quedó reservada", resultado["invitacion"]["mensaje"])
        self.assertEqual(self.estado_cita(resultado["cita_id"]), "confirmada")
        self.assertEqual(self.calendario.correos_enviados, [])
        self.assertNotIn("invitar", self.calendario.llamadas)

    def test_error_del_proveedor_no_deshace_la_cita(self):
        self.calendario.fallas.add("invitar")
        resultado = self.agendar()
        self.assertEqual(resultado["estado"], "confirmada")
        self.assertEqual(resultado["invitacion"]["estado"], "no_enviada")
        self.assertEqual(resultado["aviso"], "SIN_INVITACION")
        self.assertTrue(resultado["invitacion"]["reconciliacion_pendiente"])
        self.assertEqual(self.estado_cita(resultado["cita_id"]), "confirmada")
        [(operacion, detalle, resuelto)] = self.casos()
        self.assertEqual((operacion, resuelto), ("invitacion", False))
        self.assertNotIn(CORREO_15, detalle)

    def test_timeout_aplicado_no_reenvia_la_invitacion(self):
        self.calendario.timeouts.add("invitar")
        self.calendario.aplicar_antes_de_timeout = True
        resultado = self.agendar()
        self.assertEqual(resultado["invitacion"]["estado"], "enviada")
        self.assertEqual(len(self.calendario.correos_enviados), 1)
        self.assertEqual(self.calendario.llamadas.count("invitar"), 1)
        self.assertEqual(self.casos(), [])

    def test_timeout_sin_aplicar_queda_pendiente_y_se_reintenta_una_vez(self):
        self.calendario.timeouts.add("invitar")
        resultado = self.agendar()
        self.assertEqual(resultado["invitacion"]["estado"], "pendiente")
        self.assertEqual(self.calendario.correos_enviados, [])
        self.calendario.timeouts.clear()
        self.assertEqual(self.reconciliador.ejecutar().resueltos, 1)
        self.assertEqual(self.evento(resultado)["invitados"], [CORREO_15])
        # Una segunda pasada no encuentra casos ni reenvía.
        self.assertEqual(self.reconciliador.ejecutar().resueltos, 0)
        self.assertEqual(len(self.calendario.correos_enviados), 1)

    def test_reintentar_la_invitacion_no_duplica(self):
        resultado = self.agendar()
        evento = self._evento_id(resultado["cita_id"])
        repetida = self.servicio._invitar(CLIENTE_15, 15, CAL_1, evento, resultado["cita_id"])
        self.assertEqual(repetida["estado"], "enviada")
        self.assertEqual(len(self.calendario.correos_enviados), 1)

    def test_cancelacion_notifica_y_no_deja_invitacion_activa(self):
        resultado = self.agendar()
        evento = self._evento_id(resultado["cita_id"])
        cancelada = self.servicio.cancelar_cita(CLIENTE_15, resultado["cita_id"])
        self.assertEqual(cancelada["estado"], "cancelada")
        self.assertNotIn((CAL_1, evento), self.calendario.eventos)
        self.assertEqual(self.calendario.correos_enviados, [("invitacion", evento), ("cancelacion", evento)])

    def test_reconciliador_no_invita_una_cita_cancelada(self):
        self.calendario.fallas.add("invitar")
        resultado = self.agendar()
        self.calendario.fallas.clear()
        self.servicio.cancelar_cita(CLIENTE_15, resultado["cita_id"])
        self.assertEqual(self.reconciliador.ejecutar().resueltos, 1)
        self.assertEqual(self.calendario.correos_enviados, [])
        self.assertIn("no se invita", self.casos()[0][1])

    def test_reconciliador_recrea_el_evento_con_su_invitacion(self):
        resultado = self.agendar()
        evento = self._evento_id(resultado["cita_id"])
        del self.calendario.eventos[(CAL_1, evento)]
        with self.db.admin() as conn:
            conn.execute(
                "INSERT INTO agenda.reconciliacion_calendar (cita_id, google_event_id, operacion, detalle, calendario_google)"
                " VALUES (%s, %s, 'alta', 'prueba', %s)", (resultado["cita_id"], evento, CAL_1))
        self.assertEqual(self.reconciliador.ejecutar().resueltos, 1)
        self.assertEqual(self.calendario.eventos[(CAL_1, evento)]["invitados"], [CORREO_15])

    def test_sin_invitaciones_la_respuesta_no_cambia(self):
        self.servicio.config = dataclasses.replace(self.servicio.config, invitaciones=False)
        resultado = self.agendar()
        self.assertNotIn("invitacion", resultado)
        self.assertEqual(self.calendario.correos_enviados, [])


if __name__ == "__main__":
    unittest.main()
