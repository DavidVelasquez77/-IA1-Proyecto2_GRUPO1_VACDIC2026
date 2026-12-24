"""Generación reproducible de reportes Markdown y HTML para fase2/reglas (#18)."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from .config import RulesConfig


def build_markdown_report(
    *,
    config: RulesConfig,
    reglas_payload: dict[str, Any],
    metrics_payload: dict[str, Any],
    min_observed: str | None,
    max_observed: str | None,
) -> str:
    datos = metrics_payload["datos"]
    ev = metrics_payload["evaluacion_top_5"]
    res = metrics_payload["resumen_reglas"]
    rules = reglas_payload["reglas"]
    proposals = metrics_payload.get("propuestas_comerciales", [])
    baseline = metrics_payload.get("baseline_top_10", [])
    protocol = metrics_payload.get("protocolo_evaluacion") or {}
    surprise = metrics_payload.get("regla_destacada")
    improvement = ev.get("mejora_relativa_pct")
    improvement_text = f"{improvement:.2f} %" if improvement is not None else "no definida (base cero)"

    lines: list[str] = [
        "# Reporte reproducible: Minería de reglas de asociación (`fase2/reglas/` · Issue #18)",
        "",
        f"- **Run ID:** `{config.run_id}`",
        f"- **Versión de reglas:** `{config.reglas_version}` (`schema_version`: `{config.schema_version}`)",
        f"- **Origen de datos:** `{config.source_mode}`",
        f"- **Rango observado:** `{min_observed}` a `{max_observed}`",
        f"- **Evaluación temporal ({config.timezone}):** entrenamiento hasta `{protocol.get('fin_entrenamiento')}`; prueba de `{protocol.get('inicio_prueba')}` a `{config.cutoff.isoformat()}`.",
        "- **Publicación:** reglas reajustadas con todas las ventas hasta el corte. Las métricas proceden del ajuste anterior al periodo de prueba.",
        f"- **Estado de evaluación:** `{ev.get('estado', 'evaluado')}`.",
        f"- **Parámetros:** algoritmo=`{config.algorithm}`, `min_support={config.min_support}`, `min_confidence={config.min_confidence}`, filtro estricto `lift > {max(1.0, config.min_lift)}`, `max_len={config.max_len}`, `top_k={config.top_k}`",
        "",
        "---",
        "",
        "## 1. Calidad de datos y separación temporal (sin fuga)",
        "",
        "| Métrica de preparación | Valor |",
        "| --- | ---: |",
        f"| Ventas totales leídas | {datos['ventas_totales_leidas']} |",
        f"| Registros inválidos excluidos | {datos['registros_invalidos_excluidos']} |",
        f"| Líneas inválidas excluidas (`cantidad<=0` o `precio<0`) | {datos['lineas_invalidas_excluidas']} |",
        f"| Canastas vacías excluidas | {datos['canastas_vacias_excluidas']} |",
        f"| Canastas anónimas incluidas (`cliente_id IS NULL`) | {datos['canastas_anonimas']} |",
        f"| Canastas para publicación (`<= fecha_corte`) | {datos['canastas_train']} |",
        f"| Canastas de entrenamiento de evaluación | {datos.get('canastas_train_evaluacion', 0)} |",
        f"| Canastas de 1 ítem en entrenamiento | {datos['canastas_un_item_train']} |",
        f"| Canastas de prueba en las semanas reservadas | {datos['canastas_prueba_totales']} |",
        f"| Canastas evaluables en prueba (`\\|B\\| >= 2`) | {datos['canastas_evaluables_prueba']} |",
        f"| Canastas insuficientes (`\\|B\\| = 1`) en prueba | {datos['canastas_insuficientes_un_item_prueba']} |",
        f"| Total de consultas evaluadas `Q` | {datos['total_consultas_evaluadas']} |",
        "",
        "---",
        "",
        "## 2. Evaluación `acierto@5` contra línea base de más vendidos",
        "",
        "| Métrica | Valor |",
        "| --- | ---: |",
        f"| `acierto_reglas` (`acierto@5` global sobre todo `Q`) | {ev['acierto_reglas']:.4f} ({ev['acierto_reglas']*100:.2f} %) |",
        f"| `acierto_top_5_sobre_cubiertas` (solo consultas con candidato) | {ev['acierto_top_5_sobre_cubiertas']:.4f} ({ev['acierto_top_5_sobre_cubiertas']*100:.2f} %) |",
        f"| `acierto_baseline_mas_vendidos` (Top-5 entrenamiento) | {ev['acierto_baseline_mas_vendidos']:.4f} ({ev['acierto_baseline_mas_vendidos']*100:.2f} %) |",
        f"| `mejora_relativa_pct` (global vs baseline) | {improvement_text} |",
        f"| `cobertura_reglas` (`consultas_con_candidatos / Q`) | {ev['cobertura_reglas']:.4f} ({ev['cobertura_reglas']*100:.2f} %) |",
        f"| Consultas con / sin candidatos | {ev['consultas_con_candidatos_reglas']} / {ev['consultas_sin_candidatos_reglas']} |",
        f"| Total reglas exportadas (`simple` / `multi_antecedente`) | {res['total_reglas_exportadas']} ({res['reglas_simples']} / {res['reglas_multi_antecedente']}) |",
        f"| `lift` máximo / mediana | {res['lift_max']:.4f} / {res['lift_mediana']:.4f} |",
        "",
        "> El acierto global cuenta como fallo las consultas sin candidatos. Ambos métodos usan las mismas consultas. Sin consultas evaluables no hay estimación de acierto.",
        "",
        "### Línea base de más vendidos (solo entrenamiento)",
        "",
        "| Posición | `producto_id` | Producto | Ventas distintas | Unidades |",
        "| ---: | ---: | --- | ---: | ---: |",
    ]
    for b in baseline[:10]:
        lines.append(f"| {b['posicion']} | {b['producto_id']} | {b['nombre']} | {b['ventas']} | {b['unidades']} |")

    calibration = protocol.get("calibracion_minimos") or {}
    lines.extend([
        "", "### Diagnóstico de mínimos", "",
        f"Validación interna de {calibration.get('inicio_validacion', 'no disponible')} a {calibration.get('fin_validacion', 'no disponible')}. "
        "Se compara acierto global en el tramo anterior a la prueba final. Los mínimos aplicados son los configurados.",
        "", "| Soporte mínimo | Confianza mínima | Reglas | Acierto | Línea base |",
        "| ---: | ---: | ---: | ---: | ---: |",
    ])
    for row in calibration.get("candidatos", []):
        lines.append(f"| {row['min_support']:.4f} | {row['min_confidence']:.4f} | {row['reglas']} | "
                     f"{row['acierto']:.4f} | {row['baseline']:.4f} |")
    if not calibration.get("candidatos"):
        lines.append("| Sin datos suficientes | | | | |")
    lines.append(f"Parámetros sugeridos por validación interna: {calibration.get('sugerido') or 'sin estimación'}.")

    lines.extend([
        "",
        "---",
        "",
        "## 3. Reglas minadas (`lift > 1.0`, orden determinista)",
        "",
        "| # | Antecedentes | Consecuentes | Tipo | Soporte | Confianza | Lift |",
        "| ---: | --- | --- | --- | ---: | ---: | ---: |",
    ])
    for idx, r in enumerate(rules, start=1):
        ants = ", ".join(f"{pid} ({nom})" for pid, nom in zip(r["antecedentes"], r["antecedentes_nombres"]))
        cons = ", ".join(f"{pid} ({nom})" for pid, nom in zip(r["consecuentes"], r["consecuentes_nombres"]))
        lines.append(
            f"| {idx} | {ants} | {cons} | `{r['tipo_regla']}` | {r['soporte']:.4f} | {r['confianza']:.4f} | {r['lift']:.4f} |"
        )
    if not rules:
        lines.append("| — | Sin reglas que superen los umbrales y `lift > 1.0` | — | — | — | — | — |")

    lines.extend([
        "",
        "---",
        "",
        "## 4. Propuestas concretas de combos y acomodo en tienda",
        "",
    ])
    for p in proposals:
        lines.append(f"### {p['titulo']}")
        lines.append(f"- **Estrategia:** {p['accion_comercial']}")
        lines.append(f"- **Criterio:** {p.get('criterio_seleccion', 'Lift y margen disponible')}.")
        lines.append(
            f"- **Evidencia estadística:** regla líder `{p['regla_principal']}` · "
            f"soporte = **{p['soporte']:.4f}** ({p['soporte']*100:.2f} %), "
            f"confianza = **{p['confianza_principal']:.4f}** ({p['confianza_principal']*100:.2f} %), "
            f"lift = **{p['lift']:.4f}**."
        )
        precio_conj_txt = (
            f"Q {p['precio_conjunto_q']:.2f}" if p.get("precio_conjunto_q") is not None else "no disponible"
        )
        if p.get("costo_conjunto_q") is not None and p.get("margen_unitario_conjunto_q") is not None:
            econ_txt = (
                f"precio conjunto **{precio_conj_txt}**, costo conjunto **Q {p['costo_conjunto_q']:.2f}**, "
                f"**margen conjunto Q {p['margen_unitario_conjunto_q']:.2f}** (**{p['margen_pct']:.2f} %**)."
            )
        else:
            econ_txt = (
                f"precio conjunto **{precio_conj_txt}**, costo conjunto **no disponible**, "
                "**margen no disponible**."
            )
        lines.append(f"- **Economía del combo (por unidad de cada producto):** {econ_txt}")
        lines.append("- **Desglose de productos:**")
        for prod in p["productos"]:
            receta_txt = "requiere receta" if prod["requiere_receta"] else "venta libre OTC"
            precio_u_txt = (
                f"Q {prod['precio_venta']:.2f}" if prod.get("precio_venta") is not None else "no disponible"
            )
            if prod.get("costo") is not None and prod.get("margen_unitario") is not None:
                prod_econ = (
                    f"precio {precio_u_txt}, costo Q {prod['costo']:.2f}, "
                    f"**margen unitario Q {prod['margen_unitario']:.2f}**"
                )
            else:
                prod_econ = f"precio {precio_u_txt}, costo no disponible, **margen no disponible**"
            lines.append(
                f"  - ID `{prod['producto_id']}` · **{prod['nombre']}** ({prod['presentacion']}, {receta_txt}): {prod_econ}."
            )
        lines.append("")

    if surprise:
        lines.extend([
            "## 5. Interpretación crítica de una regla destacada",
            "",
            f"- {', '.join(surprise['antecedentes'])} → {', '.join(surprise['consecuentes'])}. Lift {surprise['lift']:.4f}; {surprise['canastas_con_regla']} de {surprise['canastas_totales']} canastas.",
            f"- Canastas de la regla con descuento en alguno de esos productos: {surprise.get('canastas_regla_con_descuento', 'no disponible')}. Distribución mensual: {surprise.get('canastas_regla_por_mes', 'no disponible')}.",
            f"- Descuento en los productos implicados, entre canastas con el antecedente: {surprise.get('canastas_antecedente_con_descuento', 'no disponible')} de {surprise.get('canastas_antecedente', 'no disponible')}.",
            f"- {surprise['interpretacion']}",
            "",
        ])

    return "\n".join(lines).rstrip() + "\n"


def write_reports(
    reports_dir: Path,
    *,
    config: RulesConfig,
    reglas_payload: dict[str, Any],
    metrics_payload: dict[str, Any],
    min_observed: str | None,
    max_observed: str | None,
) -> tuple[Path, Path]:
    reports_dir.mkdir(parents=True, exist_ok=True)
    md_text = build_markdown_report(
        config=config,
        reglas_payload=reglas_payload,
        metrics_payload=metrics_payload,
        min_observed=min_observed,
        max_observed=max_observed,
    )
    md_path = reports_dir / "reglas_reporte.md"
    md_tmp = md_path.with_suffix(".md.tmp")
    md_tmp.write_text(md_text, encoding="utf-8")
    md_tmp.replace(md_path)

    ev = metrics_payload["evaluacion_top_5"]
    datos = metrics_payload["datos"]
    rules_rows = "".join(
        f"<tr><td>{i}</td><td>{html.escape(', '.join(r['antecedentes_nombres']))}</td>"
        f"<td>{html.escape(', '.join(r['consecuentes_nombres']))}</td>"
        f"<td><code>{html.escape(r['tipo_regla'])}</code></td>"
        f"<td>{r['soporte']:.4f}</td><td>{r['confianza']:.4f}</td><td>{r['lift']:.4f}</td></tr>"
        for i, r in enumerate(reglas_payload["reglas"], start=1)
    )
    def _fmt_q(val: Any) -> str:
        return f"Q {val:.2f}" if val is not None else "no disponible"

    def _fmt_margin(p: dict[str, Any]) -> str:
        if p.get("margen_unitario_conjunto_q") is not None and p.get("margen_pct") is not None:
            return f"Q {p['margen_unitario_conjunto_q']:.2f} ({p['margen_pct']:.2f}%)"
        return "no disponible"

    props_html = "".join(
        f"<section><h3>{html.escape(p['titulo'])}</h3>"
        f"<p><strong>Estrategia:</strong> {html.escape(p['accion_comercial'])}<br>"
        f"<strong>Soporte:</strong> {p['soporte']:.4f} · <strong>Confianza:</strong> {p['confianza_principal']:.4f} · "
        f"<strong>Lift:</strong> {p['lift']:.4f}<br>"
        f"<strong>Precio conjunto:</strong> {_fmt_q(p.get('precio_conjunto_q'))} · "
        f"<strong>Costo:</strong> {_fmt_q(p.get('costo_conjunto_q'))} · "
        f"<strong>Margen conjunto:</strong> {_fmt_margin(p)}</p></section>"
        for p in metrics_payload.get("propuestas_comerciales", [])
    )
    surprise = metrics_payload.get("regla_destacada")
    surprise_html = (
        "<p>Sin reglas suficientes para destacar una asociación.</p>" if not surprise else
        f"<p>{html.escape(', '.join(surprise['antecedentes']))} → "
        f"{html.escape(', '.join(surprise['consecuentes']))}. "
        f"Lift {surprise['lift']:.4f}; {surprise['canastas_con_regla']} de "
        f"{surprise['canastas_totales']} canastas. Con descuento observado: "
        f"{surprise.get('canastas_regla_con_descuento', 'no disponible')}. "
        f"Distribución mensual: {html.escape(str(surprise.get('canastas_regla_por_mes', 'no disponible')))}. "
        f"Descuento entre canastas del antecedente: {html.escape(str(surprise.get('canastas_antecedente_con_descuento', 'no disponible')))} de {html.escape(str(surprise.get('canastas_antecedente', 'no disponible')))}. "
        f"{html.escape(surprise['interpretacion'])}</p>"
    )
    protocol = metrics_payload.get("protocolo_evaluacion") or {}
    calibration = protocol.get("calibracion_minimos") or {}
    calibration_rows = "".join(
        f"<tr><td>{r['min_support']:.4f}</td><td>{r['min_confidence']:.4f}</td>"
        f"<td>{r['reglas']}</td><td>{r['acierto']:.4f}</td><td>{r['baseline']:.4f}</td></tr>"
        for r in calibration.get("candidatos", [])
    )
    html_doc = f"""<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<title>Reporte Reglas de Asociación · {html.escape(config.run_id)}</title>
<style>
body {{ font-family: system-ui, sans-serif; max-width: 980px; margin: 2rem auto; padding: 0 1rem; color: #0f172a; }}
table {{ border-collapse: collapse; width: 100%; margin: 1rem 0; }}
th, td {{ border: 1px solid #cbd5e1; padding: 0.45rem 0.65rem; text-align: left; font-size: 0.92rem; }}
th {{ background: #f1f5f9; }}
code {{ background: #f1f5f9; padding: 0.1rem 0.3rem; border-radius: 4px; }}
</style>
</head>
<body>
<h1>Reporte de Reglas de Asociación (<code>{html.escape(config.reglas_version)}</code>)</h1>
<p><strong>Run ID:</strong> <code>{html.escape(config.run_id)}</code> · <strong>Corte:</strong> {html.escape(config.cutoff.isoformat())} ({html.escape(config.timezone)}) · <strong>Origen:</strong> {html.escape(config.source_mode)}</p>
<h2>Evaluación Top-5 vs Baseline</h2>
<p>Entrenamiento de evaluación hasta {html.escape(str(protocol.get('fin_entrenamiento', 'no disponible')))}.
Prueba desde {html.escape(str(protocol.get('inicio_prueba', 'no disponible')))} hasta el corte.
Estado: {html.escape(str(ev.get('estado', 'evaluado')))}.</p>
<p>Canastas entrenamiento: <strong>{datos['canastas_train']}</strong> · Consultas prueba evaluadas: <strong>{datos['total_consultas_evaluadas']}</strong> · Cobertura: <strong>{ev['cobertura_reglas']:.4f}</strong></p>
<p><code>acierto@5</code> global reglas: <strong>{ev['acierto_reglas']:.4f}</strong> · sobre cubiertas: <strong>{ev['acierto_top_5_sobre_cubiertas']:.4f}</strong> · baseline más vendidos: <strong>{ev['acierto_baseline_mas_vendidos']:.4f}</strong></p>
<h2>Diagnóstico de mínimos</h2>
<p>Validación interna de {html.escape(str(calibration.get('inicio_validacion', 'no disponible')))} a {html.escape(str(calibration.get('fin_validacion', 'no disponible')))}. Los mínimos aplicados son los configurados.</p>
<table><thead><tr><th>Soporte</th><th>Confianza</th><th>Reglas</th><th>Acierto</th><th>Línea base</th></tr></thead>
<tbody>{calibration_rows or '<tr><td colspan="5">Sin datos suficientes</td></tr>'}</tbody></table>
<h2>Reglas exportadas (lift &gt; 1.0)</h2>
<table><thead><tr><th>#</th><th>Antecedentes</th><th>Consecuentes</th><th>Tipo</th><th>Soporte</th><th>Confianza</th><th>Lift</th></tr></thead>
<tbody>{rules_rows or '<tr><td colspan="7">Sin reglas exportadas</td></tr>'}</tbody></table>
<h2>Propuestas comerciales sustentadas</h2>
{props_html or '<p>No hay propuestas disponibles sin reglas activas.</p>'}
<h2>Interpretación de una regla destacada</h2>
{surprise_html}
</body>
</html>
"""
    html_path = reports_dir / "reglas_reporte.html"
    html_tmp = html_path.with_suffix(".html.tmp")
    html_tmp.write_text(html_doc, encoding="utf-8")
    html_tmp.replace(html_path)
    return md_path, html_path
