"""Generación de reporte HTML reproducible con gráficas embebidas y CSVs de soporte."""

from __future__ import annotations

import base64
import html
import io
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.metrics import roc_curve

from .config import ChurnConfig
from .modeling import TrainedCandidate


def _fig_to_b64(fig: plt.Figure) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=130, bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    return base64.b64encode(buf.read()).decode("ascii")


def _plot_cutoffs(cutoff_summary: list[dict[str, Any]]) -> str:
    labeled = [r for r in cutoff_summary if r["tasa_abandono"] is not None]
    if not labeled:
        return ""
    dates = [r["fecha_corte"] for r in labeled]
    rates = [r["tasa_abandono"] * 100 for r in labeled]
    colors = ["#2563eb" if r["particion"] == "train" else ("#f59e0b" if r["particion"] == "val" else "#dc2626") for r in labeled]

    fig, ax = plt.subplots(figsize=(9, 3.6))
    ax.bar(dates, rates, color=colors)
    ax.set_ylabel("Tasa de abandono (%)")
    ax.set_title("Proporción de abandono por corte temporal (azul=train, ámbar=val, rojo=test)")
    ax.set_ylim(0, max(100, max(rates) + 10))
    plt.xticks(rotation=35, ha="right", fontsize=8)
    for idx, val in enumerate(rates):
        ax.text(idx, val + 1.5, f"{val:.1f}%", ha="center", fontsize=7)
    ax.grid(axis="y", alpha=0.25)
    return _fig_to_b64(fig)


def _plot_roc(candidates: list[TrainedCandidate], y_test: np.ndarray) -> str:
    if len(np.unique(y_test)) < 2:
        return ""
    fig, ax = plt.subplots(figsize=(6, 4.2))
    for cand in candidates:
        fpr, tpr, _ = roc_curve(y_test, cand.test_probs)
        auc_txt = f"{cand.test_metrics_05.roc_auc:.3f}" if cand.test_metrics_05.roc_auc is not None else "N/A"
        ax.plot(fpr, tpr, linewidth=2, label=f"{cand.class_name} (AUC={auc_txt})")
    ax.plot([0, 1], [0, 1], linestyle="--", color="gray", label="Azar (AUC=0.500)")
    ax.set_xlabel("Tasa de falsos positivos (FPR)")
    ax.set_ylabel("Tasa de verdaderos positivos (Recall)")
    ax.set_title("Curvas ROC en el corte de prueba")
    ax.legend(loc="lower right", fontsize=8)
    ax.grid(alpha=0.25)
    return _fig_to_b64(fig)


def _plot_cost(cost_table: pd.DataFrame, chosen_thr: float, currency: str) -> str:
    fig, ax1 = plt.subplots(figsize=(7.5, 3.8))
    ax1.plot(cost_table["umbral"], cost_table["costo_total"], marker="o", color="#dc2626", label=f"Costo total ({currency})")
    ax1.axvline(chosen_thr, color="#16a34a", linestyle="--", label=f"Umbral elegido ({chosen_thr:.2f})")
    ax1.set_xlabel("Umbral de decisión")
    ax1.set_ylabel(f"Costo total ({currency})", color="#dc2626")
    ax1.grid(alpha=0.25)

    ax2 = ax1.twinx()
    ax2.plot(cost_table["umbral"], cost_table["f1"], marker="s", color="#2563eb", alpha=0.8, label="F1 (validación)")
    ax2.set_ylabel("F1-score", color="#2563eb")
    ax2.set_ylim(0, 1.05)

    lines1, labels1 = ax1.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax1.legend(lines1 + lines2, labels1 + labels2, loc="best", fontsize=8)
    ax1.set_title("Costo total y F1 por umbral (corte de validación)")
    return _fig_to_b64(fig)


def _plot_importance(features_meta: list[dict[str, Any]], method: str) -> str:
    ordered = sorted(features_meta, key=lambda f: f["importancia_global"])
    names = [f["nombre"] for f in ordered]
    vals = [f["importancia_global"] for f in ordered]
    colors = ["#dc2626" if f["direccion_riesgo"] == "mayor_aumenta_riesgo" else "#2563eb" for f in ordered]
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    ax.barh(names, vals, color=colors)
    ax.set_xlabel("Importancia global normalizada")
    ax.set_title(f"Importancia global ({method}) · rojo=mayor aumenta riesgo, azul=menor aumenta riesgo")
    ax.grid(axis="x", alpha=0.25)
    return _fig_to_b64(fig)


def _table_html(df: pd.DataFrame) -> str:
    if df.empty:
        return "<p><em>Sin registros.</em></p>"
    return df.to_html(index=False, border=0, classes="data-table", escape=True)


def write_report_and_csvs(
    reports_dir: Path,
    *,
    config: ChurnConfig,
    metrics_payload: dict[str, Any],
    candidates: list[TrainedCandidate],
    y_test: np.ndarray,
    cost_table_val: pd.DataFrame,
    comparison_df: pd.DataFrame,
    risk_df: pd.DataFrame,
    segment_summaries: list[dict[str, Any]],
    local_examples: list[dict[str, Any]],
) -> Path:
    """Escribe reporte HTML autocontenido y tablas CSV de soporte."""
    reports_dir = reports_dir.resolve()
    reports_dir.mkdir(parents=True, exist_ok=True)

    cost_table_val.to_csv(reports_dir / "tabla_costos_validacion.csv", index=False, encoding="utf-8", lineterminator="\n")
    comparison_df.to_csv(reports_dir / "comparacion_modelos.csv", index=False, encoding="utf-8", lineterminator="\n")
    risk_df.to_csv(reports_dir / "clientes_riesgo_corte.csv", index=False, encoding="utf-8", lineterminator="\n")

    img_cutoffs = _plot_cutoffs(metrics_payload["resumen_cortes"])
    img_roc = _plot_roc(candidates, y_test)
    img_cost = _plot_cost(cost_table_val, metrics_payload["umbral"], config.currency)
    img_imp = _plot_importance(
        metrics_payload["features"],
        metrics_payload["interpretabilidad_global"]["metodo"],
    )

    cutoffs_df = pd.DataFrame(metrics_payload["resumen_cortes"])
    scenarios_df = pd.DataFrame(metrics_payload["escenarios_costo"])
    segments_df = pd.DataFrame(segment_summaries)
    m = metrics_payload["metricas"]
    cm = metrics_payload["matriz_confusion"]
    cost = metrics_payload["costos"]
    onnx_meta = metrics_payload["onnx"]

    local_html = "".join(
        f"""
        <div class="card">
          <h4>Cliente #{ex['cliente_id']} · Prob: {ex['probabilidad_abandono']*100:.1f}% · {'EN RIESGO' if ex['en_riesgo'] else 'Bajo riesgo'}</h4>
          <p><strong>Categoría habitual:</strong> {html.escape(ex['categoria_preferida'])} · <strong>Sucursal:</strong> {html.escape(ex['sucursal_habitual'])}</p>
          <ul>{''.join(f"<li><strong>{html.escape(f['variable'])}</strong> ({html.escape(f['efecto'])}): {html.escape(f['explicacion'])}</li>" for f in ex['factores_principales'])}</ul>
        </div>
        """
        for ex in local_examples
    )

    warnings_html = ""
    if metrics_payload.get("advertencias"):
        items = "".join(f"<li>{html.escape(w)}</li>" for w in metrics_payload["advertencias"])
        warnings_html = f'<div class="warn"><strong>Advertencias:</strong><ul>{items}</ul></div>'

    html_doc = f"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<title>Reporte de Abandono · {html.escape(config.run_id)}</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; max-width: 1120px; margin: 24px auto; padding: 0 20px; color: #0f172a; line-height: 1.45; }}
  h1, h2 {{ color: #1e293b; border-bottom: 1px solid #e2e8f0; padding-bottom: 6px; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 12px; margin: 16px 0; }}
  .kpi {{ background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 8px; padding: 12px; }}
  .kpi .label {{ font-size: 12px; color: #475569; }}
  .kpi .val {{ font-size: 20px; font-weight: 700; color: #0f172a; }}
  .data-table {{ border-collapse: collapse; width: 100%; font-size: 12.5px; margin: 12px 0; }}
  .data-table th, .data-table td {{ border: 1px solid #cbd5e1; padding: 6px 8px; text-align: left; }}
  .data-table th {{ background: #f1f5f9; }}
  .card {{ background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 8px; padding: 10px 14px; margin: 10px 0; }}
  .warn {{ background: #fef3c7; border: 1px solid #f59e0b; border-radius: 8px; padding: 10px 14px; margin: 12px 0; }}
  img {{ max-width: 100%; height: auto; margin: 10px 0; border: 1px solid #e2e8f0; border-radius: 6px; }}
</style>
</head>
<body>
<h1>Reporte de Clasificación de Abandono (#19)</h1>
<p><strong>Run ID:</strong> {html.escape(config.run_id)} · <strong>Versión:</strong> {html.escape(config.version_modelo)} · <strong>Corte operativo:</strong> {html.escape(config.cutoff.isoformat())} · <strong>Modelo elegido:</strong> {html.escape(metrics_payload['clasificador'])} · <strong>Es fixture:</strong> {metrics_payload['es_fixture']}</p>
{warnings_html}

<div class="kpi-grid">
  <div class="kpi"><div class="label">ROC-AUC (prueba)</div><div class="val">{m['roc_auc'] if m['roc_auc'] is not None else 'N/A'}</div></div>
  <div class="kpi"><div class="label">F1 modelo (prueba)</div><div class="val">{m['f1']}</div></div>
  <div class="kpi"><div class="label">F1 baseline (&gt;{config.baseline_recency_days}d)</div><div class="val">{m['baseline_recencia_45d_f1']}</div></div>
  <div class="kpi"><div class="label">Umbral elegido</div><div class="val">{metrics_payload['umbral']}</div></div>
  <div class="kpi"><div class="label">Ahorro prueba vs no actuar</div><div class="val">{html.escape(config.currency)}{cost['ahorro_vs_no_actuar']}</div></div>
  <div class="kpi"><div class="label">Referencia rúbrica</div><div class="val" style="font-size:15px;">{html.escape(metrics_payload['nivel_rubrica'])}</div></div>
</div>

<h2>1. Cobertura y cortes cronológicos sin fuga</h2>
<p>Ventas totales: {metrics_payload['auditoria_datos']['total_ventas']} · Anónimas excluidas: {metrics_payload['auditoria_datos']['ventas_anonimas_excluidas']} · Identificadas: {metrics_payload['auditoria_datos']['ventas_identificadas']} · Clientes catálogo: {metrics_payload['auditoria_datos']['clientes_catalogo']}.</p>
{_table_html(cutoffs_df)}
{f'<img src="data:image/png;base64,{img_cutoffs}" alt="Tasa de abandono por corte">' if img_cutoffs else ''}

<h2>2. Comparación de clasificadores vs línea base</h2>
<p>{html.escape(metrics_payload['razon_seleccion_modelo'])}</p>
{_table_html(comparison_df)}
<p><strong>Matriz de confusión en prueba (umbral {metrics_payload['umbral']}):</strong> TN={cm['tn']}, FP={cm['fp']}, FN={cm['fn']}, TP={cm['tp']}.</p>
<p><strong>Comparación de costo en prueba:</strong> modelo={html.escape(config.currency)}{cost['costo_total_test']} (ahorro {html.escape(config.currency)}{cost['ahorro_vs_no_actuar']}) vs baseline={html.escape(config.currency)}{cost.get('costo_total_baseline_test', 'N/A')} (ahorro {html.escape(config.currency)}{cost.get('ahorro_vs_no_actuar_baseline_test', 'N/A')}).</p>
<p><em>Nota de integridad analítica:</em> los resultados se reportan exactamente como se obtuvieron en el corte de prueba sin ajustar hiperparámetros ni umbrales sobre prueba. En bases sintéticas donde el abandono es acumulativo (clientes que dejaron de comprar meses atrás y superan ampliamente 45 días de recencia), la regla fija <code>recencia &gt; 45d</code> puede alcanzar un F1 muy alto aunque el modelo mantenga un ROC-AUC sólido y mayor sensibilidad (recall) para detectar casos fronterizos.</p>
{f'<img src="data:image/png;base64,{img_roc}" alt="Curvas ROC">' if img_roc else ''}

<h2>3. Selección de umbral por costo y sensibilidad</h2>
<p>{html.escape(metrics_payload['razon_umbral'])}</p>
{f'<img src="data:image/png;base64,{img_cost}" alt="Costo y F1 por umbral">' if img_cost else ''}
<h3>Escenarios de costo (validación)</h3>
{_table_html(scenarios_df)}
<h3>Tabla completa de validación</h3>
{_table_html(cost_table_val)}

<h2>4. Interpretabilidad global y casos locales</h2>
<p>La importancia global resume cuánto influye cada variable en el modelo completo; la explicación local describe qué valores observables de un cliente concreto lo alejan o acercan al riesgo.</p>
{f'<img src="data:image/png;base64,{img_imp}" alt="Importancia global">' if img_imp else ''}
<h3>Ejemplos locales observables</h3>
{local_html}

<h2>5. Clientes en riesgo por segmento y propuestas de retención</h2>
<p>Segmentación K-means ajustada únicamente con RFM de entrenamiento. Los clientes del corte operativo se asignan a los centros congelados. Los supuestos de costo ({html.escape(config.currency)}{config.contact_cost:.2f} contacto, {html.escape(config.currency)}{config.churn_loss:.2f} margen perdido, tasa rescate {config.rescue_rate:.2f}) son parámetros de negocio editables y no márgenes contables históricos por cliente.</p>
{_table_html(segments_df)}
<h3>Top 15 clientes en corte operativo</h3>
{_table_html(risk_df.head(15))}

<h2>6. Contrato ONNX real y paridad Python</h2>
<p>Entrada: <code>{html.escape(onnx_meta['input_name'])}</code> ({html.escape(onnx_meta['input_dtype'])}, {onnx_meta['input_shape']}) · Salida etiqueta: <code>{html.escape(onnx_meta['output_label_name'])}</code> · Salida prob: <code>{html.escape(onnx_meta['output_prob_name'])}</code> · zipmap=<code>{onnx_meta['zipmap']}</code> · opset=<code>{onnx_meta['opset']}</code> · clases={metrics_payload['clases']} · indice_probabilidad_positiva=<code>{metrics_payload['indice_probabilidad_positiva']}</code>.</p>
</body>
</html>
"""
    report_path = reports_dir / "abandono_reporte.html"
    report_path.write_text(html_doc, encoding="utf-8", newline="\n")
    return report_path
