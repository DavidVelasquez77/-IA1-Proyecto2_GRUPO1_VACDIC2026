"""Comprobación de calendarios sin acceso a Google ni a PostgreSQL."""

import json
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace

from servers.citas.calendario import CalendarioSimulado
from servers.citas.config import Config
from servers.citas.errores import CitasError
from servers.citas.servicio import CitasService
from servers.citas.verificar_calendarios import revisar


class GoogleFalso:
    def __init__(self, permiso="writer", errores=False):
        self.permiso = permiso
        self.errores = errores

    def _enviar(self, metodo, url, **kwargs):
        if metodo == "GET":
            return {"accessRole": self.permiso}
        identificador = kwargs["json"]["items"][0]["id"]
        return {"calendars": {identificador: {"errors": ["denegado"]} if self.errores else {"busy": []}}}


class CalendariosTests(unittest.TestCase):
    ahora = datetime(2026, 12, 23, tzinfo=timezone.utc)

    def test_dos_calendarios_con_permiso_sin_exponer_ids(self):
        resultado = revisar("oauth", [(1, "privado-a"), (2, "privado-b")], GoogleFalso(), self.ahora)
        self.assertTrue(resultado["ok"])
        self.assertEqual(resultado["calendarios_distintos_verificados"], 2)
        self.assertNotIn("privado", json.dumps(resultado))

    def test_no_cuenta_alias_duplicados_ni_plantillas(self):
        resultado = revisar("google", [(1, "igual"), (2, "igual"), (3, "REEMPLAZAR_calendario"), (4, "primary")], GoogleFalso(), self.ahora)
        self.assertFalse(resultado["ok"])
        self.assertEqual(resultado["calendarios_distintos_verificados"], 1)

    def test_requiere_modo_real_permiso_y_freebusy(self):
        filas = [(1, "a"), (2, "b")]
        for modo, google in (("simulado", GoogleFalso()), ("oauth", GoogleFalso("reader")), ("oauth", GoogleFalso(errores=True))):
            with self.subTest(modo=modo):
                self.assertFalse(revisar(modo, filas, google, self.ahora)["ok"])

    def test_sin_calendario_configurado_no_ofrece_horarios(self):
        servicio = CitasService(Config(database_url="", jwt_secret="", allowed_origins=()), None, CalendarioSimulado())
        for ids in ([], [""], [" REEMPLAZAR_calendario"]):
            with self.subTest(ids=ids), self.assertRaises(CitasError) as error:
                servicio._ocupado_calendar(SimpleNamespace(calendarios=lambda _: ids), 1, self.ahora, self.ahora)
            self.assertEqual(error.exception.code, "CALENDAR_UNAVAILABLE")


if __name__ == "__main__":
    unittest.main()
