package sqlguard

import (
	"strings"
	"testing"
)

func intPtr(v int) *int { return &v }

func TestValidateReadOnlySelect_Valid(t *testing.T) {
	q, err := ValidateReadOnlySelect(
		"SELECT producto_id, existencias FROM farmacia.vw_inventario_vigente WHERE LOWER(producto) = LOWER('Acetaminofén');",
		nil, 100, 500,
	)
	if err != nil {
		t.Fatalf("esperaba consulta válida, obtuvo error: %v", err)
	}
	if q.LimitApplied != 100 {
		t.Fatalf("esperaba LimitApplied=100, obtuvo %d", q.LimitApplied)
	}
	if !strings.Contains(q.WrappedSQL, "LIMIT 101") {
		t.Fatalf("WrappedSQL debe pedir limite+1 para detectar truncado: %s", q.WrappedSQL)
	}
}

func TestValidateReadOnlySelect_AllowsWriteWordsInsideStringLiteral(t *testing.T) {
	q, err := ValidateReadOnlySelect(
		"SELECT * FROM farmacia.vw_inventario_vigente WHERE producto = 'drop delete update'",
		intPtr(10), 100, 500,
	)
	if err != nil {
		t.Fatalf("no debe rechazar palabras clave dentro de comillas simples: %v", err)
	}
	if q.LimitApplied != 10 {
		t.Fatalf("esperaba LimitApplied=10, obtuvo %d", q.LimitApplied)
	}
}

func TestValidateReadOnlySelect_RejectsUnsafeQueries(t *testing.T) {
	cases := []struct {
		name string
		sql  string
		lim  *int
	}{
		{"vacio", "   ", nil},
		{"delete", "DELETE FROM farmacia.producto", nil},
		{"insert", "INSERT INTO farmacia.producto(nombre) VALUES ('x')", nil},
		{"update_cte", "WITH x AS (UPDATE farmacia.producto SET precio_venta = 1 RETURNING *) SELECT * FROM x", nil},
		{"select_into", "SELECT * INTO tmp_leak FROM farmacia.vw_inventario_vigente", nil},
		{"multi_statement", "SELECT 1; DROP TABLE farmacia.venta", nil},
		{"line_comment", "SELECT * FROM farmacia.vw_inventario_vigente -- comentario", nil},
		{"block_comment", "SELECT /* x */ * FROM farmacia.vw_inventario_vigente", nil},
		{"dollar_quote", "SELECT $$hola$$", nil},
		{"limite_cero", "SELECT 1", intPtr(0)},
		{"limite_mayor_max", "SELECT 1", intPtr(501)},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if _, err := ValidateReadOnlySelect(tc.sql, tc.lim, 100, 500); err == nil {
				t.Fatalf("esperaba error para %s (%q)", tc.name, tc.sql)
			}
		})
	}
}

func TestValidateExplainSelect(t *testing.T) {
	ex, err := ValidateExplainSelect("SELECT sucursal_id, COUNT(*) FROM farmacia.vw_ventas_resumen GROUP BY sucursal_id;")
	if err != nil {
		t.Fatalf("esperaba EXPLAIN válido, obtuvo error: %v", err)
	}
	if !strings.HasPrefix(ex.ExplainSQL, "EXPLAIN (FORMAT TEXT) ") {
		t.Fatalf("prefijo inesperado: %s", ex.ExplainSQL)
	}
	if strings.Contains(strings.ToUpper(ex.ExplainSQL), "ANALYZE") {
		t.Fatalf("EXPLAIN no debe incluir ANALYZE: %s", ex.ExplainSQL)
	}

	for _, bad := range []string{
		"EXPLAIN ANALYZE SELECT 1",
		"EXPLAIN SELECT 1",
		"ANALYZE farmacia.venta",
		"DELETE FROM farmacia.venta",
		"SELECT 1; SELECT 2",
	} {
		if _, err := ValidateExplainSelect(bad); err == nil {
			t.Fatalf("esperaba rechazo de EXPLAIN para %q", bad)
		}
	}
}

func TestNormalizeViewName(t *testing.T) {
	for input, want := range map[string]string{
		"vw_catalogo_publico":          "vw_catalogo_publico",
		"farmacia.vw_catalogo_publico": "vw_catalogo_publico",
		"  FARMACIA.VW_VENTAS_RESUMEN ": "vw_ventas_resumen",
	} {
		got, err := NormalizeViewName(input)
		if err != nil || got != want {
			t.Fatalf("NormalizeViewName(%q) = (%q, %v), esperaba (%q, nil)", input, got, err, want)
		}
	}

	for _, bad := range []string{
		"",
		"pg_catalog.pg_roles",
		"public.users",
		"a.b.c",
		"vw_x; DROP TABLE venta",
	} {
		if _, err := NormalizeViewName(bad); err == nil {
			t.Fatalf("esperaba error para NormalizeViewName(%q)", bad)
		}
	}
}
