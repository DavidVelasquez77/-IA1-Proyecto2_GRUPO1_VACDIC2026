package mcpserver

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
	"time"

	"github.com/DavidVelasquez77/robotin-basedatos/internal/auth"
	"github.com/golang-jwt/jwt/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/modelcontextprotocol/go-sdk/mcp"
)

type bearerRoundTripper struct {
	token string
	base  http.RoundTripper
}

func (b bearerRoundTripper) RoundTrip(req *http.Request) (*http.Response, error) {
	clone := req.Clone(req.Context())
	if b.token != "" {
		clone.Header.Set("Authorization", "Bearer "+b.token)
	}
	base := b.base
	if base == nil {
		base = http.DefaultTransport
	}
	return base.RoundTrip(clone)
}

func makeServiceJWT(t *testing.T, secret, sub, rol string) string {
	t.Helper()
	tok := jwt.NewWithClaims(jwt.SigningMethodHS256, jwt.MapClaims{
		"iss": "robotin",
		"sub": sub,
		"rol": rol,
		"exp": time.Now().UTC().Add(5 * time.Minute).Unix(),
	})
	signed, err := tok.SignedString([]byte(secret))
	if err != nil {
		t.Fatalf("error firmando jwt de prueba: %v", err)
	}
	return signed
}

func callConsultar(t *testing.T, ctx context.Context, session *mcp.ClientSession, args map[string]any) (*mcp.CallToolResult, QueryOutput) {
	t.Helper()
	res, err := session.CallTool(ctx, &mcp.CallToolParams{
		Name:      "consultar",
		Arguments: args,
	})
	if err != nil {
		t.Fatalf("error de protocolo al invocar consultar: %v", err)
	}
	var out QueryOutput
	if !res.IsError {
		raw, err := json.Marshal(res.StructuredContent)
		if err != nil || string(raw) == "null" {
			if len(res.Content) > 0 {
				if tc, ok := res.Content[0].(*mcp.TextContent); ok {
					raw = []byte(tc.Text)
				}
			}
		}
		if err := json.Unmarshal(raw, &out); err != nil {
			t.Fatalf("no se pudo decodificar QueryOutput: %v (%s)", err, string(raw))
		}
	}
	return res, out
}

func TestIntegration_InventarioMinimoYPermisos(t *testing.T) {
	farmDSN := strings.TrimSpace(os.Getenv("BASEDATOS_TEST_FARMACEUTICO_URL"))
	adminDSN := strings.TrimSpace(os.Getenv("BASEDATOS_TEST_ADMIN_URL"))
	if farmDSN == "" || adminDSN == "" {
		t.Skip("omitido: defina BASEDATOS_TEST_FARMACEUTICO_URL y BASEDATOS_TEST_ADMIN_URL para pruebas reales con PostgreSQL")
	}

	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()

	farmPool, err := pgxpool.New(ctx, farmDSN)
	if err != nil {
		t.Fatalf("error abriendo pool farmaceutico: %v", err)
	}
	defer farmPool.Close()

	adminPool, err := pgxpool.New(ctx, adminDSN)
	if err != nil {
		t.Fatalf("error abriendo pool admin: %v", err)
	}
	defer adminPool.Close()

	secret := "secreto-integracion-issue7-no-usar-en-prod"
	validator := auth.NewValidator(secret, "robotin", nil, false, []string{"farmaceutico"})
	srv := New(farmPool, 5*time.Second, 100, 500, validator)
	httpSrv := httptest.NewServer(srv.Handler())
	defer httpSrv.Close()

	// 1. Verificar 401 sin token y con token alterado
	for _, tc := range []struct {
		name  string
		token string
	}{
		{"sin_token", ""},
		{"alterado", "Bearer token.invalido.alterado"},
	} {
		req, _ := http.NewRequestWithContext(ctx, http.MethodPost, httpSrv.URL+"/mcp", strings.NewReader(`{}`))
		req.Header.Set("Content-Type", "application/json")
		if tc.token != "" {
			req.Header.Set("Authorization", tc.token)
		}
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatalf("%s: error HTTP: %v", tc.name, err)
		}
		resp.Body.Close()
		if resp.StatusCode != http.StatusUnauthorized {
			t.Fatalf("%s: esperaba 401, obtuvo %d", tc.name, resp.StatusCode)
		}
	}

	// 2. Verificar permisos directos en PostgreSQL para robotin_farmaceutico
	for _, forbiddenTable := range []string{"farmacia.venta", "farmacia.detalle_venta", "farmacia.cliente", "farmacia.inventario", "farmacia.usuario_app"} {
		_, err := farmPool.Exec(ctx, "SELECT 1 FROM "+forbiddenTable+" LIMIT 1")
		var pgErr *pgconn.PgError
		if !errors.As(err, &pgErr) || pgErr.Code != "42501" {
			t.Fatalf("esperaba 42501 (permission denied) en %s, obtuvo: %v", forbiddenTable, err)
		}
	}
	if _, err := farmPool.Exec(ctx, "INSERT INTO farmacia.producto (nombre, principio_activo, laboratorio_id, presentacion, categoria, precio_venta, costo) VALUES ('x','x',1,'x','x',1,1)"); err == nil {
		t.Fatal("robotin_farmaceutico no debe poder escribir en la base")
	}

	// 3. Insertar producto temporal con 0 unidades en la foto más reciente para verificar el caso real de stock cero
	var labID, prodID, sucID int
	if err := adminPool.QueryRow(ctx, "SELECT laboratorio_id FROM farmacia.laboratorio ORDER BY laboratorio_id LIMIT 1").Scan(&labID); err != nil {
		t.Fatalf("no se pudo leer laboratorio: %v", err)
	}
	if err := adminPool.QueryRow(ctx, "SELECT sucursal_id FROM farmacia.sucursal WHERE nombre = 'Zona 10'").Scan(&sucID); err != nil {
		t.Fatalf("no se pudo leer sucursal Zona 10: %v", err)
	}
	if err := adminPool.QueryRow(ctx, `
		INSERT INTO farmacia.producto (nombre, principio_activo, laboratorio_id, presentacion, categoria, precio_venta, costo, requiere_receta)
		VALUES ('ProductoCeroTestIssue7', 'principio_cero_test', $1, 'tableta x 1', 'test', 10.00, 5.00, false)
		RETURNING producto_id`, labID).Scan(&prodID); err != nil {
		t.Fatalf("no se pudo insertar producto temporal: %v", err)
	}
	if _, err := adminPool.Exec(ctx, `
		INSERT INTO farmacia.inventario (producto_id, sucursal_id, fecha, existencias)
		VALUES ($1, $2, '2026-11-23', 15), ($1, $2, '2026-11-30', 0)`, prodID, sucID); err != nil {
		t.Fatalf("no se pudo insertar inventario temporal: %v", err)
	}
	defer func() {
		cleanupCtx, cleanupCancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cleanupCancel()
		_, _ = adminPool.Exec(cleanupCtx, "DELETE FROM farmacia.inventario WHERE producto_id = $1", prodID)
		_, _ = adminPool.Exec(cleanupCtx, "DELETE FROM farmacia.producto WHERE producto_id = $1", prodID)
	}()

	// 4. Conectar cliente MCP real con JWT válido de servicio
	jwtToken := makeServiceJWT(t, secret, "svc-medicina", "farmaceutico")
	client := mcp.NewClient(&mcp.Implementation{Name: "test-medicina", Version: "0.1.0"}, nil)
	transport := &mcp.StreamableClientTransport{
		Endpoint: httpSrv.URL + "/mcp",
		HTTPClient: &http.Client{
			Transport: bearerRoundTripper{token: jwtToken},
		},
	}
	session, err := client.Connect(ctx, transport, nil)
	if err != nil {
		t.Fatalf("error conectando cliente MCP: %v", err)
	}
	defer session.Close()

	// 4a. Una sucursal (coincide con SQL directo y NO suma histórico)
	var directStock int
	var directHistSum int
	if err := adminPool.QueryRow(ctx, `
		SELECT existencias FROM farmacia.vw_inventario_vigente
		WHERE LOWER(producto) = LOWER('Acetaminofén') AND LOWER(sucursal) = LOWER('Zona 10')`).Scan(&directStock); err != nil {
		t.Fatalf("error consultando SQL directo: %v", err)
	}
	if err := adminPool.QueryRow(ctx, `
		SELECT SUM(i.existencias) FROM farmacia.inventario i
		JOIN farmacia.producto p USING (producto_id)
		JOIN farmacia.sucursal s USING (sucursal_id)
		WHERE LOWER(p.nombre) = LOWER('Acetaminofén') AND LOWER(s.nombre) = LOWER('Zona 10')`).Scan(&directHistSum); err != nil {
		t.Fatalf("error sumando histórico: %v", err)
	}
	if directHistSum <= directStock {
		t.Fatalf("se esperaba suma histórica (%d) > stock vigente (%d)", directHistSum, directStock)
	}

	res, one := callConsultar(t, ctx, session, map[string]any{
		"sql": "SELECT producto_id, producto, principio_activo, presentacion, requiere_receta, sucursal_id, sucursal, region, estado_sucursal, fecha_vigencia, existencias FROM farmacia.vw_inventario_vigente WHERE LOWER(producto) = LOWER('Acetaminofén') AND LOWER(sucursal) = LOWER('Zona 10') ORDER BY producto_id, sucursal_id",
	})
	if res.IsError || one.TotalFilas != 1 || one.Truncado || len(one.Columnas) != 11 {
		t.Fatalf("consulta 1 sucursal inesperada: err=%v out=%+v", res.IsError, one)
	}
	gotStock := int(one.Filas[0][10].(float64))
	if gotStock != directStock {
		t.Fatalf("stock MCP (%d) != SQL directo (%d)", gotStock, directStock)
	}

	// 4b. Varias sucursales y presentaciones/productos separados (ácido acetilsalicílico)
	res, multi := callConsultar(t, ctx, session, map[string]any{
		"sql": "SELECT producto_id, producto, principio_activo, presentacion, requiere_receta, sucursal_id, sucursal, region, estado_sucursal, fecha_vigencia, existencias FROM farmacia.vw_inventario_vigente WHERE LOWER(principio_activo) = LOWER('ácido acetilsalicílico') ORDER BY producto_id, sucursal_id",
	})
	if res.IsError || multi.TotalFilas != 8 || multi.Truncado {
		t.Fatalf("consulta varias sucursales inesperada: err=%v filas=%d trunc=%v", res.IsError, multi.TotalFilas, multi.Truncado)
	}

	// 4c. Cero unidades (el último registro vigente es 0, NO suma el 15 previo)
	res, zero := callConsultar(t, ctx, session, map[string]any{
		"sql": "SELECT producto_id, producto, principio_activo, presentacion, requiere_receta, sucursal_id, sucursal, region, estado_sucursal, fecha_vigencia, existencias FROM farmacia.vw_inventario_vigente WHERE LOWER(producto) = LOWER('ProductoCeroTestIssue7') AND LOWER(sucursal) = LOWER('Zona 10')",
	})
	if res.IsError || zero.TotalFilas != 1 {
		t.Fatalf("consulta cero unidades inesperada: err=%v out=%+v", res.IsError, zero)
	}
	if int(zero.Filas[0][10].(float64)) != 0 {
		t.Fatalf("esperaba 0 unidades vigentes, obtuvo %v", zero.Filas[0][10])
	}

	// 4d. Producto no encontrado
	res, notFound := callConsultar(t, ctx, session, map[string]any{
		"sql": "SELECT producto_id, producto, existencias FROM farmacia.vw_inventario_vigente WHERE LOWER(producto) = LOWER('MedicamentoInexistenteIssue7')",
	})
	if res.IsError || notFound.TotalFilas != 0 || len(notFound.Filas) != 0 {
		t.Fatalf("consulta producto no encontrado inesperada: err=%v out=%+v", res.IsError, notFound)
	}

	// 4e. Truncado explícito cuando se alcanza el límite
	res, trunc := callConsultar(t, ctx, session, map[string]any{
		"sql":    "SELECT producto_id, sucursal_id, existencias FROM farmacia.vw_inventario_vigente ORDER BY producto_id, sucursal_id",
		"limite": 5,
	})
	if res.IsError || trunc.TotalFilas != 5 || !trunc.Truncado || trunc.LimiteAplicado != 5 {
		t.Fatalf("consulta truncada inesperada: err=%v out=%+v", res.IsError, trunc)
	}

	// 4f. Acceso denegado vía MCP sobre ventas
	res, _ = callConsultar(t, ctx, session, map[string]any{
		"sql": "SELECT venta_id, total FROM farmacia.venta LIMIT 1",
	})
	if !res.IsError {
		t.Fatal("esperaba error MCP al consultar farmacia.venta con rol farmaceutico")
	}
	errText := res.Content[0].(*mcp.TextContent).Text
	if strings.Contains(errText, "postgresql://") || strings.Contains(errText, secret) {
		t.Fatalf("error MCP filtró detalles sensibles: %s", errText)
	}

	// 4g. Rechazo de escritura vía validador SQL
	res, _ = callConsultar(t, ctx, session, map[string]any{
		"sql": "DELETE FROM farmacia.producto",
	})
	if !res.IsError {
		t.Fatal("esperaba error MCP al intentar DELETE")
	}
}
