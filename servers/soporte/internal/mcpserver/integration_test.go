package mcpserver

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"strings"
	"testing"
	"time"

	"github.com/DavidVelasquez77/robotin-soporte/internal/auth"
	"github.com/DavidVelasquez77/robotin-soporte/internal/embedder"
	"github.com/DavidVelasquez77/robotin-soporte/internal/rag"
	"github.com/golang-jwt/jwt/v5"
	"github.com/modelcontextprotocol/go-sdk/mcp"
)

type headerRoundTripper struct {
	token  string
	origin string
	base   http.RoundTripper
}

func (h headerRoundTripper) RoundTrip(req *http.Request) (*http.Response, error) {
	clone := req.Clone(req.Context())
	if h.token != "" {
		clone.Header.Set("Authorization", "Bearer "+h.token)
	}
	if h.origin != "" {
		clone.Header.Set("Origin", h.origin)
	}
	base := h.base
	if base == nil {
		base = http.DefaultTransport
	}
	return base.RoundTrip(clone)
}

func makeTestJWT(t *testing.T, secret, sub, rol string, scopeID int) string {
	t.Helper()
	claims := jwt.MapClaims{
		"iss": "robotin",
		"sub": sub,
		"rol": rol,
		"exp": time.Now().UTC().Add(5 * time.Minute).Unix(),
	}
	if rol == "cliente" {
		claims["cliente_id"] = scopeID
	}
	if rol == "farmaceutico" {
		claims["sucursal_id"] = scopeID
	}
	tok := jwt.NewWithClaims(jwt.SigningMethodHS256, claims)
	s, err := tok.SignedString([]byte(secret))
	if err != nil {
		t.Fatalf("error firmando JWT: %v", err)
	}
	return s
}

func connectMCP(t *testing.T, ctx context.Context, endpoint, token, origin string) *mcp.ClientSession {
	t.Helper()
	client := mcp.NewClient(&mcp.Implementation{Name: "test-soporte-client", Version: "1.0.0"}, nil)
	transport := &mcp.StreamableClientTransport{
		Endpoint: endpoint,
		HTTPClient: &http.Client{
			Transport: headerRoundTripper{token: token, origin: origin},
		},
	}
	session, err := client.Connect(ctx, transport, nil)
	if err != nil {
		t.Fatalf("error conectando cliente MCP: %v", err)
	}
	return session
}

func copyDirRecursive(t *testing.T, src, dst string) {
	t.Helper()
	if err := os.MkdirAll(dst, 0o755); err != nil {
		t.Fatal(err)
	}
	entries, err := os.ReadDir(src)
	if err != nil {
		t.Fatal(err)
	}
	for _, e := range entries {
		sp := filepath.Join(src, e.Name())
		dp := filepath.Join(dst, e.Name())
		if e.IsDir() {
			copyDirRecursive(t, sp, dp)
			continue
		}
		b, err := os.ReadFile(sp)
		if err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(dp, b, 0o644); err != nil {
			t.Fatal(err)
		}
	}
}

func decodeToolText(t *testing.T, res *mcp.CallToolResult) map[string]any {
	t.Helper()
	if len(res.Content) == 0 {
		t.Fatalf("resultado vacío")
	}
	tc, ok := res.Content[0].(*mcp.TextContent)
	if !ok {
		t.Fatalf("se esperaba TextContent, obtuvo %T", res.Content[0])
	}
	var out map[string]any
	if err := json.Unmarshal([]byte(tc.Text), &out); err != nil {
		t.Fatalf("JSON inválido en ToolResult: %v (%s)", err, tc.Text)
	}
	return out
}

func TestIntegration_SoporteStreamableHTTPAndRoles(t *testing.T) {
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()

	tmp := t.TempDir()
	rootDir := filepath.Join(tmp, "docs")
	copyDirRecursive(t, filepath.Join("..", "..", "testdata"), rootDir)
	indexDir := filepath.Join(tmp, "index")

	mgr, err := rag.NewManager(
		ctx,
		rootDir,
		rootDir,
		indexDir,
		embedder.NewLocalHashEmbedder(),
		0.55,
		800,
	)
	if err != nil {
		t.Fatalf("error iniciando RAG: %v", err)
	}

	secret := "secreto-integracion-soporte-issue6-hs256-56-bytes-ok"
	originAllowed := "http://localhost:8501"
	validator := auth.NewValidator(
		secret,
		"robotin",
		[]string{originAllowed},
		false,
		[]string{"cliente", "farmaceutico", "gerente"},
	)
	srv := New(mgr, validator, "offline")
	httpSrv := httptest.NewServer(srv.Handler())
	defer httpSrv.Close()

	// 1. /healthz público y rechazos HTTP 401 / 403
	respHealth, err := http.Get(httpSrv.URL + "/healthz")
	if err != nil || respHealth.StatusCode != http.StatusOK {
		t.Fatalf("/healthz falló: err=%v status=%v", err, respHealth)
	}
	respHealth.Body.Close()

	reqNoTok, _ := http.NewRequestWithContext(ctx, http.MethodPost, httpSrv.URL+"/mcp", strings.NewReader(`{}`))
	respNoTok, _ := http.DefaultClient.Do(reqNoTok)
	respNoTok.Body.Close()
	if respNoTok.StatusCode != http.StatusUnauthorized {
		t.Fatalf("esperaba 401 sin token, obtuvo %d", respNoTok.StatusCode)
	}

	reqBadTok, _ := http.NewRequestWithContext(ctx, http.MethodPost, httpSrv.URL+"/mcp", strings.NewReader(`{}`))
	reqBadTok.Header.Set("Authorization", "Bearer token.alterado.invalido")
	respBadTok, err := http.DefaultClient.Do(reqBadTok)
	if err != nil {
		t.Fatalf("peticion con token alterado: %v", err)
	}
	respBadTok.Body.Close()
	if respBadTok.StatusCode != http.StatusUnauthorized {
		t.Fatalf("esperaba 401 con token alterado, obtuvo %d", respBadTok.StatusCode)
	}

	cliTok := makeTestJWT(t, secret, "15", "cliente", 15)
	reqBadOrig, _ := http.NewRequestWithContext(ctx, http.MethodPost, httpSrv.URL+"/mcp", strings.NewReader(`{}`))
	reqBadOrig.Header.Set("Authorization", "Bearer "+cliTok)
	reqBadOrig.Header.Set("Origin", "http://evil.example")
	respBadOrig, _ := http.DefaultClient.Do(reqBadOrig)
	respBadOrig.Body.Close()
	if respBadOrig.StatusCode != http.StatusForbidden {
		t.Fatalf("esperaba 403 por Origin inválido, obtuvo %d", respBadOrig.StatusCode)
	}

	// 2. Sesión CLIENTE: 4 tools en tools/list, 3 resources, 2 prompts, reindexar -> FORBIDDEN_ROLE
	cliSession := connectMCP(t, ctx, httpSrv.URL+"/mcp", cliTok, originAllowed)
	defer cliSession.Close()

	cliToolsResp, err := cliSession.ListTools(ctx, nil)
	if err != nil {
		t.Fatal(err)
	}
	var cliTools []string
	for _, tl := range cliToolsResp.Tools {
		cliTools = append(cliTools, tl.Name)
	}
	sort.Strings(cliTools)
	wantStd := []string{"buscar_en_internet", "buscar_producto", "consultar_politica", "consultar_precio"}
	if !reflect.DeepEqual(cliTools, wantStd) {
		t.Fatalf("tools cliente esperadas %v, obtuvo %v", wantStd, cliTools)
	}

	// Llamada directa indebida a reindexar_catalogo como cliente -> FORBIDDEN_ROLE
	resCliReindex, err := cliSession.CallTool(ctx, &mcp.CallToolParams{Name: "reindexar_catalogo", Arguments: map[string]any{}})
	if err != nil || !resCliReindex.IsError {
		t.Fatalf("esperaba rechazo MCP FORBIDDEN_ROLE para cliente: err=%v res=%+v", err, resCliReindex)
	}
	if body := decodeToolText(t, resCliReindex); body["error_code"] != "FORBIDDEN_ROLE" || body["data_returned"] != false {
		t.Fatalf("cuerpo FORBIDDEN_ROLE inesperado: %+v", body)
	}

	// Validación de entrada inválida -> VALIDATION_ERROR
	resInvalid, _ := cliSession.CallTool(ctx, &mcp.CallToolParams{
		Name:      "buscar_producto",
		Arguments: map[string]any{"consulta": "   ", "k": 0},
	})
	if !resInvalid.IsError || decodeToolText(t, resInvalid)["error_code"] != "VALIDATION_ERROR" {
		t.Fatalf("esperaba VALIDATION_ERROR en buscar_producto inválido: %+v", resInvalid)
	}

	// consultar_precio exacto
	resPrecio, err := cliSession.CallTool(ctx, &mcp.CallToolParams{
		Name:      "consultar_precio",
		Arguments: map[string]any{"producto": "Producto Demo A", "presentacion": "tabletas 500 mg x 20"},
	})
	if err != nil || resPrecio.IsError {
		t.Fatalf("consultar_precio falló: %v %+v", err, resPrecio)
	}
	pOut := decodeToolText(t, resPrecio)
	if pOut["encontrado"] != true || pOut["precio_q"] != 18.5 {
		t.Fatalf("precio inesperado: %+v", pOut)
	}

	// buscar_producto semántico sobre umbral
	resBuscar, err := cliSession.CallTool(ctx, &mcp.CallToolParams{
		Name:      "buscar_producto",
		Arguments: map[string]any{"consulta": "Jarabe Tos Demo menta", "k": 3},
	})
	if err != nil || resBuscar.IsError {
		t.Fatalf("buscar_producto falló: %v %+v", err, resBuscar)
	}
	if bOut := decodeToolText(t, resBuscar); bOut["encontrado"] != true {
		t.Fatalf("buscar_producto esperaba encontrado=true: %+v", bOut)
	}

	// consultar_politica con cita archivo + sección
	resPol, err := cliSession.CallTool(ctx, &mcp.CallToolParams{
		Name:      "consultar_politica",
		Arguments: map[string]any{"pregunta": "devoluciones empaque sellado comprobante"},
	})
	if err != nil || resPol.IsError || decodeToolText(t, resPol)["encontrado"] != true {
		t.Fatalf("consultar_politica falló: err=%v res=%+v", err, resPol)
	}

	// buscar_en_internet bloqueado si pregunta por precios
	resWebPrice, _ := cliSession.CallTool(ctx, &mcp.CallToolParams{
		Name:      "buscar_en_internet",
		Arguments: map[string]any{"consulta": "cuanto cuesta la aspirina precio"},
	})
	if !resWebPrice.IsError || decodeToolText(t, resWebPrice)["error_code"] != "EXTERNAL_SEARCH_BLOCKED_FOR_PRICING" {
		t.Fatalf("buscar_en_internet debe rechazar precios: %+v", resWebPrice)
	}

	// Lectura de los 3 resources y 2 prompts
	resIdx, err := cliSession.ReadResource(ctx, &mcp.ReadResourceParams{URI: "soporte://indice"})
	if err != nil || len(resIdx.Contents) == 0 {
		t.Fatalf("soporte://indice falló: %v", err)
	}
	resDocs, err := cliSession.ReadResource(ctx, &mcp.ReadResourceParams{URI: "soporte://documentos"})
	if err != nil || len(resDocs.Contents) == 0 {
		t.Fatalf("soporte://documentos falló: %v", err)
	}
	resDocOne, err := cliSession.ReadResource(ctx, &mcp.ReadResourceParams{URI: "soporte://documentos/politica_devoluciones"})
	if err != nil || !strings.Contains(resDocOne.Contents[0].Text, "Devoluciones") {
		t.Fatalf("soporte://documentos/politica_devoluciones falló: %v", err)
	}
	if _, err := cliSession.ReadResource(ctx, &mcp.ReadResourceParams{URI: "soporte://documentos/no_existe"}); err == nil {
		t.Fatal("esperaba error para documento inexistente")
	}

	p1, err := cliSession.GetPrompt(ctx, &mcp.GetPromptParams{Name: "atencion_cliente", Arguments: map[string]string{"pregunta": "devoluciones"}})
	if err != nil || len(p1.Messages) == 0 {
		t.Fatalf("prompt atencion_cliente falló: %v", err)
	}
	p2, err := cliSession.GetPrompt(ctx, &mcp.GetPromptParams{Name: "comparar_productos", Arguments: map[string]string{"producto_a": "A", "producto_b": "B"}})
	if err != nil || len(p2.Messages) == 0 {
		t.Fatalf("prompt comparar_productos falló: %v", err)
	}

	// 3. Sesión FARMACÉUTICO: mismas 4 tools y rechazo FORBIDDEN_ROLE en reindexar_catalogo
	farmTok := makeTestJWT(t, secret, "2", "farmaceutico", 2)
	farmSession := connectMCP(t, ctx, httpSrv.URL+"/mcp", farmTok, originAllowed)
	defer farmSession.Close()

	resFarmReindex, _ := farmSession.CallTool(ctx, &mcp.CallToolParams{Name: "reindexar_catalogo", Arguments: map[string]any{}})
	if !resFarmReindex.IsError || decodeToolText(t, resFarmReindex)["error_code"] != "FORBIDDEN_ROLE" {
		t.Fatalf("farmaceutico debe recibir FORBIDDEN_ROLE en reindexar_catalogo: %+v", resFarmReindex)
	}

	// 4. Sesión GERENTE: 5 tools y reindexación exitosa sobre carpeta alternativa
	gerTok := makeTestJWT(t, secret, "1", "gerente", 0)
	gerSession := connectMCP(t, ctx, httpSrv.URL+"/mcp", gerTok, originAllowed)
	defer gerSession.Close()

	gerToolsResp, err := gerSession.ListTools(ctx, nil)
	if err != nil {
		t.Fatal(err)
	}
	var gerTools []string
	for _, tl := range gerToolsResp.Tools {
		gerTools = append(gerTools, tl.Name)
	}
	sort.Strings(gerTools)
	wantGer := []string{"buscar_en_internet", "buscar_producto", "consultar_politica", "consultar_precio", "reindexar_catalogo"}
	if !reflect.DeepEqual(gerTools, wantGer) {
		t.Fatalf("tools gerente esperadas %v, obtuvo %v", wantGer, gerTools)
	}

	resGerReindex, err := gerSession.CallTool(ctx, &mcp.CallToolParams{
		Name:      "reindexar_catalogo",
		Arguments: map[string]any{"ruta": "alternativo"},
	})
	if err != nil || resGerReindex.IsError {
		t.Fatalf("gerente reindexar_catalogo falló: err=%v res=%+v", err, resGerReindex)
	}
	rOut := decodeToolText(t, resGerReindex)
	if rOut["estado"] != "reindexado" || rOut["ruta_autorizada"] != "alternativo" {
		t.Fatalf("salida de reindexar inesperada: %+v", rOut)
	}

	// Tras reindexar, consultar_precio devuelve el importe actualizado Q 21.75 (fila 2)
	resNuevoPrecio, _ := gerSession.CallTool(ctx, &mcp.CallToolParams{
		Name:      "consultar_precio",
		Arguments: map[string]any{"producto": "Producto Demo A"},
	})
	np := decodeToolText(t, resNuevoPrecio)
	if np["precio_q"] != 21.75 {
		t.Fatalf("precio tras reindexación esperado 21.75, obtuvo %+v", np)
	}

	if os.Getenv("SOPORTE_WRITE_EVIDENCE") == "1" {
		resList, _ := gerSession.ListResources(ctx, nil)
		tmplList, _ := gerSession.ListResourceTemplates(ctx, nil)
		promptList, _ := gerSession.ListPrompts(ctx, nil)
		resURIs := make([]string, 0, len(resList.Resources)+len(tmplList.ResourceTemplates))
		for _, r := range resList.Resources {
			resURIs = append(resURIs, r.URI)
		}
		for _, tm := range tmplList.ResourceTemplates {
			resURIs = append(resURIs, tm.URITemplate)
		}
		sort.Strings(resURIs)
		promptNames := make([]string, 0, len(promptList.Prompts))
		for _, p := range promptList.Prompts {
			promptNames = append(promptNames, p.Name)
		}
		sort.Strings(promptNames)

		ev := map[string]any{
			"fixture_only": true,
			"endpoint":     "http://127.0.0.1:8002/mcp",
			"seguridad_http": map[string]any{
				"sin_token_status":     respNoTok.StatusCode,
				"origin_invalido":      respBadOrig.StatusCode,
				"cliente_reindex":      decodeToolText(t, resCliReindex),
				"farmaceutico_reindex": decodeToolText(t, resFarmReindex),
			},
			"capacidades_por_rol": map[string]any{
				"cliente_tools": cliTools,
				"gerente_tools": gerTools,
				"resources":     resURIs,
				"prompts":       promptNames,
			},
			"ejemplos_mcp": map[string]any{
				"consultar_precio":             pOut,
				"buscar_producto":              decodeToolText(t, resBuscar),
				"consultar_politica":           decodeToolText(t, resPol),
				"buscar_internet_precio_error": decodeToolText(t, resWebPrice),
				"reindexar_gerente":            rOut,
				"precio_post_reindexar":        np,
				"validation_error":             decodeToolText(t, resInvalid),
				"resource_indice_json":         json.RawMessage(resIdx.Contents[0].Text),
				"prompt_atencion_preview":      p1.Messages[0].Content.(*mcp.TextContent).Text,
			},
		}
		evPath := filepath.Join("..", "..", "evidencias", "verificacion-mcp-local.json")
		_ = os.MkdirAll(filepath.Dir(evPath), 0o755)
		raw, _ := json.MarshalIndent(ev, "", "  ")
		if err := os.WriteFile(evPath, append(raw, '\n'), 0o644); err != nil {
			t.Fatalf("no se pudo escribir verificacion-mcp-local.json: %v", err)
		}
	}
}
