"""Reporte HTML y gráficas locales para la revisión de Fase 2."""

from __future__ import annotations

from datetime import timedelta
from html import escape
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from .config import ForecastConfig


def _table(frame: pd.DataFrame, limit: int | None = None) -> str:
    if frame.empty:
        return "<p>Sin filas para este bloque.</p>"
    view = frame.head(limit) if limit else frame
    return view.to_html(index=False, border=0, escape=True, classes="data")


def _plot_metrics(metrics: pd.DataFrame, path: Path) -> None:
    subset = metrics[(metrics["subconjunto"] == "interseccion_comun") & (metrics["horizonte"] == 0)].copy()
    fig, ax = plt.subplots(figsize=(8.6, 4.8))
    if subset.empty or subset["mae"].isna().all():
        ax.text(0.5, 0.5, "Sin subconjunto común medible", ha="center", va="center")
        ax.set_axis_off()
    else:
        subset = subset.dropna(subset=["mae"])
        bars = ax.bar(subset["modelo"], subset["mae"], color=["#476f95", "#429681", "#db9553"][:len(subset)])
        ax.set_ylabel("MAE · unidades por producto-sucursal-semana")
        ax.set_title("MAE global en la intersección de modelos")
        ax.grid(axis="y", alpha=0.25)
        for bar, value in zip(bars, subset["mae"]):
            ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height(), f"{value:.2f}", ha="center", va="bottom")
    fig.tight_layout()
    fig.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(fig)


def _plot_series(panel: pd.DataFrame, path: Path) -> None:
    totals = panel[panel["demand_eligible"].astype(bool)].groupby(["producto_id", "sucursal_id"])["units"].sum().sort_values(ascending=False)
    fig, ax = plt.subplots(figsize=(10, 5.2))
    if totals.empty:
        ax.text(0.5, 0.5, "Sin observaciones elegibles", ha="center", va="center")
        ax.set_axis_off()
    else:
        for product_id, branch_id in totals.head(5).index:
            rows = panel[(panel["producto_id"] == product_id) & (panel["sucursal_id"] == branch_id)].tail(26)
            values = rows["units"].where(rows["demand_eligible"].astype(bool))
            label = f"P{int(product_id)} · S{int(branch_id)}"
            ax.plot(pd.to_datetime(rows["week_start"]), values, marker="o", linewidth=1.5, markersize=3, label=label)
        ax.set_ylabel("Unidades observadas (semanas desconocidas en blanco)")
        ax.set_title("Series con mayor volumen · últimas 26 semanas del panel")
        ax.grid(alpha=0.25)
        ax.legend(fontsize=8, ncol=2)
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(fig)


def _monthly_break_ticks(week_starts: Any) -> tuple[list[float], list[str]]:
    dates = pd.DatetimeIndex(pd.to_datetime(week_starts))
    months = dates.to_period("M")
    positions: list[float] = []
    labels: list[str] = []
    for month in months.unique():
        indices = np.flatnonzero(months == month)
        positions.append(float((indices[0] + indices[-1]) / 2))
        labels.append(month.strftime("%Y-%m"))
    return positions, labels


def _plot_breaks(breaks: pd.DataFrame, path: Path) -> None:
    fig, ax = plt.subplots(figsize=(7.8, 4.2))
    if breaks.empty:
        ax.text(0.5, 0.5, "No se detectaron quiebres con la ventana y umbral configurados", ha="center", va="center", wrap=True)
        ax.set_axis_off()
    else:
        counts = breaks.groupby(["semana_inicio", "direccion"]).size().unstack(fill_value=0).sort_index()
        x = np.arange(len(counts))
        bottom = np.zeros(len(counts), dtype=float)
        colors = {"subida": "#429681", "caida": "#c66b62"}
        for direction in ("subida", "caida"):
            if direction not in counts:
                continue
            values = counts[direction].to_numpy(dtype=float)
            ax.bar(x, values, bottom=bottom, color=colors[direction], label=direction, width=0.85)
            bottom += values
        positions, labels = _monthly_break_ticks(counts.index)
        ax.set_xticks(positions)
        ax.set_xticklabels(labels, rotation=45, ha="right")
        ax.set_ylabel("Alertas")
        ax.set_title("Quiebres semanales · barras semanales con etiquetas mensuales")
        ax.grid(axis="y", alpha=0.2)
        ax.legend()
    fig.tight_layout()
    fig.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(fig)


def write_report(
    output_dir: Path,
    panel: pd.DataFrame,
    quality: dict[str, Any],
    join_audit: pd.DataFrame,
    breaks: pd.DataFrame,
    metrics: pd.DataFrame,
    backtest_predictions: pd.DataFrame,
    current_predictions: pd.DataFrame,
    purchase_audit: pd.DataFrame,
    decisions: pd.DataFrame,
    folds: list[Any],
    chosen_model: str,
    config: ForecastConfig,
) -> Path:
    metrics_plot = output_dir / "metricas.png"
    series_plot = output_dir / "series_y_quiebres.png"
    breaks_plot = output_dir / "quiebres.png"
    _plot_metrics(metrics, metrics_plot)
    _plot_series(panel, series_plot)
    _plot_breaks(breaks, breaks_plot)

    global_common = metrics[(metrics["subconjunto"] == "interseccion_comun") & (metrics["horizonte"] == 0)]
    selected_row = global_common[global_common["modelo"] == chosen_model]
    selected_mae = float(selected_row.iloc[0]["mae"]) if not selected_row.empty and pd.notna(selected_row.iloc[0]["mae"]) else None
    baseline = global_common[global_common["modelo"] == "ingenuo"]
    baseline_mae = float(baseline.iloc[0]["mae"]) if not baseline.empty and pd.notna(baseline.iloc[0]["mae"]) else None
    improvement = ((baseline_mae - selected_mae) / baseline_mae * 100) if baseline_mae is not None and selected_mae is not None and baseline_mae else None
    folds_text = ", ".join(value.isoformat() for value in folds) if folds else "sin cortes completos disponibles"
    future_rows = current_predictions[current_predictions["estado"] == "pronosticado"]
    purchase_complete = int((purchase_audit["estado"] == "calculada").sum()) if not purchase_audit.empty else 0
    quality_rows = "".join(
        f"<li><strong>{escape(str(key))}:</strong> {escape(str(value))}</li>"
        for key, value in quality.items() if key != "series_por_corte"
    )
    series_scope = pd.DataFrame(quality.get("series_por_corte", []))
    improvement_text = f"{improvement:.2f}%" if improvement is not None else "no calculable por falta de intersección común"
    if breaks.empty:
        break_interval = "sin alertas"
        post_cut_break_weeks = 0
    else:
        break_dates = pd.to_datetime(breaks["semana_inicio"]).dt.date
        break_interval = f"{min(break_dates).isoformat()} a {max(break_dates).isoformat()}"
        post_cut_break_weeks = len({value for value in break_dates if value > config.cutoff})
    data_caveats = (
        f"Esta corrida usa ventas_completas={str(config.sales_complete).lower()} e inventario_disponibilidad_verificada={str(config.inventory_available_asof_verified).lower()}. "
        "La configuración general conserva ambos controles en false; los true de la configuración DEMO son supuestos de la copia sintética, no evidencia de procedencia de otra base. "
        "Un no-match de ventas solo se vuelve cero cuando la cobertura está declarada completa, la disponibilidad temporal del inventario está verificada, hay foto positiva en esa semana y la sucursal no estuvo cerrada la semana completa. "
        "Promociones, eventos y epidemiología se reservan para evidencia retrospectiva porque el esquema no tiene fecha verificable de publicación. "
        "Las fotos sin disponibilidad verificable se excluyen de la inferencia de ceros, la censura, las variables y las compras; esas ausencias quedan desconocidas."
    )
    html = f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Robotín · Quiebres y pronóstico</title>
<style>
body{{font:15px/1.5 system-ui,Segoe UI,sans-serif;color:#202b36;max-width:1180px;margin:30px auto;padding:0 22px}}
h1,h2{{color:#214c68}} h2{{margin-top:2.1em;border-bottom:1px solid #d9e1e7;padding-bottom:.3em}}
.summary{{background:#eef5f8;border-left:4px solid #3c7896;padding:14px 18px;margin:18px 0}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px}}
.card{{border:1px solid #dae2e8;border-radius:8px;padding:12px}} .card strong{{display:block;font-size:1.08rem}}
.data{{border-collapse:collapse;width:100%;font-size:13px;margin:10px 0}} .data th,.data td{{border:1px solid #d9e1e7;padding:6px 8px;text-align:left;vertical-align:top}} .data th{{background:#eef3f6}}
img{{max-width:100%;height:auto;border:1px solid #e1e7eb}} .small{{color:#55636f;font-size:13px}}
</style></head><body>
<h1>Quiebres de ventas, pronóstico y compras sugeridas</h1>
<p>Fase 2 · #23 · corte {escape(config.cutoff.isoformat())} · zona interpretada {escape(config.timezone)}</p>
<div class="cards">
<div class="card">Modelo seleccionado<strong>{escape(chosen_model)}</strong></div>
<div class="card">Cortes externos<strong>{len(folds)}</strong></div>
<div class="card">Predicciones backtest<strong>{len(backtest_predictions)}</strong></div>
<div class="card">Filas de horizonte actual<strong>{len(current_predictions)} · válidas {len(future_rows)}</strong></div>
<div class="card">Combinaciones de compra completas<strong>{purchase_complete}</strong></div>
</div>
<div class="summary"><strong>Resultado medido de selección:</strong> baseline MAE {baseline_mae if baseline_mae is not None else 'n/d'}; modelo {escape(chosen_model)} MAE {selected_mae if selected_mae is not None else 'n/d'}; mejora relativa {improvement_text}. Meta de 15%: {('alcanzada' if improvement is not None and improvement >= 15 else 'no alcanzada' if improvement is not None else 'sin evidencia común suficiente')}.</div>
<p class="small">Cortes dominicales usados: {escape(folds_text)}. Las cuatro semanas de un corte se evalúan juntas, sin leer ventas observadas entre horizontes al generar predicciones.</p>

<h2>Calidad de datos y cobertura</h2><ul>{quality_rows}</ul>
<p>{escape(data_caveats)}</p>
<h2>Universo de series por corte</h2>
<p>El panel retrospectivo conserva todas las combinaciones para análisis; cada pronóstico y evaluación usa solo series con ventas o inventario temporalmente verificable al corte. Combinaciones que aparecen después y combinaciones sin evidencia verificable se cuentan por separado.</p>
{_table(series_scope)}
<h2>Granos y controles de joins</h2>
<p>La venta se agrega desde detalle a producto-sucursal-semana. Los joins dimensionales y de señales resumidas preservan filas, unidades e importe neto; la tabla siguiente expone los conteos y no-matches.</p>
{_table(join_audit)}
<h2>Quiebres y explicación retrospectiva</h2>
<p>Detector mediana móvil: W={config.break_window}, mínimo={config.break_min_history}, cambio relativo={config.break_relative:.2f}, magnitud mínima={config.break_min_units:g}. La coincidencia de fuentes es hipótesis, no causalidad.</p>
<p>El intervalo retrospectivo de alertas es {escape(break_interval)}; contiene {post_cut_break_weeks} semana(s) de alerta posterior(es) al corte {escape(config.cutoff.isoformat())}. Estas alertas y sus señales contextuales se presentan para análisis posterior y no se usaron como evidencia para las decisiones al corte.</p>
<img src="quiebres.png" alt="Alertas de quiebres por semana">
{_table(breaks.sort_values('semana_inicio') if not breaks.empty else breaks, 30)}
<h2>Series observadas</h2><img src="series_y_quiebres.png" alt="Series de mayor volumen con semanas desconocidas en blanco">
<h2>Comparación temporal</h2><img src="metricas.png" alt="MAE de la intersección común">
<p>La métrica propia usa todas las predicciones disponibles del modelo. La intersección común usa exactamente los mismos cortes, series y horizontes para los tres modelos; n y cobertura se publican junto con cada valor.</p>
{_table(metrics.round(4))}
<h2>Pronóstico y tabla de compras</h2>
<p>Compra sugerida = ceil(max(0, suma de los cuatro pronósticos + stock de seguridad − existencias al corte)). El mismo total se repite por semana. Nivel de servicio {config.service_level:.3f} y plazo {config.lead_time_weeks:g} semanas son supuestos de demostración, no política aprobada. Cuando falta predicción, foto, o sigma estimable, el total queda vacío y el motivo aparece en compras_estado.csv.</p>
{_table(purchase_audit, 100)}
<h2>Decisiones de precio y promoción para revisión</h2>
<p>Las decisiones usan únicamente semanas completas terminadas al corte {escape(config.cutoff.isoformat())}. Una comparación de campaña exige que la promoción haya terminado al corte; las semanas previas terminan antes del inicio y no se solapan con las semanas durante la campaña. Son hipótesis de prueba: no estiman elasticidad ni margen y no atribuyen causalidad.</p>
{_table(decisions)}
<h2>Limitaciones</h2>
<ul><li>Ausencia de una línea de venta sin foto semanal positiva o cobertura completa no se convierte en demanda cero.</li>
<li>Una foto de inventario puntual no demuestra existencias durante toda la semana; los ceros con foto sin stock se excluyen de evaluación de demanda.</li>
<li>Precio y costo de producto no tienen vigencia histórica; importe neto no es margen.</li>
<li>El modelo aleatorio es fijo por semilla; no se hizo partición aleatoria ni ajuste con los cortes de prueba.</li>
<li>La selección automática usa el MAE de esta misma intersección de cortes; confirme el modelo elegido en un periodo futuro antes de adoptar decisiones operativas.</li>
<li>SARIMA pertenece al issue #33.</li></ul>
<p class="small">Los artefactos de datos se guardaron en esta carpeta local de salida y no forman parte del repositorio.</p>
</body></html>"""
    destination = output_dir / "reporte-quiebres-pronostico.html"
    destination.write_text(html, encoding="utf-8", newline="\n")
    return destination
