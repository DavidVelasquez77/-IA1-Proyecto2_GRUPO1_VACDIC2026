"""Adaptador de Google Calendar con respuestas HTTP simuladas (sin red ni credenciales reales)."""

from __future__ import annotations

import json
import unittest
from datetime import datetime

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from servers.citas.calendario import CalendarioError, CalendarioTimeout, evento_id
from servers.citas.calendario_google import CalendarioGoogle

INICIO = datetime.fromisoformat("2026-12-22T09:00:00-06:00")
FIN = datetime.fromisoformat("2026-12-22T09:15:00-06:00")


def cuenta_ficticia() -> dict:
    clave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = clave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return {"client_email": "citas-demo@proyecto-demo.iam.gserviceaccount.com", "private_key": pem.decode()}


CUENTA = cuenta_ficticia()


class GoogleAdapterTests(unittest.TestCase):
    def crear(self, manejador):
        self.peticiones: list[httpx.Request] = []

        def transporte(request: httpx.Request) -> httpx.Response:
            self.peticiones.append(request)
            if request.url.host == "oauth2.googleapis.com":
                return httpx.Response(200, json={"access_token": "token-demo", "expires_in": 3600})
            return manejador(request)

        return CalendarioGoogle(CUENTA, 8, httpx.Client(transport=httpx.MockTransport(transporte)))

    def test_evento_id_usa_solo_caracteres_validos(self):
        for cita_id in (1, 31, 32, 70001, 10**12):
            ident = evento_id(cita_id)
            self.assertTrue(set(ident) <= set("0123456789abcdefghijklmnopqrstuv"), ident)
            self.assertGreaterEqual(len(ident), 5)
        self.assertNotEqual(evento_id(31), evento_id(32))

    def test_freebusy_devuelve_bloques_ocupados(self):
        cal = self.crear(lambda r: httpx.Response(200, json={"calendars": {"cal-demo": {"busy": [
            {"start": "2026-12-22T15:45:00Z", "end": "2026-12-22T16:00:00Z"}]}}}))
        bloques = cal.freebusy(["cal-demo"], INICIO, FIN)
        self.assertEqual(bloques[0][0].isoformat(), "2026-12-22T15:45:00+00:00")
        cuerpo = json.loads(self.peticiones[-1].content)
        self.assertEqual(cuerpo["items"], [{"id": "cal-demo"}])
        self.assertEqual(self.peticiones[-1].headers["Authorization"], "Bearer token-demo")

    def test_freebusy_con_errores_del_calendario_falla(self):
        cal = self.crear(lambda r: httpx.Response(200, json={"calendars": {"cal-demo": {"errors": [{"reason": "notFound"}]}}}))
        with self.assertRaises(CalendarioError):
            cal.freebusy(["cal-demo"], INICIO, FIN)

    def test_freebusy_sin_respuesta_para_un_calendario_falla(self):
        cal = self.crear(lambda r: httpx.Response(200, json={"calendars": {}}))
        with self.assertRaises(CalendarioError):
            cal.freebusy(["cal-demo"], INICIO, FIN)

    def test_insertar_envia_id_determinista_y_propiedades_privadas(self):
        cal = self.crear(lambda r: httpx.Response(200, json={"id": "x"}))
        cal.insertar("cal demo", evento_id(7), INICIO, FIN, "Cita Robotín: Toma", {"cita_id": "7"})
        peticion = self.peticiones[-1]
        self.assertIn("/calendars/cal%20demo/events", str(peticion.url))
        cuerpo = json.loads(peticion.content)
        self.assertEqual(cuerpo["id"], evento_id(7))
        self.assertEqual(cuerpo["extendedProperties"]["private"], {"cita_id": "7"})
        self.assertEqual(cuerpo["start"]["dateTime"], "2026-12-22T09:00:00-06:00")

    def test_insertar_duplicado_409_se_considera_creado(self):
        cal = self.crear(lambda r: httpx.Response(409, json={"error": {"message": "duplicate"}}))
        cal.insertar("cal-demo", evento_id(7), INICIO, FIN, "Cita", {})

    def test_eliminar_evento_inexistente_no_falla_y_obtener_devuelve_none(self):
        cal = self.crear(lambda r: httpx.Response(410 if r.method == "DELETE" else 404))
        cal.eliminar("cal-demo", evento_id(7))
        self.assertIsNone(cal.obtener("cal-demo", evento_id(7)))

    def test_evento_cancelado_cuenta_como_inexistente(self):
        cal = self.crear(lambda r: httpx.Response(200, json={"id": "x", "status": "cancelled"}))
        self.assertIsNone(cal.obtener("cal-demo", evento_id(7)))

    def test_errores_y_timeouts_no_exponen_detalles(self):
        def lento(request):
            raise httpx.ReadTimeout("lento", request=request)

        with self.assertRaises(CalendarioTimeout):
            self.crear(lento).eliminar("cal-demo", evento_id(7))
        with self.assertRaises(CalendarioTimeout):
            self.crear(lambda r: httpx.Response(503)).insertar("cal-demo", evento_id(7), INICIO, FIN, "Cita", {})
        with self.assertRaises(CalendarioError) as ctx:
            self.crear(lambda r: httpx.Response(403, json={"error": "cal-privado@group.calendar.google.com"})).actualizar_privado("cal-demo", "e", {})
        self.assertNotIn("cal-privado", str(ctx.exception))

    def test_token_se_reutiliza(self):
        cal = self.crear(lambda r: httpx.Response(204))
        cal.eliminar("cal-demo", "a")
        cal.eliminar("cal-demo", "b")
        self.assertEqual(sum(1 for p in self.peticiones if p.url.host == "oauth2.googleapis.com"), 1)


if __name__ == "__main__":
    unittest.main()
