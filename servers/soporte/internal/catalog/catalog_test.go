package catalog

import (
	"os"
	"path/filepath"
	"testing"
)

func TestLoadCatalogCSV_QuotesBOMAccentsAndDiscardedRows(t *testing.T) {
	dir := t.TempDir()
	csvPath := filepath.Join(dir, "catalogo.csv")
	// UTF-8 BOM + comillas con comas + fila incompleta sin precio
	content := "\xEF\xBB\xBFproducto,presentacion,categoria,laboratorio,precio_q,requiere_receta\n" +
		"Ácido Ascórbico Demo,\"tabletas 500 mg, caja x 20\",Vitaminas,Lab Demo,24.50,false\n" +
		"Fila Incompleta Sin Precio,jarabe 100 ml,Antigripal,Lab Demo,,false\n" +
		"Fila Precio Cero,tabletas x 5,Analgésicos,Lab Demo,0,false\n"
	if err := os.WriteFile(csvPath, []byte(content), 0o644); err != nil {
		t.Fatal(err)
	}

	res, err := LoadCatalogCSV(csvPath)
	if err != nil {
		t.Fatalf("error inesperado cargando CSV: %v", err)
	}
	if len(res.Items) != 1 {
		t.Fatalf("esperaba 1 fila válida, obtuvo %d", len(res.Items))
	}
	if len(res.Discarded) != 2 {
		t.Fatalf("esperaba 2 filas descartadas, obtuvo %d", len(res.Discarded))
	}
	it := res.Items[0]
	if it.Fila != 2 || it.PrecioQ != 24.50 || it.PrecioFormateado != "Q 24.50" {
		t.Fatalf("fila o precio incorrecto: %+v", it)
	}
	if it.ProductoNorm != "acido ascorbico demo" || it.PresentacionNorm != "tabletas 500 mg, caja x 20" {
		t.Fatalf("normalización inesperada: %+v", it)
	}
}

func TestParseMarkdownPolicy_SplitsByHeadingsWithinLimit(t *testing.T) {
	dir := t.TempDir()
	mdPath := filepath.Join(dir, "politica-devoluciones.md")
	md := "# Política\n\n## Devoluciones y cambios\n\nPrimera oración del documento.\n\nSegunda oración larga para dividir fragmentos si excede el máximo configurado.\n"
	if err := os.WriteFile(mdPath, []byte(md), 0o644); err != nil {
		t.Fatal(err)
	}

	doc, chunks, err := ParseMarkdownPolicy(mdPath, 60)
	if err != nil {
		t.Fatalf("error inesperado parseando Markdown: %v", err)
	}
	if doc.ID != "politica_devoluciones" || doc.Archivo != "politica-devoluciones.md" {
		t.Fatalf("doc metadata inesperada: %+v", doc)
	}
	if len(chunks) < 2 {
		t.Fatalf("esperaba al menos 2 fragmentos con maxChunk=60, obtuvo %d", len(chunks))
	}
	for _, ch := range chunks {
		if ch.Seccion != "## Devoluciones y cambios" {
			t.Fatalf("sección perdida: %+v", ch)
		}
	}
}
