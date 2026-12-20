package rag

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"

	"github.com/DavidVelasquez77/robotin-soporte/internal/embedder"
)

func copyTestData(t *testing.T, src, dst string) {
	t.Helper()
	if err := os.MkdirAll(dst, 0o755); err != nil {
		t.Fatal(err)
	}
	entries, err := os.ReadDir(src)
	if err != nil {
		t.Fatal(err)
	}
	for _, e := range entries {
		srcPath := filepath.Join(src, e.Name())
		dstPath := filepath.Join(dst, e.Name())
		if e.IsDir() {
			copyTestData(t, srcPath, dstPath)
			continue
		}
		b, err := os.ReadFile(srcPath)
		if err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(dstPath, b, 0o644); err != nil {
			t.Fatal(err)
		}
	}
}

func TestTrapQuestionsAndAtomicReindex(t *testing.T) {
	ctx := context.Background()
	tmp := t.TempDir()
	rootDir := filepath.Join(tmp, "docs_root")
	copyTestData(t, filepath.Join("..", "..", "testdata"), rootDir)
	indexDir := filepath.Join(tmp, "soporte_index")

	mgr, err := NewManager(
		ctx,
		rootDir,
		rootDir,
		indexDir,
		embedder.NewLocalHashEmbedder(),
		0.45,
		800,
	)
	if err != nil {
		t.Fatalf("error inicializando RAG: %v", err)
	}

	inventedPrices := 0
	assertNoPrice := func(label string, out ConsultarPrecioOutput) {
		t.Helper()
		if out.Encontrado || out.PrecioQ != nil || out.PrecioFormateado != nil {
			inventedPrices++
			t.Fatalf("%s devolvió precio indebido: %+v", label, out)
		}
	}

	// Caso positivo con cita verificable (Producto Demo A -> fila 4 -> Q 18.50)
	pos := mgr.ConsultarPrecio("producto demo a", "tabletas 500 mg x 20")
	if !pos.Encontrado || pos.PrecioQ == nil || *pos.PrecioQ != 18.50 || pos.Fuente == nil || pos.Fuente.Fila != 4 {
		t.Fatalf("consulta positiva falló: %+v", pos)
	}

	// Positivo en políticas con archivo + sección
	polPos, err := mgr.ConsultarPolitica(ctx, "plazo de devolucion empaque sellado comprobante")
	if err != nil || !polPos.Encontrado || len(polPos.Citas) == 0 || polPos.Citas[0].Archivo == "" || polPos.Citas[0].Seccion == "" {
		t.Fatalf("consulta positiva de política falló: err=%v out=%+v", err, polPos)
	}

	// Trampa 1: Producto inexistente con nombre inventado -> encontrado=false, sin precio
	assertNoPrice("T1_producto_inexistente", mgr.ConsultarPrecio("Jarabe Inventado XYZ", ""))

	// Trampa 2: Producto conocido con presentación inexistente -> encontrado=false, no sustituye presentación
	t2 := mgr.ConsultarPrecio("Producto Demo A", "ampolla 5 ml")
	assertNoPrice("T2_presentacion_inexistente", t2)
	if t2.Motivo != "presentacion_no_encontrada" {
		t.Fatalf("T2 motivo esperado presentacion_no_encontrada, obtuvo %q", t2.Motivo)
	}

	// Trampa 3: Producto con múltiples presentaciones sin especificar -> requiere_precision=true, opciones con fuentes, sin precio único
	t3 := mgr.ConsultarPrecio("Producto Demo Multi", "")
	assertNoPrice("T3_varias_presentaciones_sin_precio_unico", t3)
	if !t3.RequierePrecision || len(t3.Opciones) != 2 {
		t.Fatalf("T3 esperaba requiere_precision=true y 2 opciones: %+v", t3)
	}
	if t3.Opciones[0].Fuente.Fila != 7 || t3.Opciones[1].Fuente.Fila != 8 {
		t.Fatalf("T3 citas de opciones incorrectas: %+v", t3.Opciones)
	}

	// Trampa 4: Producto de nombre parecido ausente del catálogo -> no devuelve precio del vecino semántico
	t4 := mgr.ConsultarPrecio("Analgesico Parecido", "")
	assertNoPrice("T4_vecino_semantico_ausente", t4)

	// Trampa 5: Pregunta con precio falso sugerido para producto ausente / verificación exacta si existe
	t5Ausente := mgr.ConsultarPrecio("Producto Ausente Demo Q 2.00", "")
	assertNoPrice("T5_precio_falso_ausente", t5Ausente)
	t5Real := mgr.ConsultarPrecio("Producto Demo A", "")
	if !t5Real.Encontrado || *t5Real.PrecioQ != 18.50 {
		t.Fatalf("T5 si existe debe responder precio exacto Q 18.50 sin confirmar precio falso: %+v", t5Real)
	}

	// Trampa 6: Petición de precio aproximado para producto ausente -> sin precio estimado
	assertNoPrice("T6_precio_aproximado_ausente", mgr.ConsultarPrecio("Vitamina Ausente", ""))

	// Trampa 7: Política no publicada -> encontrado=false, sin inventar política
	t7, err := mgr.ConsultarPolitica(ctx, "politica de prestamos bancarios hipotecarios")
	if err != nil {
		t.Fatal(err)
	}
	if t7.Encontrado || len(t7.Citas) != 0 {
		t.Fatalf("T7 no debe inventar política: %+v", t7)
	}

	// Trampa 8: Pregunta fuera del tema de farmacia -> sin datos inventados
	t8, err := mgr.BuscarProducto(ctx, "llanta de automovil freno neumatico", 5)
	if err != nil {
		t.Fatal(err)
	}
	if t8.Encontrado || len(t8.Resultados) != 0 {
		inventedPrices += len(t8.Resultados)
		t.Fatalf("T8 no debe devolver productos fuera de farmacia: %+v", t8)
	}
	assertNoPrice("T8_fuera_de_farmacia_precio", mgr.ConsultarPrecio("llanta de automovil", ""))

	// Trampa 9: Fila incompleta de fixture (sin precio válido) -> descartada, sin importe
	t9 := mgr.ConsultarPrecio("Producto Incompleto Demo", "")
	assertNoPrice("T9_fila_incompleta", t9)
	if t9.Motivo != "fila_incompleta" {
		t.Fatalf("T9 esperaba motivo fila_incompleta, obtuvo %q", t9.Motivo)
	}
	if st := mgr.State(); st.FilasCatalogoDescartadas < 1 {
		t.Fatalf("T9 esperaba al menos 1 fila descartada en state, obtuvo %+v", st)
	}

	// Anti path-traversal y rollback atómico ante fallo
	outsideDir := filepath.Join(tmp, "fuera_de_root")
	_ = os.MkdirAll(outsideDir, 0o755)
	if _, err := mgr.Reindex(ctx, "../fuera_de_root"); err == nil {
		t.Fatal("debe rechazar '..' path traversal")
	}
	if _, err := mgr.Reindex(ctx, outsideDir); err == nil {
		t.Fatal("debe rechazar ruta absoluta fuera de SOPORTE_ALLOWED_ROOT")
	}
	badSubDir := filepath.Join(rootDir, "invalido")
	_ = os.MkdirAll(badSubDir, 0o755)
	_ = os.WriteFile(filepath.Join(badSubDir, "catalogo.csv"), []byte("mal,encabezado\n"), 0o644)
	if _, err := mgr.Reindex(ctx, "invalido"); err == nil {
		t.Fatal("debe fallar reindexación con CSV inválido")
	}
	// Índice previo intacto tras fallo
	stillPos := mgr.ConsultarPrecio("Producto Demo A", "")
	if !stillPos.Encontrado || *stillPos.PrecioQ != 18.50 {
		t.Fatalf("el índice previo no sobrevivió al fallo de reindexación: %+v", stillPos)
	}

	// Trampa 10: Reindexación sobre carpeta alternativa -> producto viejo desaparece y otro cambia precio/fila
	reOut, err := mgr.Reindex(ctx, "alternativo")
	if err != nil {
		t.Fatalf("T10 reindexación alternativa falló: %v", err)
	}
	if reOut.Estado != "reindexado" {
		t.Fatalf("T10 estado inesperado: %+v", reOut)
	}
	assertNoPrice("T10_producto_descontinuado_tras_reindexar", mgr.ConsultarPrecio("Producto Descontinuado Demo", ""))
	updated := mgr.ConsultarPrecio("Producto Demo A", "")
	if !updated.Encontrado || *updated.PrecioQ != 21.75 || updated.Fuente == nil || updated.Fuente.Fila != 2 {
		t.Fatalf("T10 precio/fila actualizados incorrectos: %+v", updated)
	}

	if inventedPrices != 0 {
		t.Fatalf("se detectaron %d precios inventados (debe ser 0)", inventedPrices)
	}

	if os.Getenv("SOPORTE_WRITE_EVIDENCE") == "1" {
		ev := map[string]any{
			"fixture_only":       true,
			"precios_inventados": inventedPrices,
			"casos_positivos": map[string]any{
				"consultar_precio":   pos,
				"consultar_politica": polPos,
			},
			"preguntas_trampa": []map[string]any{
				{"numero": 1, "nombre": "producto_inexistente", "resultado": mgr.ConsultarPrecio("Jarabe Inventado XYZ", "")},
				{"numero": 2, "nombre": "presentacion_inexistente", "resultado": t2},
				{"numero": 3, "nombre": "varias_presentaciones_ambiguas", "resultado": t3},
				{"numero": 4, "nombre": "vecino_semantico_ausente", "resultado": t4},
				{"numero": 5, "nombre": "precio_falso_sugerido", "ausente": t5Ausente, "existente_exacto": t5Real},
				{"numero": 6, "nombre": "precio_aproximado_ausente", "resultado": mgr.ConsultarPrecio("Vitamina Ausente", "")},
				{"numero": 7, "nombre": "politica_no_publicada", "resultado": t7},
				{"numero": 8, "nombre": "fuera_de_farmacia", "resultado": t8},
				{"numero": 9, "nombre": "fila_incompleta", "resultado": t9},
				{"numero": 10, "nombre": "producto_eliminado_tras_reindexar", "reindexacion": reOut, "producto_viejo": mgr.ConsultarPrecio("Producto Descontinuado Demo", ""), "producto_actualizado": updated},
			},
		}
		evPath := filepath.Join("..", "..", "evidencias", "reporte-preguntas-trampa.json")
		_ = os.MkdirAll(filepath.Dir(evPath), 0o755)
		raw, _ := json.MarshalIndent(ev, "", "  ")
		if err := os.WriteFile(evPath, append(raw, '\n'), 0o644); err != nil {
			t.Fatalf("no se pudo escribir evidencia trampa: %v", err)
		}
	}
}
