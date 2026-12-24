"""Lecturas de Citas contra PostgreSQL con RLS y por HTTP con JWT (omitidas sin CITAS_TEST_ADMIN_URL)."""

from __future__ import annotations

import asyncio
import json
import unittest
from datetime import datetime

import httpx

from citas_db_support import CitasDatabase, requires_database
from citas_mcp_support import TEST_ORIGIN, ServidorCitas, crear_servicio, insertar_cita, token
from servers.citas.auth import Identidad
from servers.citas.errores import CitasError

CLIENTE_15 = Identidad("usuario-demo-15", "cliente", cliente_id=15)
CLIENTE_27 = Identidad("usuario-demo-27", "cliente", cliente_id=27)
FARMA_1 = Identidad("farma-demo-1", "farmaceutico", sucursal_id=1)
FARMA_2 = Identidad("farma-demo-2", "farmaceutico", sucursal_id=2)
GERENTE = Identidad("gerente-demo", "gerente")


def dt(texto: str) -> datetime:
    return datetime.fromisoformat(f"2026-12-22T{texto}:00-06:00")


@requires_database
class LecturasServicioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = CitasDatabase()

    @classmethod
    def tearDownClass(cls):
        cls.db.drop()

    def setUp(self):
        self.db.reset_citas()
        self.servicio, self.calendario, self.reloj = crear_servicio(self.db.app_url)
        insertar_cita(self.db, 70001, 15, 1, "toma_presion", "2026-12-22T09:00-06:00", "2026-12-22T09:15-06:00")

    def assertError(self, code, funcion, *args):
        with self.assertRaises(CitasError) as ctx:
            funcion(*args)
        self.assertEqual(ctx.exception.code, code)
        return ctx.exception

    def test_listar_servicios_con_sucursales_y_sin_calendarios(self):
        resultado = self.servicio.listar_servicios(CLIENTE_15)
        self.assertEqual(resultado["estado"], "resultado_valido")
        presion = next(s for s in resultado["servicios"] if s["servicio_id"] == "toma_presion")
        self.assertEqual((presion["duracion_min"], presion["plazo_cancelacion_horas"]), (15, 2))
        self.assertEqual([s["sucursal_id"] for s in presion["sucursales"]], [1, 2])
        self.assertNotIn("calendario", json.dumps(resultado))

    def test_disponibilidad_resta_citas_y_bloques_de_calendar(self):
        self.calendario.bloquear("calendario-simulado-sucursal-1", dt("09:45"), dt("10:00"))
        resultado = self.servicio.consultar_disponibilidad(CLIENTE_15, "toma_presion", "1", "2026-12-22")
        inicios = [e["inicio"][11:16] for e in resultado["espacios"]]
        self.assertEqual(resultado["estado"], "resultado_valido")
        self.assertEqual(inicios[:4], ["08:00", "08:15", "08:30", "08:45"])
        self.assertNotIn("09:00", inicios)
        self.assertNotIn("09:45", inicios)
        self.assertIn("09:15", inicios)
        self.assertEqual(resultado["ocupado_por_calendar"], [{"inicio": "2026-12-22T09:45:00-06:00", "fin": "2026-12-22T10:00:00-06:00"}])
        self.assertEqual(resultado["zona_horaria"], "America/Guatemala")

    def test_cita_de_otro_servicio_tambien_ocupa_la_sucursal(self):
        resultado = self.servicio.consultar_disponibilidad(CLIENTE_27, "Consulta de nutrición", "Sucursal Demo Centro", "2026-12-22")
        inicios = [e["inicio"][11:16] for e in resultado["espacios"]]
        self.assertNotIn("08:45", inicios)
        self.assertNotIn("09:00", inicios)
        self.assertIn("09:15", inicios)

    def test_disponibilidad_sin_horario_y_sin_cupo(self):
        domingo = self.servicio.consultar_disponibilidad(CLIENTE_15, "toma_presion", "2", "2026-12-27")
        self.assertEqual((domingo["estado"], domingo["motivo"]), ("sin_resultados", "sin_horario"))
        self.calendario.bloquear("calendario-simulado-sucursal-2", dt("09:00"), dt("13:00"))
        lleno = self.servicio.consultar_disponibilidad(CLIENTE_15, "toma_presion", "2", "2026-12-22")
        self.assertEqual((lleno["estado"], lleno["motivo"]), ("sin_resultados", "sin_cupo"))

    def test_calendar_caido_no_ofrece_espacios(self):
        self.calendario.fallas.add("freebusy")
        self.assertError("CALENDAR_UNAVAILABLE", self.servicio.consultar_disponibilidad, CLIENTE_15, "toma_presion", "1", "2026-12-22")

    def test_validaciones_en_orden_del_contrato(self):
        error = self.assertError("VALIDATION_ERROR", self.servicio.consultar_disponibilidad, CLIENTE_15, "toma_presion", "99", "22/12/2026")
        self.assertEqual(error.campo, "fecha")
        self.assertError("SERVICIO_NO_ENCONTRADO", self.servicio.consultar_disponibilidad, CLIENTE_15, "masaje", "1", "2026-12-22")
        self.assertError("SUCURSAL_NO_ENCONTRADA", self.servicio.consultar_disponibilidad, CLIENTE_15, "consulta_nutricion", "2", "2026-12-22")
        self.assertError("VALIDATION_ERROR", self.servicio.consultar_disponibilidad, CLIENTE_15, "toma_presion", "1", "2026-12-20")
        self.assertError("VALIDATION_ERROR", self.servicio.consultar_disponibilidad, CLIENTE_15, "toma_presion", "1", "2027-03-01")

    def test_mis_citas_solo_devuelve_las_propias(self):
        insertar_cita(self.db, 70002, 27, 1, "consulta_nutricion", "2026-12-22T09:15-06:00", "2026-12-22T09:45-06:00")
        propias = self.servicio.mis_citas(CLIENTE_15)
        self.assertEqual([c["cita_id"] for c in propias["citas"]], [70001])
        self.assertEqual(propias["citas"][0]["sucursal"], "Sucursal Demo Centro")
        self.assertEqual(self.servicio.mis_citas(Identidad("nuevo", "cliente", cliente_id=99))["estado"], "sin_resultados")
        self.assertError("FORBIDDEN_ROLE", self.servicio.mis_citas, FARMA_1)

    def test_agenda_por_rol(self):
        insertar_cita(self.db, 70002, 27, 1, "consulta_nutricion", "2026-12-22T09:15-06:00", "2026-12-22T09:45-06:00")
        gerente = self.servicio.agenda_sucursal(GERENTE, "1", "2026-12-22")
        self.assertEqual([c["cita_id"] for c in gerente["citas"]], [70001, 70002])
        self.assertEqual(set(gerente["citas"][0]), {"cita_id", "cliente_id", "servicio_id", "inicio", "fin", "estado", "asistio"})
        self.assertEqual(len(self.servicio.agenda_sucursal(FARMA_1, "1", "2026-12-22")["citas"]), 2)
        error = self.assertError("FORBIDDEN_SCOPE", self.servicio.agenda_sucursal, FARMA_2, "1", "2026-12-22")
        self.assertEqual(error.mensaje, "Solo puede consultar la agenda de su sucursal.")
        self.assertError("FORBIDDEN_ROLE", self.servicio.agenda_sucursal, CLIENTE_15, "1", "2026-12-22")

    def test_politica_y_catalogo(self):
        self.assertIn("| consulta_nutricion | Consulta de nutrición | 24 h |", self.servicio.politica_cancelacion(CLIENTE_15))
        catalogo = self.servicio.catalogo(CLIENTE_15)
        self.assertIn({"servicio_id": "toma_presion", "sucursal_id": 2, "sucursal": "Sucursal Demo Norte", "dia_semana": 2,
                       "hora_inicio": "09:00", "hora_fin": "13:00"}, catalogo["horarios"])
        self.assertNotIn("calendario", json.dumps(catalogo))


@requires_database
class LecturasHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = CitasDatabase()
        insertar_cita(cls.db, 70001, 15, 1, "toma_presion", "2026-12-22T09:00-06:00", "2026-12-22T09:15-06:00")
        servicio, _, _ = crear_servicio(cls.db.app_url)
        cls.servidor = ServidorCitas(servicio).start()

    @classmethod
    def tearDownClass(cls):
        cls.servidor.stop()
        cls.db.drop()

    def _llamar(self, jwt_token: str, accion):
        from fastmcp import Client
        from fastmcp.client.transports import StreamableHttpTransport

        async def run():
            transporte = StreamableHttpTransport(self.servidor.url, headers={"Authorization": f"Bearer {jwt_token}", "Origin": TEST_ORIGIN})
            async with Client(transporte) as client:
                return await accion(client)

        return asyncio.run(run())

    def test_sin_token_o_con_token_vencido_responde_401(self):
        respuesta = httpx.post(self.servidor.url, headers={"Origin": TEST_ORIGIN}, json={})
        self.assertEqual(respuesta.status_code, 401)
        vencido = token("cliente", vida_s=-10, cliente_id=15)
        respuesta = httpx.post(self.servidor.url, headers={"Origin": TEST_ORIGIN, "Authorization": f"Bearer {vencido}"}, json={})
        self.assertEqual(respuesta.status_code, 401)
        self.assertNotIn("Traceback", respuesta.text)

    def test_token_alterado_responde_401(self):
        alterado = token("cliente", cliente_id=15) + "x"
        respuesta = httpx.post(
            self.servidor.url,
            headers={"Origin": TEST_ORIGIN, "Authorization": f"Bearer {alterado}"},
            json={},
        )
        self.assertEqual(respuesta.status_code, 401)
        self.assertNotIn("Traceback", respuesta.text)

    def test_origin_no_permitido_responde_403(self):
        respuesta = httpx.post(self.servidor.url, headers={"Origin": "http://otro.test", "Authorization": f"Bearer {token('gerente')}"}, json={})
        self.assertEqual(respuesta.status_code, 403)

    def test_catalogo_mcp_completo(self):
        async def listar(client):
            return (await client.list_tools(), await client.list_resources(), await client.list_resource_templates(), await client.list_prompts())

        tools, recursos, plantillas, prompts = self._llamar(token("gerente"), listar)
        self.assertTrue({"listar_servicios", "consultar_disponibilidad", "mis_citas", "agenda_sucursal"} <= {t.name for t in tools})
        self.assertEqual({str(r.uri) for r in recursos}, {"citas://servicios", "citas://politica-cancelacion"})
        self.assertEqual([p.uri_template for p in plantillas], ["citas://agenda/{sucursal}/{fecha}"])
        self.assertEqual({p.name for p in prompts}, {"agendar_guiado", "resumen_agenda"})

    def test_mis_citas_usa_la_identidad_del_jwt(self):
        resultado = self._llamar(token("cliente", cliente_id=15), lambda c: c.call_tool("mis_citas", {}))
        self.assertFalse(resultado.is_error)
        self.assertEqual([c["cita_id"] for c in resultado.structured_content["citas"]], [70001])
        otro = self._llamar(token("cliente", cliente_id=27), lambda c: c.call_tool("mis_citas", {}))
        self.assertEqual(otro.structured_content["citas"], [])

    def test_error_de_alcance_vuelve_con_is_error(self):
        resultado = self._llamar(
            token("farmaceutico", sucursal_id=2),
            lambda c: c.call_tool("agenda_sucursal", {"sucursal": "1", "fecha": "2026-12-22"}, raise_on_error=False),
        )
        self.assertTrue(resultado.is_error)
        self.assertEqual(resultado.structured_content["error_code"], "FORBIDDEN_SCOPE")
        self.assertFalse(resultado.structured_content["data_returned"])

    def test_recurso_de_agenda_respeta_el_alcance(self):
        async def leer(client):
            return await client.read_resource("citas://agenda/1/2026-12-22")

        contenido = self._llamar(token("gerente"), leer)
        self.assertEqual(json.loads(contenido[0].text)["citas"][0]["cita_id"], 70001)
        with self.assertRaises(Exception) as ctx:
            self._llamar(token("cliente", cliente_id=15), leer)
        self.assertIn("FORBIDDEN_ROLE", str(ctx.exception))

    def test_prompt_por_rol(self):
        async def pedir(client):
            return await client.get_prompt("resumen_agenda", {"sucursal": "1", "fecha": "2026-12-22"})

        guia = self._llamar(token("gerente"), pedir)
        self.assertIn("citas://agenda/1/2026-12-22", guia.messages[0].content.text)
        with self.assertRaises(Exception):
            self._llamar(token("cliente", cliente_id=15), pedir)


class PromptsCitasTests(unittest.TestCase):
    """Los prompts se prueban por MCP sin conectar a PostgreSQL ni a Google."""

    _llamar = LecturasHttpTests._llamar

    @classmethod
    def setUpClass(cls):
        from servers.citas.calendario import CalendarioSimulado
        from servers.citas.config import Config
        from servers.citas.servicio import CitasService
        from citas_mcp_support import TEST_SECRET

        config = Config(database_url="", jwt_secret=TEST_SECRET, allowed_origins=(TEST_ORIGIN,))
        cls.servidor = ServidorCitas(CitasService(config, None, CalendarioSimulado())).start()

    @classmethod
    def tearDownClass(cls):
        cls.servidor.stop()

    def test_resumen_exige_verificar_disponibilidad(self):
        guia = self._llamar(token("gerente"), lambda c: c.get_prompt("resumen_agenda", {"sucursal": "2", "fecha": "2026-12-24"}))
        texto = guia.messages[0].content.text
        for referencia in ("agenda_sucursal", "citas://agenda/2/2026-12-24", "listar_servicios", "consultar_disponibilidad", "No deduzcas disponibilidad"):
            self.assertIn(referencia, texto)

    def test_reserva_indica_confirmacion_en_interfaz(self):
        guia = self._llamar(token("cliente", cliente_id=15), lambda c: c.get_prompt("agendar_guiado", {"servicio": "presion"}))
        texto = guia.messages[0].content.text
        for referencia in ("consultar_disponibilidad", "agendar_cita", "Confirmar acción", "resultado del servidor"):
            self.assertIn(referencia, texto)

    def test_prompts_respetan_rol(self):
        with self.assertRaises(Exception):
            self._llamar(token("cliente", cliente_id=15), lambda c: c.get_prompt("resumen_agenda", {"sucursal": "2", "fecha": "2026-12-24"}))
        with self.assertRaises(Exception):
            self._llamar(token("gerente"), lambda c: c.get_prompt("agendar_guiado", {"servicio": "presion"}))


if __name__ == "__main__":
    unittest.main()
