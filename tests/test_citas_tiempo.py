"""Pruebas sin base de datos: fechas, espacios, configuración y claims de Citas."""

from __future__ import annotations

import unittest
from datetime import date, datetime, time

import jwt

from servers.citas.auth import identidad_desde_claims
from servers.citas.config import ConfigError, load_config
from servers.citas.errores import CitasError
from servers.citas.tiempo import cabe_en_bloques, espacios, iso, parse_fecha, parse_inicio, traslapa

DIA = date(2026, 12, 22)


def dt(texto: str) -> datetime:
    return datetime.fromisoformat(f"2026-12-22T{texto}:00-06:00")


class FechasTests(unittest.TestCase):
    def test_fecha_con_formato_invalido_es_validation_error(self):
        with self.assertRaises(CitasError) as ctx:
            parse_fecha("22/12/2026")
        self.assertEqual(ctx.exception.code, "VALIDATION_ERROR")
        self.assertEqual(ctx.exception.campo, "fecha")
        self.assertEqual(ctx.exception.mensaje, "La fecha debe tener el formato YYYY-MM-DD.")

    def test_fecha_inexistente_se_rechaza(self):
        with self.assertRaises(CitasError):
            parse_fecha("2026-02-30")

    def test_inicio_sin_desfase_se_interpreta_en_guatemala(self):
        self.assertEqual(iso(parse_inicio("2026-12-22T09:00:00")), "2026-12-22T09:00:00-06:00")

    def test_inicio_en_utc_se_devuelve_con_desfase_local(self):
        self.assertEqual(iso(parse_inicio("2026-12-22T15:00:00+00:00")), "2026-12-22T09:00:00-06:00")

    def test_dia_iso_del_ejemplo_es_martes(self):
        self.assertEqual(DIA.isoweekday(), 2)


class EspaciosTests(unittest.TestCase):
    def test_intervalos_consecutivos_no_se_traslapan(self):
        self.assertFalse(traslapa((dt("09:00"), dt("09:15")), (dt("09:15"), dt("09:45"))))
        self.assertTrue(traslapa((dt("09:00"), dt("09:15")), (dt("09:10"), dt("09:25"))))

    def test_espacio_debe_caber_completo_en_el_bloque(self):
        libres = espacios(DIA, [(time(8), time(9))], 30, 15, [])
        self.assertEqual([iso(i)[11:16] for i, _ in libres], ["08:00", "08:15", "08:30"])

    def test_resta_ocupados_y_respeta_desde(self):
        libres = espacios(DIA, [(time(9), time(10))], 15, 15, [(dt("09:00"), dt("09:15"))], desde=dt("09:15"))
        self.assertEqual([iso(i)[11:16] for i, _ in libres], ["09:30", "09:45"])

    def test_cabe_en_bloques(self):
        bloques = [(time(8), time(12)), (time(14), time(17))]
        self.assertTrue(cabe_en_bloques((dt("11:30"), dt("12:00")), DIA, bloques))
        self.assertFalse(cabe_en_bloques((dt("11:45"), dt("12:15")), DIA, bloques))


class ConfigTests(unittest.TestCase):
    BASE = {"CITAS_DATABASE_URL": "postgresql://ejemplo", "ROBOTIN_JWT_SECRET": "x" * 32, "ALLOWED_ORIGINS": "http://a.test/"}

    def test_valores_por_defecto_del_contrato(self):
        config = load_config(self.BASE)
        self.assertEqual((config.port, config.paso_min, config.dias_maximos, config.calendar_timeout_s), (8005, 15, 60, 8.0))
        self.assertEqual(config.allowed_origins, ("http://a.test",))
        self.assertEqual(config.calendar_mode, "simulado")

    def test_error_nombra_variables_sin_mostrar_valores(self):
        with self.assertRaises(ConfigError) as ctx:
            load_config({"ROBOTIN_JWT_SECRET": "secreto-que-no-debe-salir"})
        self.assertIn("CITAS_DATABASE_URL", str(ctx.exception))
        self.assertNotIn("secreto-que-no-debe-salir", str(ctx.exception))

    def test_modo_google_exige_credenciales(self):
        with self.assertRaises(ConfigError):
            load_config({**self.BASE, "CITAS_CALENDAR_MODE": "google"})


class ClaimsTests(unittest.TestCase):
    def test_cliente_exige_cliente_id_entero(self):
        with self.assertRaises(jwt.InvalidTokenError):
            identidad_desde_claims({"sub": "u", "rol": "cliente", "cliente_id": "15"})

    def test_farmaceutico_exige_sucursal(self):
        with self.assertRaises(jwt.InvalidTokenError):
            identidad_desde_claims({"sub": "u", "rol": "farmaceutico"})

    def test_rol_desconocido_se_rechaza(self):
        with self.assertRaises(jwt.InvalidTokenError):
            identidad_desde_claims({"sub": "u", "rol": "admin"})

    def test_gerente_no_conserva_claims_ajenos(self):
        identidad = identidad_desde_claims({"sub": "g", "rol": "gerente", "cliente_id": 15, "sucursal_id": 1})
        self.assertIsNone(identidad.cliente_id)
        self.assertIsNone(identidad.sucursal_id)


if __name__ == "__main__":
    unittest.main()
