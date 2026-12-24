"""Una prueba por regla de fase2/docs/reglas-calidad.md (R01-R25).

Se ejecutan con pytest (`python -m pytest tests/test_limpieza.py`) y también con unittest.
Cada caso parte de la muestra limpia y modifica solo la fila o el campo de la regla.
"""

from __future__ import annotations

import copy
import csv
import unittest
from datetime import date
from pathlib import Path

import contextlib
import io
import json
import shutil
import tempfile

from fase2.limpieza.__main__ import main as limpieza_main
from fase2.limpieza.motor import Parametros, TablaRechazada, cargar_equivalencias, limpiar

ROOT = Path(__file__).resolve().parents[1]
MUESTRAS = ROOT / "fase2" / "docs" / "muestras"
FORMATOS = ["%Y-%m-%d", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M"]


def leer(ruta: Path) -> tuple[list[str], list[dict[str, str]]]:
    with ruta.open(newline="", encoding="utf-8") as archivo:
        lector = csv.DictReader(archivo)
        return list(lector.fieldnames or []), list(lector)


BASE = {ruta.stem: leer(ruta) for ruta in sorted((MUESTRAS / "limpia").glob("*.csv"))}
EQUIVALENCIAS = cargar_equivalencias(leer(MUESTRAS / "equivalencias.csv")[1])
CASOS = leer(MUESTRAS / "casos-limpieza.csv")[1]


def parametros(**cambios) -> Parametros:
    return Parametros(FORMATOS, date(2026, 11, 29), dict(EQUIVALENCIAS), **cambios)


class LimpiezaBase(unittest.TestCase):
    def setUp(self):
        self.datos = copy.deepcopy(BASE)

    def fila(self, tabla: str, indice: int = 0) -> dict[str, str]:
        return self.datos[tabla][1][indice]

    def agregar(self, tabla: str, **valores) -> dict[str, str]:
        nueva = dict(self.datos[tabla][1][0])
        nueva.update(valores)
        self.datos[tabla][1].append(nueva)
        return nueva

    def correr(self, **cambios):
        return limpiar(self.datos, parametros(**cambios))

    def eventos(self, resultado, regla: str):
        return [e for e in resultado.eventos() if e.regla_id == regla]

    def destino(self, resultado, tabla: str, llave: int) -> set[str]:
        pk = resultado.tablas[tabla].tabla.pk
        return {f.destino for f in resultado.tablas[tabla].filas if f.crudo[pk].strip() in (str(llave), f"{llave}.0")}

    def valor(self, resultado, tabla: str, llave: int, campo: str) -> str:
        pk = resultado.tablas[tabla].tabla.pk
        filas = [f for f in resultado.tablas[tabla].destino("conservada") if f.valores[pk] == str(llave)]
        self.assertEqual(len(filas), 1, f"{tabla} {llave} no quedó conservada")
        return filas[0].valores[campo]

    def assertSinDobleConteo(self, resultado):
        for nombre, tabla in resultado.tablas.items():
            c = tabla.conteos()
            self.assertEqual(c["filas_entrada"], c["conservadas"] + c["descartadas"] + c["cuarentena"], nombre)
            self.assertLessEqual(c["corregidas"], c["conservadas"], nombre)


class ReglasTests(LimpiezaBase):
    def test_casos_documentados_cubren_las_25_reglas(self):
        self.assertEqual({c["regla_id"] for c in CASOS}, {f"R{n:02d}" for n in range(1, 26)})

    def test_r01_encabezado_incompleto_rechaza_la_tabla(self):
        encabezado, filas = self.datos["venta"]
        self.datos["venta"] = ([c for c in encabezado if c != "total"], filas)
        with self.assertRaises(TablaRechazada) as ctx:
            self.correr()
        self.assertIn("ESQUEMA_INVALIDO", str(ctx.exception))
        self.assertIn("total", ctx.exception.esperadas)
        self.assertNotIn("total", ctx.exception.recibidas)

    def test_r01_columnas_en_otro_orden_tambien_se_rechazan(self):
        encabezado, filas = self.datos["sucursal"]
        self.datos["sucursal"] = (list(reversed(encabezado)), filas)
        with self.assertRaises(TablaRechazada):
            self.correr()

    def test_r02_llaves_se_convierten_solo_si_son_enteros_exactos(self):
        self.fila("venta", 0)["venta_id"] = " 700001 "
        self.fila("venta", 1)["venta_id"] = "700002.0"
        self.agregar("venta", venta_id="700009.5")
        self.agregar("venta", venta_id="abc")
        r = self.correr()
        self.assertEqual(self.valor(r, "venta", 700001, "venta_id"), "700001")
        self.assertEqual(self.valor(r, "venta", 700002, "venta_id"), "700002")
        descartes = [e for e in self.eventos(r, "R02") if e.accion == "descartar"]
        self.assertEqual(sorted(str(e.llave) for e in descartes), ["700009.5", "abc"])

    def test_r03_espacios_se_normalizan_sin_cambiar_significado(self):
        self.fila("sucursal")["nombre"] = "  Sucursal   Demo Centro "
        r = self.correr()
        self.assertEqual(self.valor(r, "sucursal", 9901, "nombre"), "Sucursal Demo Centro")
        self.assertEqual(r.tablas["sucursal"].conteos()["corregidas"], 1)

    def test_r04_formato_configurado_se_convierte_a_iso(self):
        self.fila("venta", 2)["fecha"] = "05/11/2026 10:15"
        self.fila("sucursal", 0)["fecha_apertura"] = "15/01/2020"
        r = self.correr()
        self.assertEqual(self.valor(r, "venta", 700003, "fecha"), "2026-11-05T10:15:00-06:00")
        self.assertEqual(self.valor(r, "sucursal", 9901, "fecha_apertura"), "2020-01-15")

    def test_r05_fecha_imposible_obligatoria_va_a_cuarentena_y_opcional_se_anula(self):
        self.fila("venta", 2)["fecha"] = "2026-02-30 10:00"
        self.fila("cliente", 0)["fecha_nacimiento"] = "2026-02-30"
        r = self.correr()
        self.assertEqual(self.destino(r, "venta", 700003), {"cuarentena"})
        self.assertEqual(self.valor(r, "cliente", 8001, "fecha_nacimiento"), "")
        self.assertEqual({e.accion for e in self.eventos(r, "R05")}, {"cuarentena", "anular_campo"})

    def test_r06_fecha_ambigua_no_se_adivina(self):
        self.fila("venta", 2)["fecha"] = "03-04-26"
        r = self.correr()
        self.assertEqual(self.destino(r, "venta", 700003), {"cuarentena"})
        evento = self.eventos(r, "R06")[0]
        self.assertIn("2026-04-03", evento.motivo)
        self.assertIn("2026-03-04", evento.motivo)

    def test_r06_dos_formatos_configurados_con_lecturas_distintas(self):
        self.fila("venta", 2)["fecha"] = "04/05/2026"
        r = limpiar(self.datos, Parametros(["%d/%m/%Y", "%m/%d/%Y"], date(2026, 11, 29), dict(EQUIVALENCIAS)))
        self.assertEqual(self.destino(r, "venta", 700003), {"cuarentena"})

    def test_r07_fechas_fuera_de_la_linea_de_tiempo(self):
        self.fila("cliente", 0)["fecha_nacimiento"] = "2099-01-01"
        self.fila("cliente", 1)["fecha_nacimiento"] = "1890-01-01"
        self.fila("venta", 0)["fecha"] = "2026-11-30T08:00:00-06:00"
        self.fila("venta", 2)["fecha"] = "2019-05-01T08:00:00-06:00"
        r = self.correr()
        self.assertEqual(self.valor(r, "cliente", 8001, "fecha_nacimiento"), "")
        self.assertEqual(self.valor(r, "cliente", 8002, "fecha_nacimiento"), "")
        self.assertEqual(self.destino(r, "venta", 700001), {"cuarentena"})
        self.assertEqual(self.destino(r, "venta", 700003), {"cuarentena"})
        self.assertTrue(any("apertura" in e.motivo for e in self.eventos(r, "R07")))

    def test_r08_booleanos_con_tabla_explicita(self):
        self.fila("cliente", 0)["afiliado_lealtad"] = "Sí"
        self.fila("cliente", 1)["afiliado_lealtad"] = "0"
        self.fila("producto", 0)["requiere_receta"] = "quizá"
        r = self.correr()
        self.assertEqual(self.valor(r, "cliente", 8001, "afiliado_lealtad"), "true")
        self.assertEqual(self.valor(r, "cliente", 8002, "afiliado_lealtad"), "false")
        self.assertEqual(self.destino(r, "producto", 900001), {"descartada"})

    def test_r09_variantes_de_dimension_y_valor_desconocido(self):
        self.fila("cliente", 0)["genero"] = "fem"
        self.fila("sucursal", 1)["estado"] = "temporal"
        r = self.correr()
        self.assertEqual(self.valor(r, "cliente", 8001, "genero"), "femenino")
        self.assertEqual(self.valor(r, "sucursal", 9902, "estado"), "temporal")
        self.assertTrue(any(e.accion == "reportar" and e.llave == [9902] for e in self.eventos(r, "R09")))

    def test_r10_nulo_en_campo_obligatorio_se_descarta(self):
        self.fila("detalle_venta", 0)["venta_id"] = ""
        r = self.correr()
        self.assertEqual(self.destino(r, "detalle_venta", 600001), {"descartada"})
        self.assertIn("venta_id", self.eventos(r, "R10")[0].motivo)

    def test_r11_venta_sin_cliente_se_conserva(self):
        r = self.correr()
        self.assertEqual(self.valor(r, "venta", 700002, "cliente_id"), "")
        self.assertEqual(self.eventos(r, "R11")[0].llave, [700002])

    def test_r12_duplicado_exacto_conserva_una_fila(self):
        self.datos["venta"][1].append(dict(self.fila("venta", 0)))
        r = self.correr()
        self.assertEqual(r.tablas["venta"].conteos()["descartadas"], 1)
        self.assertEqual(self.eventos(r, "R12")[0].llave, 700001)
        self.assertSinDobleConteo(r)

    def test_r13_duplicado_logico_tras_normalizar(self):
        copia = dict(self.fila("sucursal", 0))
        copia["region"] = "  central "
        self.datos["sucursal"][1].append(copia)
        r = self.correr()
        self.assertEqual(self.eventos(r, "R13")[0].llave, 9901)
        self.assertEqual(self.destino(r, "sucursal", 9901), {"conservada", "descartada"})

    def test_r13_venta_con_otro_id_se_reporta_sin_eliminar(self):
        copia = dict(self.fila("venta", 0))
        copia["venta_id"] = "799999"
        self.datos["venta"][1].append(copia)
        r = self.correr()
        candidatos = [e for e in self.eventos(r, "R13") if e.accion == "reportar"]
        self.assertTrue(any({700001, 799999} <= set(e.llave) for e in candidatos))
        self.assertEqual(self.destino(r, "venta", 799999), {"conservada"})

    def test_r14_misma_llave_con_datos_incompatibles_va_toda_a_cuarentena(self):
        self.agregar("producto", producto_id="900004", precio_venta="10.00")
        self.agregar("producto", producto_id="900004", precio_venta="12.00")
        r = self.correr()
        self.assertEqual(self.destino(r, "producto", 900004), {"cuarentena"})
        self.assertEqual(len(self.eventos(r, "R14")), 2)

    def test_r15_mismo_nombre_y_otra_presentacion_son_validos(self):
        r = self.correr()
        self.assertEqual(self.eventos(r, "R15")[0].llave, [900001, 900002])
        self.assertEqual(r.tablas["producto"].conteos()["conservadas"], 3)

    def test_r16_nombres_solo_se_unifican_con_equivalencia(self):
        self.agregar("producto", producto_id="900010", nombre="Analgesico Demo 500 mg", presentacion="gotas 30 ml")
        r = self.correr()
        self.assertEqual(self.valor(r, "producto", 900010, "nombre"), "Analgesico Demo 500 mg")
        self.assertTrue(any(e.accion == "reportar" and 900010 in e.llave for e in self.eventos(r, "R16")))
        equivalencias = dict(EQUIVALENCIAS)
        equivalencias[("producto", "nombre", "analgesico demo 500 mg")] = "Analgésico Demo 500 mg"
        r = limpiar(self.datos, Parametros(FORMATOS, date(2026, 11, 29), equivalencias))
        self.assertEqual(self.valor(r, "producto", 900010, "nombre"), "Analgésico Demo 500 mg")

    def test_r16_equivalencias_de_laboratorio_del_catalogo(self):
        from fase2.limpieza.__main__ import EQUIVALENCIAS as archivo_equivalencias

        equivalencias = cargar_equivalencias(leer(archivo_equivalencias)[1])
        self.fila("producto", 0)["laboratorio"] = "Genfar S.A."
        self.fila("producto", 1)["laboratorio"] = "GENFAR"
        r = limpiar(self.datos, Parametros(FORMATOS, date(2026, 11, 29), equivalencias))
        self.assertEqual(self.valor(r, "producto", 900001, "laboratorio"), "Genfar")
        self.assertEqual(self.valor(r, "producto", 900002, "laboratorio"), "Genfar")

    def test_r17_referencias_rotas_van_a_cuarentena_en_cascada(self):
        self.fila("detalle_venta", 0)["venta_id"] = "799999"
        self.fila("venta", 2)["sucursal_id"] = "9999"
        r = self.correr()
        self.assertEqual(self.destino(r, "detalle_venta", 600001), {"cuarentena"})
        self.assertEqual(self.destino(r, "venta", 700003), {"cuarentena"})
        self.assertEqual(self.destino(r, "detalle_venta", 600004), {"cuarentena"})

    def test_r17_sin_tabla_padre_queda_no_evaluada(self):
        del self.datos["producto"]
        r = self.correr()
        self.assertIn({"regla_id": "R17", "tabla": "detalle_venta", "motivo": "Falta producto para verificar producto_id."}, r.no_evaluadas)

    def test_r18_cantidad_no_positiva(self):
        self.fila("detalle_venta", 0)["cantidad"] = "0"
        self.fila("detalle_venta", 1)["cantidad"] = "-2"
        r = self.correr()
        self.assertEqual([e.llave for e in self.eventos(r, "R18")], [600001, 600002])

    def test_r19_descuento_fuera_de_rango(self):
        self.fila("detalle_venta", 0)["descuento"] = "120"
        self.fila("detalle_venta", 1)["descuento"] = "-5"
        r = self.correr()
        self.assertEqual([e.llave for e in self.eventos(r, "R19")], [600001, 600002])

    def test_r20_precios_imposibles(self):
        self.fila("producto", 0)["precio_venta"] = "0"
        self.fila("detalle_venta", 1)["precio_unitario"] = "-1"
        self.fila("venta", 0)["total"] = "no-numero"
        r = self.correr()
        self.assertEqual({(e.tabla, e.llave) for e in self.eventos(r, "R20")},
                         {("producto", 900001), ("detalle_venta", 600002), ("venta", 700001)})

    def test_r20_precio_unitario_cero_se_descarta(self):
        self.fila("detalle_venta", 0)["precio_unitario"] = "0"
        r = self.correr()
        self.assertEqual(self.destino(r, "detalle_venta", 600001), {"descartada"})
        self.assertTrue(any(e.llave == 600001 for e in self.eventos(r, "R20")))

    def test_r21_atipico_valido_se_reporta_y_se_conserva(self):
        for i in range(6):
            self.agregar("detalle_venta", detalle_id=str(600100 + i), venta_id="700003", producto_id="900003", cantidad="1")
        self.fila("detalle_venta", 3)["cantidad"] = "40"
        r = self.correr()
        evento = self.eventos(r, "R21")[0]
        self.assertEqual(evento.llave, [600004])
        self.assertIn("percentil", evento.motivo)
        self.assertEqual(self.valor(r, "detalle_venta", 600004, "cantidad"), "40")

    def test_r22_costo_mayor_que_precio_se_reporta(self):
        self.fila("producto", 0)["costo"] = "30.00"
        r = self.correr()
        self.assertEqual(self.eventos(r, "R22")[0].llave, [900001])
        self.assertEqual(self.valor(r, "producto", 900001, "costo"), "30.00")

    def test_r23_total_distinto_del_detalle_se_reporta_sin_corregir(self):
        self.fila("venta", 0)["total"] = "95.00"
        r = self.correr()
        self.assertEqual(self.eventos(r, "R23")[0].llave, [700001])
        self.assertEqual(self.valor(r, "venta", 700001, "total"), "95.00")

    def test_r24_correo_invalido_se_anula_sin_copiarlo(self):
        self.fila("cliente", 0)["correo"] = "correo-sin-arroba"
        self.fila("cliente", 1)["correo"] = "demo@ejemplo.test"
        r = self.correr()
        self.assertEqual(self.valor(r, "cliente", 8001, "correo"), "")
        self.assertEqual(self.valor(r, "cliente", 8002, "correo"), "demo@ejemplo.test")
        self.assertNotIn("correo-sin-arroba", repr(r.eventos()))

    def test_r25_entrada_ya_limpia_no_cambia(self):
        r = self.correr()
        for nombre, tabla in r.tablas.items():
            self.assertEqual(tabla.conteos()["corregidas"] + tabla.conteos()["descartadas"] + tabla.conteos()["cuarentena"], 0, nombre)
            for fila in tabla.filas:
                self.assertEqual(fila.valores, fila.crudo, nombre)

    def test_r25_segunda_pasada_sobre_la_salida_sucia_es_idempotente(self):
        self.fila("sucursal")["nombre"] = "  Sucursal   Demo Centro "
        self.fila("cliente", 0)["genero"] = "fem"
        self.fila("venta", 2)["fecha"] = "09/11/2026 09:05"
        self.fila("detalle_venta", 0)["cantidad"] = "0"
        primera = self.correr()
        salida = {n: (t.tabla.encabezado, [f.valores for f in t.destino("conservada")]) for n, t in primera.tablas.items()}
        segunda = limpiar(salida, parametros())
        for nombre, tabla in segunda.tablas.items():
            self.assertEqual([f.valores for f in tabla.filas], salida[nombre][1], nombre)
            self.assertEqual(tabla.conteos()["corregidas"], 0, nombre)


class PrivacidadYConteoTests(LimpiezaBase):
    def test_motivos_de_cliente_no_copian_valores_personales(self):
        self.fila("cliente", 0)["fecha_nacimiento"] = "03-04-90"
        self.fila("cliente", 1)["nombre"] = ""
        r = self.correr()
        texto = repr(r.eventos())
        self.assertNotIn("03-04-90", texto)
        self.assertNotIn("Cliente Demo", texto)

    def test_varias_reglas_en_una_fila_no_se_cuentan_dos_veces(self):
        fila = self.fila("detalle_venta", 0)
        fila["cantidad"] = "0"
        fila["descuento"] = "150"
        self.datos["detalle_venta"][1].append(dict(fila))
        r = self.correr()
        self.assertSinDobleConteo(r)
        self.assertEqual(r.tablas["detalle_venta"].conteos()["descartadas"], 2)
        decisiones = [e for e in r.eventos() if e.tabla == "detalle_venta" and e.accion == "descartar"]
        self.assertEqual(len(decisiones), 2)


class ComandoYReporteTests(unittest.TestCase):
    PRACTICA = ROOT / "tests" / "fixtures" / "limpieza" / "practica"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def correr(self, *argv: str) -> tuple[int, str]:
        salida, errores = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(salida), contextlib.redirect_stderr(errores):
            codigo = limpieza_main(list(argv))
        return codigo, salida.getvalue() + errores.getvalue()

    def test_practica_sucia_genera_datos_cuarentena_y_reporte(self):
        codigo, texto = self.correr("--entrada", str(self.PRACTICA), "--salida", str(self.tmp / "s"), "--fecha-corte", "2026-11-29")
        self.assertEqual(codigo, 0, texto)
        reporte = json.loads((self.tmp / "s" / "reporte_calidad.json").read_text(encoding="utf-8"))
        self.assertTrue(reporte["es_fixture"])
        self.assertTrue(reporte["idempotencia"]["verificada"])
        for nombre, c in reporte["tablas"].items():
            self.assertEqual(c["filas_entrada"], c["conservadas"] + c["descartadas"] + c["cuarentena"], nombre)
        reglas = {r["regla_id"] for r in reporte["reglas"]}
        self.assertTrue({"R02", "R03", "R04", "R05", "R06", "R07", "R08", "R09", "R10", "R12", "R13", "R14", "R17", "R18", "R19", "R20", "R24"} <= reglas)
        self.assertTrue((self.tmp / "s" / "cuarentena" / "venta.csv").is_file())
        self.assertIn("Antes y después por tabla", (self.tmp / "s" / "reporte_calidad.md").read_text(encoding="utf-8"))
        with (self.tmp / "s" / "datos" / "venta.csv").open(encoding="utf-8") as archivo:
            self.assertEqual(next(csv.reader(archivo)), ["venta_id", "fecha", "sucursal_id", "cliente_id", "total"])

    def test_reporte_no_copia_nombres_ni_correos(self):
        self.correr("--entrada", str(self.PRACTICA), "--salida", str(self.tmp / "s"), "--fecha-corte", "2026-11-29")
        texto = (self.tmp / "s" / "reporte_calidad.json").read_text(encoding="utf-8")
        texto += (self.tmp / "s" / "reporte_calidad.md").read_text(encoding="utf-8")
        for dato in ("Cliente Demo", "cliente demo", "correo-sin-arroba", "demo3@ejemplo.test", "2099-01-01"):
            self.assertNotIn(dato, texto)

    def test_salida_limpia_es_identica_a_la_entrada_limpia(self):
        codigo, _ = self.correr("--entrada", str(MUESTRAS / "limpia"), "--salida", str(self.tmp / "s"), "--fecha-corte", "2026-11-29")
        self.assertEqual(codigo, 0)
        for ruta in (MUESTRAS / "limpia").glob("*.csv"):
            # Git puede entregar CRLF en Windows. El contenido CSV debe coincidir.
            self.assertEqual(
                (self.tmp / "s" / "datos" / ruta.name).read_text(encoding="utf-8"),
                ruta.read_text(encoding="utf-8"), ruta.name,
            )

    def test_encabezado_invalido_termina_con_codigo_3(self):
        entrada = self.tmp / "entrada"
        shutil.copytree(MUESTRAS / "limpia", entrada)
        (entrada / "venta.csv").write_text("venta_id,fecha,sucursal_id,cliente_id\n700001,2026-11-02,9901,8001\n", encoding="utf-8")
        codigo, texto = self.correr("--entrada", str(entrada), "--salida", str(self.tmp / "s"), "--fecha-corte", "2026-11-29")
        self.assertEqual(codigo, 3)
        self.assertIn("ESQUEMA_INVALIDO en venta.csv", texto)
        self.assertIn("columnas esperadas", texto)

    def test_entrada_inexistente_y_sin_parametros(self):
        self.assertEqual(self.correr("--entrada", str(self.tmp / "no-existe"), "--salida", str(self.tmp / "s"))[0], 3)
        self.assertEqual(self.correr("--salida", str(self.tmp / "s"))[0], 2)


if __name__ == "__main__":
    unittest.main()
