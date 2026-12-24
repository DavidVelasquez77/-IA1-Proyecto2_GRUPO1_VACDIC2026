from datetime import date, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pandas as pd

from fase2.limpieza.analitica import guardar_snapshot, leer_snapshot, limpiar_vistas
from fase2.pronostico.decisions import build_decisions
from fase2.pronostico.explicaciones import explicar_quiebres
from fase2.pronostico.modeling import feature_row, forecast_current
from fase2.pronostico.senales import SenalesDisponibles
from fase2.pronostico.escenario import inventario_simulado, tablas_demo
from fase2.pronostico.purchases import build_purchase_output
from tests.test_fase2_pronostico import config, small_tables, synthetic_panel


class ModuloDiezTests(unittest.TestCase):
    def test_inventario_simulado_solo_usa_semanas_previas(self):
        cfg = config(cutoff=date(2026, 11, 29), coverage_end=date(2026, 11, 29))
        tablas, inicio = tablas_demo(cfg.cutoff)
        cfg = __import__("dataclasses").replace(cfg, coverage_start=inicio)
        original = inventario_simulado(tablas, cfg)
        corte = inicio + timedelta(weeks=25)
        cambiadas = {k: v.copy() for k, v in tablas.items()}
        futuros = pd.to_datetime(cambiadas["ventas"]["fecha"]).dt.date >= corte
        ids = set(cambiadas["ventas"].loc[futuros, "venta_id"])
        cambiadas["detalle"].loc[cambiadas["detalle"].venta_id.isin(ids), "cantidad"] *= 100
        nuevo = inventario_simulado(cambiadas, cfg)
        pd.testing.assert_frame_equal(original[original.fecha <= corte].reset_index(drop=True),
                                      nuevo[nuevo.fecha <= corte].reset_index(drop=True))

    def test_sigma_agrupada_solo_en_escenario_explicito(self):
        cfg = config()
        forecast = pd.DataFrame([dict(producto_id=1, sucursal_id=3, horizonte=h,
            semana_inicio="2026-01-19", unidades_pronosticadas=10) for h in range(1, 5)])
        inventario = pd.DataFrame([dict(producto_id=1, sucursal_id=3, fecha=cfg.cutoff, existencias=8)])
        errores = pd.DataFrame([dict(modelo="ridge", horizonte=1, producto_id=1, sucursal_id=s,
                                    real=10 + e, pronosticado=10)
                                for s in (1, 2) for e in (1, 2, 3, 4)])
        _, real = build_purchase_output(pd.DataFrame(), inventario, forecast, errores, "ridge", cfg)
        _, demo = build_purchase_output(pd.DataFrame(), inventario, forecast, errores, "ridge", cfg, pooled_sigma=True)
        self.assertEqual(real.iloc[0].estado, "incompleta")
        self.assertEqual(demo.iloc[0].estado, "calculada")
        self.assertEqual(demo.iloc[0].fuente_sigma, "varianza_agrupada_producto")
        _, buffer = build_purchase_output(pd.DataFrame(), inventario, forecast, pd.DataFrame(), "ridge", cfg,
                                          pooled_sigma=True, buffer_demo_semanas=0.5)
        self.assertEqual(buffer.iloc[0].fuente_stock_seguridad, "buffer_hipotetico_demostracion")
        self.assertEqual(buffer.iloc[0].stock_seguridad_unidades, 5)

    def test_senales_solo_si_eran_conocidas_al_origen(self):
        tablas = small_tables()
        origen = date(2026, 1, 5)
        objetivo = origen + timedelta(weeks=1)
        tablas["promocion"] = pd.DataFrame([
            dict(promocion_id=1, producto_id=1, categoria=None, sucursal_id=1,
                 fecha_inicio=objetivo, fecha_fin=objetivo + timedelta(days=6), descuento_pct=20),
        ])
        tablas["epidemiologia"] = pd.DataFrame([
            dict(reporte_id=2, region="Región Demo", semana_inicio=origen, casos_ira=40),
        ])
        tablas["evento"] = pd.DataFrame([
            dict(evento_id=3, sucursal_id=1, tipo="cierre_temporal",
                 fecha_inicio=objetivo, fecha_fin=objetivo + timedelta(days=6)),
        ])
        with TemporaryDirectory() as folder:
            ruta = Path(folder) / "auditoria.csv"
            pd.DataFrame([
                dict(fuente="promocion", id=1, disponible_desde="2026-01-06"),
                dict(fuente="epidemiologia", id=2, disponible_desde="2026-01-14"),
                dict(fuente="evento", id=3, disponible_desde="2026-01-15"),
            ]).to_csv(ruta, index=False)
            senales = SenalesDisponibles(tablas, ruta)
            antes = senales.variables(1, 1, "Demo", "Región Demo", origen, objetivo)
            self.assertEqual(antes["descuento_promocion_objetivo_conocido"], 20)
            self.assertTrue(pd.isna(antes["casos_ira_ultimo_reporte_conocido"]))
            self.assertTrue(pd.isna(antes["cierre_objetivo_conocido"]))
            despues = senales.variables(1, 1, "Demo", "Región Demo", objetivo, objetivo)
            self.assertEqual(despues["casos_ira_ultimo_reporte_conocido"], 40)
            self.assertEqual(despues["cierre_objetivo_conocido"], 1)

    def test_limpieza_analitica_separa_invalidos_y_huerfanos_y_reabre_snapshot(self):
        tablas = small_tables()
        tablas["detalle"] = pd.concat([tablas["detalle"], pd.DataFrame([
            dict(detalle_id=3, venta_id=1, producto_id=1, cantidad=-2, precio_unitario=10, descuento=0),
            dict(detalle_id=4, venta_id=999, producto_id=1, cantidad=2, precio_unitario=10, descuento=0),
        ])], ignore_index=True)
        limpios, reporte = limpiar_vistas(tablas, config())
        self.assertEqual(set(limpios["detalle"]["detalle_id"]), {1, 2})
        self.assertEqual(reporte["tablas"]["detalle_venta"]["descartadas"], 1)
        self.assertEqual(reporte["tablas"]["detalle_venta"]["cuarentena"], 1)
        with TemporaryDirectory() as folder:
            guardar_snapshot(limpios, reporte, Path(folder))
            recuperados = leer_snapshot(folder)
            self.assertEqual(len(recuperados["detalle"]), 2)
            self.assertEqual(recuperados["ventas"]["fecha"].iloc[0].date(), date(2026, 1, 8))

    def test_hipotesis_exige_ambito_periodo_y_categoria(self):
        tablas = small_tables()
        panel = synthetic_panel(12)
        semana = panel.iloc[9]["week_start"]
        tablas["promocion"] = pd.DataFrame([
            dict(promocion_id=1, producto_id=1, categoria=None, sucursal_id=1,
                 fecha_inicio=semana, fecha_fin=semana + timedelta(days=6), descuento_pct=15),
            dict(promocion_id=2, producto_id=1, categoria=None, sucursal_id=2,
                 fecha_inicio=semana, fecha_fin=semana + timedelta(days=6), descuento_pct=20),
        ])
        alerts = pd.DataFrame([
            dict(producto_id=1, sucursal_id=1, semana_inicio=semana.isoformat(),
                 delta_unidades=5, delta_importe_neto=50),
            dict(producto_id=1, sucursal_id=1, semana_inicio=(semana + timedelta(weeks=2)).isoformat(),
                 delta_unidades=5, delta_importe_neto=50),
        ])
        result = explicar_quiebres(alerts, panel, tablas)
        self.assertEqual(result.iloc[0]["tipo_quiebre"], "promocion")
        self.assertEqual([x["id"] for x in json.loads(result.iloc[0]["evidencia_causal"])], [1])
        self.assertEqual(result.iloc[1]["tipo_quiebre"], "sin_causa_confirmada")

    def test_descuento_futuro_no_cambia_variables_y_ajuste_expone_importancia(self):
        panel = synthetic_panel(40)
        panel["descuento_pct_medio"] = 5.0
        origin = panel.iloc[30]["week_start"]
        cfg = config(coverage_start=panel.iloc[0]["week_start"], coverage_end=panel.iloc[-1]["week_end"],
                     cutoff=panel.iloc[35]["week_end"])
        before = feature_row(panel, panel, origin, origin + timedelta(weeks=1), 1, cfg)
        panel.loc[panel["week_start"] > origin, "descuento_pct_medio"] = 99
        after = feature_row(panel, panel, origin, origin + timedelta(weeks=1), 1, cfg)
        self.assertEqual(before, after)
        self.assertEqual(after["descuento_medio_4"], 5)
        importance = []
        forecast_current(panel, cfg, "ridge", importance)
        self.assertTrue(importance)
        self.assertEqual({r["horizonte"] for r in importance}, {1, 2, 3, 4})
        self.assertTrue(all(r["importancia_relativa"] >= 0 for r in importance))

    def test_decision_vincula_pronostico_solo_con_cobertura_completa(self):
        panel = synthetic_panel(40)
        panel["nombre"] = "Producto"
        panel["descuento_pct_medio"] = 0.0
        panel["precio_unitario_medio"] = 3.0
        cutoff = panel.iloc[-1]["week_end"]
        forecast = pd.DataFrame([dict(producto_id=1, sucursal_id=1, horizonte=h,
                                      unidades_pronosticadas=10.0) for h in range(1, 5)])
        promos = small_tables()["promocion"]
        result = build_decisions(panel, promos, cutoff, forecast, "ridge")
        self.assertEqual(result.iloc[0]["unidades_pronosticadas_horizonte"], 40)
        incomplete = build_decisions(panel, promos, cutoff, forecast.assign(unidades_pronosticadas=None), "ridge")
        self.assertTrue(pd.isna(incomplete.iloc[0]["unidades_pronosticadas_horizonte"]))
