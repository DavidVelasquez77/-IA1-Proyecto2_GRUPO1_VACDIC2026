package mcpserver

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"reflect"
	"sort"
	"strings"
	"testing"
	"time"

	"github.com/DavidVelasquez77/robotin-basedatos/internal/auth"
	"github.com/DavidVelasquez77/robotin-basedatos/internal/dbpool"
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

func makeJWT(t *testing.T, secret, sub, rol string, extra map[string]any) string {
	t.Helper()
	claims := jwt.MapClaims{
		"iss": "robotin",
		"sub": sub,
		"rol": rol,
		"exp": time.Now().UTC().Add(5 * time.Minute).Unix(),
	}
	for k, v := range extra {
		claims[k] = v
	}
	tok := jwt.NewWithClaims(jwt.SigningMethodHS256, claims)
	signed, err := tok.SignedString([]byte(secret))
	if err != nil {
		t.Fatalf("error firmando jwt de prueba: %v", err)
	}
	return signed
}

func connectClient(t *testing.T, ctx context.Context, endpoint, token string) *mcp.ClientSession {
	t.Helper()
	client := mcp.NewClient(&mcp.Implementation{Name: "test-client", Version: "1.0.0"}, nil)
	transport := &mcp.StreamableClientTransport{
		Endpoint:   endpoint,
		HTTPClient: &http.Client{Transport: bearerRoundTripper{token: token}},
	}
	session, err := client.Connect(ctx, transport, nil)
	if err != nil {
		t.Fatalf("error conectando cliente MCP: %v", err)
	}
	return session
}

func decodeStructured[T any](t *testing.T, res *mcp.CallToolResult) T {
	t.Helper()
	var out T
	raw, err := json.Marshal(res.StructuredContent)
	if err != nil || string(raw) == "null" {
		if len(res.Content) > 0 {
			if tc, ok := res.Content[0].(*mcp.TextContent); ok {
				raw = []byte(tc.Text)
			}
		}
	}
	if err := json.Unmarshal(raw, &out); err != nil {
		t.Fatalf("error decodificando salida estructurada: %v (%s)", err, string(raw))
	}
	return out
}

func sortedToolNames(t *testing.T, ctx context.Context, s *mcp.ClientSession) []string {
	t.Helper()
	list, err := s.ListTools(ctx, nil)
	if err != nil {
		t.Fatalf("ListTools falló: %v", err)
	}
	names := make([]string, 0, len(list.Tools))
	for _, tool := range list.Tools {
		names = append(names, tool.Name)
	}
	sort.Strings(names)
	return names
}

func assertPGDenied(t *testing.T, ctx context.Context, pool *pgxpool.Pool, sql, label string) {
	t.Helper()
	_, err := pool.Exec(ctx, sql)
	var pgErr *pgconn.PgError
	if !errors.As(err, &pgErr) || (pgErr.Code != "42501" && pgErr.Code != "25006") {
		t.Fatalf("%s: esperaba 42501 o 25006, obtuvo: %v", label, err)
	}
}

func TestIntegration_RolesCapacidadesLimitesYErrores(t *testing.T) {
	adminDSN := strings.TrimSpace(os.Getenv("BASEDATOS_TEST_ADMIN_URL"))
	clienteDSN := strings.TrimSpace(os.Getenv("BASEDATOS_TEST_CLIENTE_URL"))
	farmDSN := strings.TrimSpace(os.Getenv("BASEDATOS_TEST_FARMACEUTICO_URL"))
	gerenteDSN := strings.TrimSpace(os.Getenv("BASEDATOS_TEST_GERENTE_URL"))
	authDSN := strings.TrimSpace(os.Getenv("BASEDATOS_TEST_AUTH_URL"))
	if adminDSN == "" || clienteDSN == "" || farmDSN == "" || gerenteDSN == "" {
		t.Skip("omitido: defina BASEDATOS_TEST_ADMIN_URL, CLIENTE_URL, FARMACEUTICO_URL y GERENTE_URL")
	}

	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()

	adminPool, err := pgxpool.New(ctx, adminDSN)
	if err != nil {
		t.Fatalf("pool admin: %v", err)
	}
	defer adminPool.Close()

	manager, err := dbpool.Open(ctx, clienteDSN, farmDSN, gerenteDSN)
	if err != nil {
		t.Fatalf("dbpool.Open: %v", err)
	}
	defer manager.Close()

	clientePool, _ := manager.ForRole("cliente")
	farmPool, _ := manager.ForRole("farmaceutico")
	gerentePool, _ := manager.ForRole("gerente")

	// 1. Verificar que ningún rol de aplicación sea superusuario ni dueño de objetos en farmacia
	for _, rol := range []string{"robotin_cliente", "robotin_farmaceutico", "robotin_gerente", "robotin_auth"} {
		var isSuper, canCreateDB, canCreateRole bool
		err := adminPool.QueryRow(ctx,
			"SELECT rolsuper, rolcreatedb, rolcreaterole FROM pg_catalog.pg_roles WHERE rolname = $1", rol,
		).Scan(&isSuper, &canCreateDB, &canCreateRole)
		if err != nil {
			t.Fatalf("rol %s no encontrado: %v", rol, err)
		}
		if isSuper || canCreateDB || canCreateRole {
			t.Fatalf("rol %s tiene privilegios indebidos: super=%v createdb=%v createrole=%v", rol, isSuper, canCreateDB, canCreateRole)
		}
	}
	var ownedCount int
	if err := adminPool.QueryRow(ctx, `
		SELECT count(*) FROM pg_catalog.pg_class c
		JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
		JOIN pg_catalog.pg_roles r ON r.oid = c.relowner
		WHERE n.nspname = 'farmacia'
		  AND r.rolname IN ('robotin_cliente', 'robotin_farmaceutico', 'robotin_gerente', 'robotin_auth')
	`).Scan(&ownedCount); err != nil {
		t.Fatalf("error comprobando dueños: %v", err)
	}
	if ownedCount != 0 {
		t.Fatalf("ningún rol de aplicación debe ser dueño de tablas/vistas en farmacia (encontrados: %d)", ownedCount)
	}

	// 2. Verificar robotin_auth acotado (si DSN presente)
	if authDSN != "" {
		authPool, err := pgxpool.New(ctx, authDSN)
		if err != nil {
			t.Fatalf("pool auth: %v", err)
		}
		defer authPool.Close()

		var usuarios int
		if err := authPool.QueryRow(ctx, "SELECT count(*) FROM farmacia.vw_auth_usuarios").Scan(&usuarios); err != nil || usuarios < 1 {
			t.Fatalf("robotin_auth debe leer farmacia.vw_auth_usuarios (count=%d err=%v)", usuarios, err)
		}
		for _, bad := range []string{
			"SELECT 1 FROM farmacia.usuario_app LIMIT 1",
			"SELECT 1 FROM farmacia.venta LIMIT 1",
			"SELECT 1 FROM farmacia.cliente LIMIT 1",
			"SELECT 1 FROM farmacia.vw_catalogo_publico LIMIT 1",
		} {
			assertPGDenied(t, ctx, authPool, bad, "robotin_auth")
		}
	}

	// 3. Verificar denegaciones directas en PostgreSQL para los 3 roles MCP
	for _, bad := range []string{
		"SELECT 1 FROM farmacia.venta LIMIT 1",
		"SELECT 1 FROM farmacia.inventario LIMIT 1",
		"SELECT 1 FROM farmacia.cliente LIMIT 1",
		"SELECT 1 FROM farmacia.usuario_app LIMIT 1",
		"SELECT 1 FROM farmacia.vw_ventas_resumen LIMIT 1",
		"SELECT 1 FROM farmacia.vw_inventario_vigente LIMIT 1",
		"INSERT INTO farmacia.producto(nombre, principio_activo, laboratorio_id, presentacion, categoria, precio_venta, costo) VALUES ('x','x',1,'x','x',1,1)",
	} {
		assertPGDenied(t, ctx, clientePool, bad, "robotin_cliente")
	}
	for _, bad := range []string{
		"SELECT 1 FROM farmacia.venta LIMIT 1",
		"SELECT 1 FROM farmacia.cliente LIMIT 1",
		"SELECT 1 FROM farmacia.usuario_app LIMIT 1",
		"SELECT 1 FROM farmacia.vw_ventas_resumen LIMIT 1",
		"SELECT 1 FROM farmacia.vw_clientes_analisis LIMIT 1",
		"DELETE FROM farmacia.producto WHERE producto_id = -1",
	} {
		assertPGDenied(t, ctx, farmPool, bad, "robotin_farmaceutico")
	}
	for _, bad := range []string{
		"SELECT 1 FROM farmacia.usuario_app LIMIT 1",
		"SELECT 1 FROM farmacia.vw_auth_usuarios LIMIT 1",
		"SELECT 1 FROM farmacia.venta LIMIT 1",
		"DELETE FROM farmacia.venta WHERE venta_id = -1",
	} {
		assertPGDenied(t, ctx, gerentePool, bad, "robotin_gerente")
	}

	// 4. Levantar servidor MCP real (con los 3 pools)
	secret := "secreto-integracion-issue8-no-usar-en-prod"
	validator := auth.NewValidator(secret, "robotin", nil, false, []string{"cliente", "farmaceutico", "gerente"})
	srv := New(manager, 5*time.Second, 100, 500, validator)
	httpSrv := httptest.NewServer(srv.Handler())
	defer httpSrv.Close()

	// 4a. Verificar 401 sin token / alterado / rol desconocido
	unknownTok := makeJWT(t, secret, "x", "superadmin", nil)
	for _, tc := range []struct {
		name  string
		token string
	}{
		{"sin_token", ""},
		{"alterado", "Bearer token.alterado.invalido"},
		{"rol_desconocido", "Bearer " + unknownTok},
	} {
		req, _ := http.NewRequestWithContext(ctx, http.MethodPost, httpSrv.URL+"/mcp", strings.NewReader(`{}`))
		req.Header.Set("Content-Type", "application/json")
		if tc.token != "" {
			req.Header.Set("Authorization", tc.token)
		}
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			t.Fatalf("%s: %v", tc.name, err)
		}
		resp.Body.Close()
		if resp.StatusCode != http.StatusUnauthorized {
			t.Fatalf("%s: esperaba 401, obtuvo %d", tc.name, resp.StatusCode)
		}
	}

	// 4b. Sesión CLIENTE
	cliSession := connectClient(t, ctx, httpSrv.URL+"/mcp", makeJWT(t, secret, "cliente15", "cliente", map[string]any{"cliente_id": 15}))
	defer cliSession.Close()

	if got := sortedToolNames(t, ctx, cliSession); !reflect.DeepEqual(got, []string{"consultar", "describir_vista", "listar_vistas"}) {
		t.Fatalf("tools cliente inesperadas: %v", got)
	}
	resV, err := cliSession.CallTool(ctx, &mcp.CallToolParams{Name: "listar_vistas", Arguments: map[string]any{}})
	if err != nil || resV.IsError {
		t.Fatalf("cliente listar_vistas falló: %v %v", err, resV)
	}
	cliVistas := decodeStructured[ListViewsOutput](t, resV)
	if len(cliVistas.Vistas) != 2 || cliVistas.Vistas[0].Nombre != "farmacia.vw_catalogo_publico" || cliVistas.Vistas[1].Nombre != "farmacia.vw_sucursales_publicas" {
		t.Fatalf("vistas de cliente inesperadas: %+v", cliVistas)
	}

	// describir_vista permitido vs denegado
	resD, _ := cliSession.CallTool(ctx, &mcp.CallToolParams{Name: "describir_vista", Arguments: map[string]any{"nombre": "vw_catalogo_publico"}})
	if resD.IsError {
		t.Fatalf("cliente describir_vista vw_catalogo_publico falló: %+v", resD)
	}
	desc := decodeStructured[DescribeViewOutput](t, resD)
	for _, col := range desc.Columnas {
		if col.Nombre == "costo" || col.Nombre == "existencias" {
			t.Fatalf("catálogo público filtró columna prohibida: %s", col.Nombre)
		}
	}
	if resDeniedDesc, _ := cliSession.CallTool(ctx, &mcp.CallToolParams{Name: "describir_vista", Arguments: map[string]any{"nombre": "vw_ventas_resumen"}}); !resDeniedDesc.IsError {
		t.Fatal("cliente no debe poder describir vw_ventas_resumen")
	}

	// consultar permitido vs denegado
	resC, _ := cliSession.CallTool(ctx, &mcp.CallToolParams{Name: "consultar", Arguments: map[string]any{"sql": "SELECT nombre, presentacion, precio_venta, disponible FROM farmacia.vw_catalogo_publico ORDER BY producto_id LIMIT 5"}})
	if resC.IsError {
		t.Fatalf("cliente consultar catálogo falló: %+v", resC)
	}
	catOut := decodeStructured[QueryOutput](t, resC)
	if catOut.TotalFilas != 5 {
		t.Fatalf("esperaba 5 productos, obtuvo %d", catOut.TotalFilas)
	}
	if _, ok := catOut.Filas[0][3].(bool); !ok {
		t.Fatalf("disponible debe ser booleano, obtuvo %T", catOut.Filas[0][3])
	}
	resDeniedV, _ := cliSession.CallTool(ctx, &mcp.CallToolParams{Name: "consultar", Arguments: map[string]any{"sql": "SELECT * FROM farmacia.vw_ventas_resumen"}})
	if !resDeniedV.IsError {
		t.Fatal("cliente no debe consultar vw_ventas_resumen")
	}
	resDeniedCost, _ := cliSession.CallTool(ctx, &mcp.CallToolParams{Name: "consultar", Arguments: map[string]any{"sql": "SELECT * FROM farmacia.vw_producto_costo"}})
	if !resDeniedCost.IsError {
		t.Fatal("cliente no debe consultar vw_producto_costo")
	}
	if txt := resDeniedV.Content[0].(*mcp.TextContent).Text; strings.Contains(txt, "postgresql://") || strings.Contains(txt, secret) {
		t.Fatalf("error MCP filtró secretos: %s", txt)
	}

	// Recursos y prompt de cliente
	if rr, err := cliSession.ReadResource(ctx, &mcp.ReadResourceParams{URI: "bd://vistas"}); err != nil || len(rr.Contents) == 0 {
		t.Fatalf("bd://vistas falló: %v", err)
	}
	if rr, err := cliSession.ReadResource(ctx, &mcp.ReadResourceParams{URI: "bd://vistas/vw_catalogo_publico"}); err != nil || len(rr.Contents) == 0 {
		t.Fatalf("bd://vistas/vw_catalogo_publico falló: %v", err)
	}
	if _, err := cliSession.ReadResource(ctx, &mcp.ReadResourceParams{URI: "bd://vistas/vw_ventas_resumen"}); err == nil {
		t.Fatal("cliente no debe leer recurso bd://vistas/vw_ventas_resumen")
	}
	if pr, err := cliSession.GetPrompt(ctx, &mcp.GetPromptParams{Name: "pregunta_a_sql", Arguments: map[string]string{"pregunta": "¿Cuánto cuesta la Aspirina?"}}); err != nil || len(pr.Messages) == 0 {
		t.Fatalf("pregunta_a_sql falló: %v", err)
	}

	// 4c. Sesión FARMACÉUTICO (mantiene contrato #7 de Gahel + niega ventas/clientes)
	farmSession := connectClient(t, ctx, httpSrv.URL+"/mcp", makeJWT(t, secret, "svc-medicina", "farmaceutico", nil))
	defer farmSession.Close()

	if got := sortedToolNames(t, ctx, farmSession); !reflect.DeepEqual(got, []string{"consultar", "describir_vista", "listar_vistas"}) {
		t.Fatalf("tools farmaceutico inesperadas: %v", got)
	}
	resFV, _ := farmSession.CallTool(ctx, &mcp.CallToolParams{Name: "listar_vistas", Arguments: map[string]any{}})
	if got := decodeStructured[ListViewsOutput](t, resFV); len(got.Vistas) != 5 {
		t.Fatalf("farmaceutico debe ver 5 vistas, obtuvo %+v", got.Vistas)
	}
	resFInv, _ := farmSession.CallTool(ctx, &mcp.CallToolParams{Name: "consultar", Arguments: map[string]any{
		"sql": "SELECT producto_id, producto, principio_activo, presentacion, requiere_receta, sucursal_id, sucursal, region, estado_sucursal, fecha_vigencia, existencias FROM farmacia.vw_inventario_vigente WHERE LOWER(producto) = LOWER('Acetaminofén') AND LOWER(sucursal) = LOWER('Zona 10')",
	}})
	if resFInv.IsError {
		t.Fatalf("farmaceutico consultar inventario falló: %+v", resFInv)
	}
	invOut := decodeStructured[QueryOutput](t, resFInv)
	if invOut.TotalFilas != 1 || len(invOut.Columnas) != 11 {
		t.Fatalf("contrato #7 roto: %+v", invOut)
	}
	if resFDen, _ := farmSession.CallTool(ctx, &mcp.CallToolParams{Name: "consultar", Arguments: map[string]any{"sql": "SELECT * FROM farmacia.vw_clientes_analisis"}}); !resFDen.IsError {
		t.Fatal("farmaceutico no debe consultar vw_clientes_analisis")
	}
	if resFDenCost, _ := farmSession.CallTool(ctx, &mcp.CallToolParams{Name: "consultar", Arguments: map[string]any{"sql": "SELECT * FROM farmacia.vw_producto_costo"}}); !resFDenCost.IsError {
		t.Fatal("farmaceutico no debe consultar vw_producto_costo")
	}

	// 4d. Sesión GERENTE (4 tools, 15 vistas, sin vw_auth_usuarios, EXPLAIN sin ANALYZE)
	gerSession := connectClient(t, ctx, httpSrv.URL+"/mcp", makeJWT(t, secret, "svc-marketing", "gerente", nil))
	defer gerSession.Close()

	if got := sortedToolNames(t, ctx, gerSession); !reflect.DeepEqual(got, []string{"consultar", "describir_vista", "explicar_consulta", "listar_vistas"}) {
		t.Fatalf("tools gerente inesperadas: %v", got)
	}
	resGV, _ := gerSession.CallTool(ctx, &mcp.CallToolParams{Name: "listar_vistas", Arguments: map[string]any{}})
	gerVistas := decodeStructured[ListViewsOutput](t, resGV)
	if len(gerVistas.Vistas) != 15 {
		t.Fatalf("gerente debe ver exactamente 15 vistas de negocio, obtuvo %d: %+v", len(gerVistas.Vistas), gerVistas.Vistas)
	}
	resGCost, _ := gerSession.CallTool(ctx, &mcp.CallToolParams{Name: "consultar", Arguments: map[string]any{
		"sql": "SELECT producto_id, costo FROM farmacia.vw_producto_costo ORDER BY producto_id",
	}})
	if resGCost.IsError {
		t.Fatalf("gerente vw_producto_costo falló: %+v", resGCost)
	}
	costOut := decodeStructured[QueryOutput](t, resGCost)
	if costOut.TotalFilas != 19 || !reflect.DeepEqual(costOut.Columnas, []string{"producto_id", "costo"}) {
		t.Fatalf("vw_producto_costo inesperada: %+v", costOut)
	}
	for _, v := range gerVistas.Vistas {
		if v.Nombre == "farmacia.vw_auth_usuarios" {
			t.Fatal("gerente nunca debe ver vw_auth_usuarios")
		}
	}

	// Verificar vw_marketing_clientes_rfm (sin PII y sin duplicar totales)
	resRFM, _ := gerSession.CallTool(ctx, &mcp.CallToolParams{Name: "consultar", Arguments: map[string]any{
		"sql":    "SELECT * FROM farmacia.vw_marketing_clientes_rfm ORDER BY cliente_id",
		"limite": 200,
	}})
	if resRFM.IsError {
		t.Fatalf("gerente vw_marketing_clientes_rfm falló: %+v", resRFM)
	}
	rfmOut := decodeStructured[QueryOutput](t, resRFM)
	if rfmOut.TotalFilas != 120 || rfmOut.Truncado {
		t.Fatalf("esperaba 120 clientes en RFM sin truncar, obtuvo filas=%d trunc=%v", rfmOut.TotalFilas, rfmOut.Truncado)
	}
	for _, c := range rfmOut.Columnas {
		if c == "nombre" || c == "correo" {
			t.Fatalf("vw_marketing_clientes_rfm filtró PII: %s", c)
		}
	}

	// explicar_consulta válido y rechazo de EXPLAIN ANALYZE
	resExp, _ := gerSession.CallTool(ctx, &mcp.CallToolParams{Name: "explicar_consulta", Arguments: map[string]any{
		"sql": "SELECT sucursal_id, COUNT(*) FROM farmacia.vw_ventas_resumen GROUP BY sucursal_id",
	}})
	if resExp.IsError {
		t.Fatalf("explicar_consulta gerente falló: %+v", resExp)
	}
	expOut := decodeStructured[ExplainOutput](t, resExp)
	if len(expOut.Plan) == 0 {
		t.Fatal("el plan de EXPLAIN no debe venir vacío")
	}
	if resBadExp, _ := gerSession.CallTool(ctx, &mcp.CallToolParams{Name: "explicar_consulta", Arguments: map[string]any{"sql": "EXPLAIN ANALYZE SELECT 1"}}); !resBadExp.IsError {
		t.Fatal("explicar_consulta debe rechazar EXPLAIN ANALYZE")
	}

	// Truncado + límite excedido
	resTrunc, _ := gerSession.CallTool(ctx, &mcp.CallToolParams{Name: "consultar", Arguments: map[string]any{
		"sql":    "SELECT venta_id FROM farmacia.vw_ventas_resumen ORDER BY venta_id",
		"limite": 500,
	}})
	if resTrunc.IsError {
		t.Fatalf("consultar limite=500 falló: %+v", resTrunc)
	}
	if to := decodeStructured[QueryOutput](t, resTrunc); to.TotalFilas != 500 || !to.Truncado {
		t.Fatalf("esperaba 500 filas y truncado=true, obtuvo %+v", to)
	}
	if resOver, _ := gerSession.CallTool(ctx, &mcp.CallToolParams{Name: "consultar", Arguments: map[string]any{"sql": "SELECT 1", "limite": 501}}); !resOver.IsError {
		t.Fatal("limite=501 debe rechazarse")
	}

	// 5. Verificar timeout controlado y recuperación en la siguiente petición
	shortSrv := New(manager, 200*time.Millisecond, 100, 500, validator)
	shortHTTP := httptest.NewServer(shortSrv.Handler())
	defer shortHTTP.Close()
	shortSession := connectClient(t, ctx, shortHTTP.URL+"/mcp", makeJWT(t, secret, "gerente", "gerente", nil))
	defer shortSession.Close()

	resSlow, _ := shortSession.CallTool(ctx, &mcp.CallToolParams{Name: "consultar", Arguments: map[string]any{"sql": "SELECT pg_sleep(5)"}})
	if !resSlow.IsError {
		t.Fatal("esperaba error de timeout en pg_sleep(5) con límite 200ms")
	}
	resAfter, _ := shortSession.CallTool(ctx, &mcp.CallToolParams{Name: "consultar", Arguments: map[string]any{"sql": "SELECT 1 AS ok"}})
	if resAfter.IsError {
		t.Fatalf("después del timeout las siguientes consultas deben seguir funcionando: %+v", resAfter)
	}
}
