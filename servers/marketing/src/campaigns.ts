import type { CampaignProposal, SegmentSummary, SegmentationState } from "./types.js";

function meanOf(state: SegmentationState, key: string): number {
  return state.means[key] ?? 0;
}

export function describeSegmentBehavior(
  seg: SegmentSummary,
  state: SegmentationState,
): { nombre: string; enfoque: string; variables_representativas: string[] } {
  const rec = seg.centroide_original.recencia_dias ?? meanOf(state, "recencia_dias");
  const freq = seg.centroide_original.frecuencia_ventas ?? meanOf(state, "frecuencia_ventas");
  const monto = seg.centroide_original.monto_total ?? meanOf(state, "monto_total");
  const promo = seg.centroide_original.pct_uso_promocion ?? meanOf(state, "pct_uso_promocion");
  const lealtad = seg.centroide_original.afiliado_lealtad ?? meanOf(state, "afiliado_lealtad");

  const mRec = meanOf(state, "recencia_dias");
  const mFreq = meanOf(state, "frecuencia_ventas");
  const mMonto = meanOf(state, "monto_total");
  const mPromo = meanOf(state, "pct_uso_promocion");

  const reps: string[] = [];
  if (freq > mFreq * 1.15) reps.push("alta_frecuencia");
  else if (freq < mFreq * 0.85) reps.push("baja_frecuencia");

  if (monto > mMonto * 1.15) reps.push("alto_monto");
  else if (monto < mMonto * 0.85) reps.push("bajo_monto");

  if (rec > mRec * 1.2) reps.push("alta_recencia_inactivo");
  else if (rec < mRec * 0.8) reps.push("compra_reciente");

  if (promo > mPromo * 1.2 && promo > 0.1) reps.push("alto_uso_promociones");
  if (lealtad >= 0.65) reps.push("mayoria_lealtad");

  if (reps.length === 0) reps.push("comportamiento_promedio");

  if (freq >= mFreq * 1.15 && monto >= mMonto * 1.15 && rec <= mRec * 1.05) {
    return { nombre: "Clientes fieles de alto valor", enfoque: "retencion_y_beneficios", variables_representativas: reps };
  }
  if (rec > mRec * 1.2 && freq <= mFreq * 0.95) {
    return { nombre: "En riesgo de inactividad", enfoque: "reactivacion", variables_representativas: reps };
  }
  if (promo > mPromo * 1.2 && promo > 0.1) {
    return { nombre: "Cazadores de promociones", enfoque: "conversion_sin_erosion", variables_representativas: reps };
  }
  if (freq >= mFreq * 1.05 && rec <= mRec) {
    return { nombre: "Recurrentes activos", enfoque: "venta_cruzada", variables_representativas: reps };
  }
  return { nombre: "Compradores ocasionales", enfoque: "activacion_frecuencia", variables_representativas: reps };
}

export function buildCampaignProposal(
  seg: SegmentSummary,
  state: SegmentationState,
  objetivoOverride?: string,
): CampaignProposal {
  const behavior = describeSegmentBehavior(seg, state);
  const topCats = seg.categorias_principales.length > 0 ? seg.categorias_principales : ["cuidado personal"];
  const topSuc = seg.sucursales_principales[0] ?? "todas las sucursales";
  const rec = seg.centroide_original.recencia_dias ?? 0;
  const freq = seg.centroide_original.frecuencia_ventas ?? 0;
  const monto = seg.centroide_original.monto_total ?? 0;

  let objetivo = objetivoOverride?.trim() || "";
  let canal = "WhatsApp / Correo de lealtad";
  let descuento = 10;
  let mensaje = "";
  let metrica = "";

  switch (behavior.enfoque) {
    case "retencion_y_beneficios":
      objetivo = objetivo || "Sostener la recurrencia y premiar la fidelidad del segmento";
      canal = "App / WhatsApp VIP y puntos dobles en sucursal";
      descuento = 5;
      mensaje = `Gracias por elegirnos en ${topSuc}: acumula doble beneficio en ${topCats.join(" y ")} durante este mes.`;
      metrica = "Tasa de recompra a 60 días >= 85 % y ticket promedio estable.";
      break;
    case "reactivacion":
      objetivo = objetivo || "Recuperar clientes con alta recencia antes del abandono definitivo";
      canal = "Correo + SMS personalizado";
      descuento = 15;
      mensaje = `Te extrañamos en ${topSuc}. Usa un cupón de 15 % en tu próxima compra de ${topCats[0]} válido por 14 días.`;
      metrica = "Tasa de reactivación >= 20 % en 30 días y retorno de frecuencia.";
      break;
    case "conversion_sin_erosion":
      objetivo = objetivo || "Elevar el tamaño de canasta protegiendo el margen";
      canal = "Correo promocional + material en punto de venta";
      descuento = 10;
      mensaje = `Arma tu paquete en ${topCats.join(" + ")} y recibe 10 % en productos de venta libre seleccionados.`;
      metrica = "Unidades por ticket (+15 %) y margen bruto por campaña positivo.";
      break;
    case "venta_cruzada":
      objetivo = objetivo || "Incrementar variedad de categorías compradas";
      canal = "WhatsApp / Ticket digital";
      descuento = 8;
      mensaje = `Complementa tus compras habituales de ${topCats[0]} con 8 % en productos complementarios de venta libre.`;
      metrica = "Categorías distintas por cliente (+0.4) en 60 días.";
      break;
    default:
      objetivo = objetivo || "Aumentar frecuencia de visita trimestral";
      canal = "Correo informativo + recordatorio en caja";
      descuento = 10;
      mensaje = `En ${topSuc} tienes 10 % en tu segunda compra de ${topCats[0]} dentro de los próximos 30 días.`;
      metrica = "Frecuencia trimestral (+1 visita) y tasa de canje >= 12 %.";
      break;
  }

  return {
    segmento_id: seg.segmento_id,
    nombre_segmento: seg.nombre,
    objetivo,
    productos_foco: topCats.slice(0, 3),
    canal,
    descuento_sugerido_pct: descuento,
    mensaje,
    metrica_exito: metrica,
    justificacion:
      `Segmento con ${seg.tamano} clientes (${seg.porcentaje_clientes}%): ` +
      `recencia promedio ${rec.toFixed(1)} días, frecuencia ${freq.toFixed(1)} ventas y monto promedio Q${monto.toFixed(2)}. ` +
      `Categorías dominantes: ${topCats.join(", ")}. Sucursal principal: ${topSuc}.`,
  };
}
