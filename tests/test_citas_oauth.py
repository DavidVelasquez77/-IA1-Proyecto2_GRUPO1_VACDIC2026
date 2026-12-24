"""OAuth de Citas (#31): configuración, adaptador y autorización sin red ni secretos reales."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx

from servers.citas.calendario import CalendarioError, CalendarioSimulado, CalendarioTimeout
from servers.citas.calendario_oauth import ALCANCES, CalendarioGoogleOAuth
from servers.citas.config import ConfigError, load_config
from servers.citas.correos import DirectorioFijo, correo_valido
from servers.citas.oauth_autorizar import canjear_codigo, guardar_token, pkce, url_autorizacion

BASE_ENV = {"CITAS_DATABASE_URL": "postgresql://demo", "ROBOTIN_JWT_SECRET": "x" * 32, "ALLOWED_ORIGINS": "http://localhost:8501"}
CREDENCIALES = {"client_id": "cliente-demo", "client_secret": "secreto-demo", "refresh_token": "refresco-demo"}
CLIENTE = {"client_id": "cliente-demo", "client_secret": "secreto-demo"}
EJEMPLO = Path(__file__).resolve().parents[1] / "servers" / "citas" / "correos.example.json"


class ConfigOAuthTests(unittest.TestCase):
    def test_oauth_requiere_archivo_de_token(self):
        with self.assertRaises(ConfigError) as ctx:
            load_config({**BASE_ENV, "CITAS_CALENDAR_MODE": "oauth"})
        self.assertIn("CITAS_OAUTH_TOKEN_FILE", str(ctx.exception))

    def test_invitaciones_no_se_permiten_con_cuenta_de_servicio(self):
        env = {**BASE_ENV, "CITAS_CALENDAR_MODE": "google", "GOOGLE_APPLICATION_CREDENTIALS": "/x.json",
               "CITAS_INVITACIONES": "si", "CITAS_CORREOS_FILE": "/c.json"}
        with self.assertRaises(ConfigError):
            load_config(env)

    def test_invitaciones_requieren_archivo_de_correos(self):
        with self.assertRaises(ConfigError) as ctx:
            load_config({**BASE_ENV, "CITAS_INVITACIONES": "si"})
        self.assertIn("CITAS_CORREOS_FILE", str(ctx.exception))

    def test_recordatorio_fuera_de_rango_o_valor_invalido(self):
        for valor in ("40321", "-1", "una-hora"):
            with self.subTest(valor=valor), self.assertRaises(ConfigError):
                load_config({**BASE_ENV, "CITAS_RECORDATORIO_MIN": valor})
        with self.assertRaises(ConfigError):
            load_config({**BASE_ENV, "CITAS_INVITACIONES": "tal-vez"})

    def test_configuracion_oauth_completa(self):
        config = load_config({**BASE_ENV, "CITAS_CALENDAR_MODE": "oauth", "CITAS_OAUTH_TOKEN_FILE": "/t.json",
                              "CITAS_INVITACIONES": "si", "CITAS_CORREOS_FILE": "/c.json", "CITAS_RECORDATORIO_MIN": "1440"})
        self.assertEqual((config.calendar_mode, config.invitaciones, config.recordatorio_min), ("oauth", True, 1440))

    def test_por_defecto_sin_invitaciones(self):
        config = load_config(BASE_ENV)
        self.assertFalse(config.invitaciones)
        self.assertEqual(config.recordatorio_min, 60)


class AdaptadorOAuthTests(unittest.TestCase):
    def crear(self, manejador):
        self.peticiones: list[httpx.Request] = []

        def transporte(request: httpx.Request) -> httpx.Response:
            self.peticiones.append(request)
            if request.url.host == "oauth2.googleapis.com":
                return httpx.Response(200, json={"access_token": "acceso-demo", "expires_in": 3600})
            return manejador(request)

        return CalendarioGoogleOAuth(CREDENCIALES, 8, httpx.Client(transport=httpx.MockTransport(transporte)))

    def test_renueva_el_acceso_con_refresh_token(self):
        cal = self.crear(lambda r: httpx.Response(200, json={}))
        cal.invitar("cal-demo", "robotincita1", "cliente15@robotin.test", 30)
        token = parse_qs(self.peticiones[0].content.decode())
        self.assertEqual(token["grant_type"], ["refresh_token"])
        self.assertEqual(token["refresh_token"], ["refresco-demo"])
        self.assertEqual(self.peticiones[1].headers["Authorization"], "Bearer acceso-demo")

    def test_invitar_agrega_asistente_y_recordatorio_avisando_por_correo(self):
        cal = self.crear(lambda r: httpx.Response(200, json={}))
        cal.invitar("cal-demo", "robotincita1", "cliente15@robotin.test", 30)
        peticion = self.peticiones[-1]
        self.assertEqual(peticion.method, "PATCH")
        self.assertEqual(peticion.url.params["sendUpdates"], "all")
        cuerpo = json.loads(peticion.content)
        self.assertEqual(cuerpo["attendees"], [{"email": "cliente15@robotin.test"}])
        self.assertEqual(cuerpo["reminders"]["useDefault"], False)
        self.assertEqual({o["minutes"] for o in cuerpo["reminders"]["overrides"]}, {30})

    def test_eliminar_notifica_la_cancelacion(self):
        cal = self.crear(lambda r: httpx.Response(204))
        cal.eliminar("cal-demo", "robotincita1")
        self.assertEqual(self.peticiones[-1].method, "DELETE")
        self.assertEqual(self.peticiones[-1].url.params["sendUpdates"], "all")

    def test_invitados_lee_los_asistentes_del_evento(self):
        cal = self.crear(lambda r: httpx.Response(200, json={"status": "confirmed", "attendees": [{"email": "Cliente15@Robotin.test"}]}))
        self.assertEqual(cal.invitados("cal-demo", "robotincita1"), ["cliente15@robotin.test"])
        ausente = self.crear(lambda r: httpx.Response(404))
        self.assertIsNone(ausente.invitados("cal-demo", "robotincita1"))

    def test_errores_del_proveedor_sin_filtrar_datos(self):
        cal = self.crear(lambda r: httpx.Response(503))
        with self.assertRaises(CalendarioTimeout):
            cal.invitar("cal-demo", "robotincita1", "cliente15@robotin.test", 30)
        rechazo = self.crear(lambda r: httpx.Response(403, json={"error": "cal-demo cliente15@robotin.test"}))
        with self.assertRaises(CalendarioError) as ctx:
            rechazo.invitar("cal-demo", "robotincita1", "cliente15@robotin.test", 30)
        self.assertNotIn("robotin.test", str(ctx.exception))

    def test_respuesta_de_token_sin_acceso_es_error_del_proveedor(self):
        def transporte(request):
            return httpx.Response(200, json={"token_type": "Bearer"})

        cal = CalendarioGoogleOAuth(CREDENCIALES, 8, httpx.Client(transport=httpx.MockTransport(transporte)))
        with self.assertRaises(CalendarioError):
            cal.invitar("cal-demo", "robotincita1", "cliente15@robotin.test", 30)

    def test_credenciales_incompletas(self):
        with self.assertRaises(ValueError):
            CalendarioGoogleOAuth({"client_id": "x"}, 8)


class AutorizacionTests(unittest.TestCase):
    def test_url_pide_solo_los_alcances_minimos_con_pkce(self):
        verificador, reto = pkce()
        url = urlparse(url_autorizacion(CLIENTE, "http://127.0.0.1:5555/", "estado-demo", reto))
        datos = parse_qs(url.query)
        self.assertEqual(set(datos["scope"][0].split()), set(ALCANCES))
        self.assertEqual(datos["code_challenge_method"], ["S256"])
        self.assertEqual(datos["access_type"], ["offline"])
        self.assertNotIn(verificador, url.geturl())

    def canjear(self, respuesta: dict):
        peticiones = []

        def transporte(request):
            peticiones.append(request)
            return httpx.Response(200, json=respuesta)

        with httpx.Client(transport=httpx.MockTransport(transporte)) as http:
            token = canjear_codigo(http, CLIENTE, "codigo-demo", "http://127.0.0.1:5555/", "verificador-demo")
        return token, parse_qs(peticiones[0].content.decode())

    def test_canje_guarda_un_token_de_usuario_autorizado(self):
        token, enviado = self.canjear({"refresh_token": "refresco-demo", "scope": " ".join(ALCANCES)})
        self.assertEqual(token["type"], "authorized_user")
        self.assertEqual(token["refresh_token"], "refresco-demo")
        self.assertEqual(enviado["code_verifier"], ["verificador-demo"])

    def test_canje_sin_refresh_token_o_con_permisos_incompletos_falla(self):
        with self.assertRaises(RuntimeError):
            self.canjear({"access_token": "solo-acceso"})
        with self.assertRaises(RuntimeError):
            self.canjear({"refresh_token": "r", "scope": ALCANCES[0]})

    @unittest.skipUnless(os.name == "posix", "Los permisos 0600 requieren un sistema POSIX")
    def test_token_se_guarda_con_permisos_600(self):
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = os.path.join(carpeta, "token.json")
            guardar_token(ruta, {"refresh_token": "refresco-demo"})
            self.assertEqual(stat.S_IMODE(os.stat(ruta).st_mode), 0o600)


class CorreosYSimuladoTests(unittest.TestCase):
    def test_directorio_descarta_correos_invalidos(self):
        directorio = DirectorioFijo({1: "valido@robotin.test", 2: "sin-arroba", 3: ""})
        self.assertEqual(directorio.correo_de(1), "valido@robotin.test")
        self.assertIsNone(directorio.correo_de(2))
        self.assertIsNone(directorio.correo_de(3))
        self.assertIsNone(directorio.correo_de(99))
        self.assertFalse(correo_valido(None))

    def test_archivo_de_ejemplo_solo_tiene_dominios_ficticios(self):
        directorio = DirectorioFijo.desde_archivo(str(EJEMPLO))
        self.assertTrue(directorio.correo_de(15).endswith(".test"))

    def test_simulado_invitar_evento_inexistente_falla(self):
        with self.assertRaises(CalendarioError):
            CalendarioSimulado().invitar("cal", "evento", "a@robotin.test", 10)


if __name__ == "__main__":
    unittest.main()
