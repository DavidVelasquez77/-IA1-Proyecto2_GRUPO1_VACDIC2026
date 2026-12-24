import { describe, expect, it } from "vitest";
import { buildCampaignProposal } from "../src/campaigns.js";
import { evaluateK, scaleMatrix, segmentClients } from "../src/clustering.js";
import type { ClientRFMRow } from "../src/types.js";

function makeSyntheticClients(): ClientRFMRow[] {
  const rows: ClientRFMRow[] = [];
  // Grupo 1: Fieles de alto valor (recencia baja, frecuencia alta, monto alto)
  for (let i = 1; i <= 8; i++) {
    rows.push({
      cliente_id: i,
      ultima_compra: "2026-11-26",
      recencia_dias: 3 + (i % 4),
      frecuencia_ventas: 12 + (i % 3),
      monto_total: 1200 + i * 25,
      ticket_promedio: 100 + i,
      categoria_preferida: "vitaminas",
      sucursal_habitual_id: 2,
      sucursal_habitual: "Zona 10",
      lineas_con_descuento: 1,
      total_lineas: 15,
      pct_uso_promocion: 0.06,
      afiliado_lealtad: 1,
      fecha_registro: "2025-06-10",
    });
  }
  // Grupo 2: En riesgo de inactividad (recencia alta, frecuencia baja, monto bajo)
  for (let i = 9; i <= 16; i++) {
    rows.push({
      cliente_id: i,
      ultima_compra: "2026-08-15",
      recencia_dias: 90 + i,
      frecuencia_ventas: 1 + (i % 2),
      monto_total: 80 + i * 2,
      ticket_promedio: 50 + (i % 5),
      categoria_preferida: "analgésico",
      sucursal_habitual_id: 1,
      sucursal_habitual: "Zona 1",
      lineas_con_descuento: 0,
      total_lineas: 2,
      pct_uso_promocion: 0,
      afiliado_lealtad: 0,
      fecha_registro: "2025-08-01",
    });
  }
  // Grupo 3: Cazadores de promociones
  for (let i = 17; i <= 24; i++) {
    rows.push({
      cliente_id: i,
      ultima_compra: "2026-11-12",
      recencia_dias: 15 + (i % 5),
      frecuencia_ventas: 6 + (i % 2),
      monto_total: 420 + i * 4,
      ticket_promedio: 70 + (i % 4),
      categoria_preferida: "antigripal",
      sucursal_habitual_id: 3,
      sucursal_habitual: "Quetzaltenango",
      lineas_con_descuento: 5,
      total_lineas: 8,
      pct_uso_promocion: 0.62,
      afiliado_lealtad: 1,
      fecha_registro: "2025-09-01",
    });
  }
  return rows;
}

describe("Clustering K-means, codo, silueta y campañas", () => {
  it("excluye columnas constantes al escalar", () => {
    const rows = makeSyntheticClients().map((r) => ({ ...r, afiliado_lealtad: 1 }));
    const scaled = scaleMatrix(rows);
    expect(scaled.excludedConstantVars).toContain("afiliado_lealtad");
    expect(scaled.usedVars).not.toContain("afiliado_lealtad");
  });

  it("restringe k_max cuando hay pocos clientes y rechaza N < 3", () => {
    const five = makeSyntheticClients().slice(0, 5);
    const ev = evaluateK(five, 2, 10);
    expect(ev.k_max_aplicado).toBe(4);
    expect(ev.tabla.map((t) => t.k)).toEqual([2, 3, 4]);
    expect(ev.justificacion).toContain("se ajustó");

    expect(() => evaluateK(five.slice(0, 2), 2, 5)).toThrow(/al menos 3 clientes/);
    expect(() => segmentClients(five, 5)).toThrow(/Clientes insuficientes/);
  });

  it("detecta k=3 en tres grupos bien separados y genera centroides y campañas concretas", () => {
    const rows = makeSyntheticClients();
    const ev = evaluateK(rows, 2, 6);
    expect(ev.k_sugerido).toBe(3);
    const maximum = Math.max(...ev.tabla.map((candidate) => candidate.silueta));
    expect(ev.k_sugerido).toBe(ev.tabla.find((candidate) => maximum - candidate.silueta <= 0.005)?.k);
    expect(ev.justificacion).toContain(`silueta máxima (${maximum.toFixed(4)})`);
    const state = segmentClients(rows, 3);
    expect(state.silueta).toBeGreaterThan(0.5);
    expect(state.segmentos).toHaveLength(3);
    expect(state.segmentos.reduce((s, g) => s + g.tamano, 0)).toBe(rows.length);

    for (const seg of state.segmentos) {
      expect(seg.centroide_original.monto_total).toBeGreaterThan(0);
      const camp = buildCampaignProposal(seg, state);
      expect(camp.objetivo.length).toBeGreaterThan(5);
      expect(camp.canal.length).toBeGreaterThan(3);
      expect(camp.mensaje.length).toBeGreaterThan(10);
      expect(camp.metrica_exito.length).toBeGreaterThan(5);
      expect(camp.productos_foco.length).toBeGreaterThan(0);
    }
  });
});
