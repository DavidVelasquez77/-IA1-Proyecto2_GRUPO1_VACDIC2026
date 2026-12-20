package auth

import (
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/golang-jwt/jwt/v5"
)

const testSecret = "secreto-prueba-local-no-usar-en-prod-1234"

func signToken(t *testing.T, secret string, method jwt.SigningMethod, claims jwt.MapClaims) string {
	t.Helper()
	tok := jwt.NewWithClaims(method, claims)
	s, err := tok.SignedString([]byte(secret))
	if err != nil {
		t.Fatalf("error firmando token: %v", err)
	}
	return s
}

func TestMiddleware_AuthAndOrigin(t *testing.T) {
	v := NewValidator(testSecret, "robotin", []string{"http://localhost:8501", "http://pc2.example:8003"}, false, []string{"cliente", "farmaceutico", "gerente"})
	handler := v.Middleware(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		c, ok := ClaimsFromContext(r.Context())
		if !ok || c.Rol == "" {
			t.Fatalf("claims ausentes o inválidos en contexto")
		}
		w.WriteHeader(http.StatusOK)
	}))

	now := time.Now().UTC()
	validCliente := signToken(t, testSecret, jwt.SigningMethodHS256, jwt.MapClaims{
		"iss":        "robotin",
		"sub":        "cliente15",
		"rol":        "cliente",
		"cliente_id": 15,
		"exp":        now.Add(5 * time.Minute).Unix(),
	})
	clienteSinID := signToken(t, testSecret, jwt.SigningMethodHS256, jwt.MapClaims{
		"iss": "robotin",
		"sub": "cliente15",
		"rol": "cliente",
		"exp": now.Add(5 * time.Minute).Unix(),
	})
	validSvcMed := signToken(t, testSecret, jwt.SigningMethodHS256, jwt.MapClaims{
		"iss": "robotin",
		"sub": "svc-medicina",
		"rol": "farmaceutico",
		"exp": now.Add(5 * time.Minute).Unix(),
	})
	validFarmHumano := signToken(t, testSecret, jwt.SigningMethodHS256, jwt.MapClaims{
		"iss":         "robotin",
		"sub":         "farm.zona10",
		"rol":         "farmaceutico",
		"sucursal_id": 2,
		"exp":         now.Add(5 * time.Minute).Unix(),
	})
	validGerente := signToken(t, testSecret, jwt.SigningMethodHS256, jwt.MapClaims{
		"iss": "robotin",
		"sub": "svc-marketing",
		"rol": "gerente",
		"exp": now.Add(5 * time.Minute).Unix(),
	})
	unknownRole := signToken(t, testSecret, jwt.SigningMethodHS256, jwt.MapClaims{
		"iss": "robotin",
		"sub": "admin",
		"rol": "superadmin",
		"exp": now.Add(5 * time.Minute).Unix(),
	})
	expired := signToken(t, testSecret, jwt.SigningMethodHS256, jwt.MapClaims{
		"iss": "robotin",
		"sub": "svc-medicina",
		"rol": "farmaceutico",
		"exp": now.Add(-1 * time.Minute).Unix(),
	})
	wrongAlg := signToken(t, testSecret, jwt.SigningMethodHS384, jwt.MapClaims{
		"iss": "robotin",
		"sub": "svc-medicina",
		"rol": "farmaceutico",
		"exp": now.Add(5 * time.Minute).Unix(),
	})

	cases := []struct {
		name   string
		auth   string
		origin string
		want   int
	}{
		{"ok_cliente", "Bearer " + validCliente, "http://localhost:8501", http.StatusOK},
		{"ok_svc_medicina", "Bearer " + validSvcMed, "", http.StatusOK},
		{"ok_farmaceutico_humano", "Bearer " + validFarmHumano, "", http.StatusOK},
		{"ok_svc_marketing", "Bearer " + validGerente, "http://pc2.example:8003", http.StatusOK},
		{"sin_token", "", "", http.StatusUnauthorized},
		{"token_alterado", "Bearer " + validSvcMed + "x", "", http.StatusUnauthorized},
		{"token_expirado", "Bearer " + expired, "", http.StatusUnauthorized},
		{"algoritmo_hs384", "Bearer " + wrongAlg, "", http.StatusUnauthorized},
		{"cliente_sin_id", "Bearer " + clienteSinID, "", http.StatusUnauthorized},
		{"rol_desconocido", "Bearer " + unknownRole, "", http.StatusUnauthorized},
		{"origin_no_permitido", "Bearer " + validSvcMed, "http://evil.example", http.StatusForbidden},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			req := httptest.NewRequest(http.MethodPost, "/mcp", nil)
			if tc.auth != "" {
				req.Header.Set("Authorization", tc.auth)
			}
			if tc.origin != "" {
				req.Header.Set("Origin", tc.origin)
			}
			rec := httptest.NewRecorder()
			handler.ServeHTTP(rec, req)
			if rec.Code != tc.want {
				t.Fatalf("%s: esperaba HTTP %d, obtuvo %d (%s)", tc.name, tc.want, rec.Code, rec.Body.String())
			}
		})
	}
}

func TestMiddleware_RequireOriginStrict(t *testing.T) {
	v := NewValidator(testSecret, "robotin", []string{"http://localhost:8501"}, true, []string{"gerente"})
	h := v.Middleware(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))
	tok := signToken(t, testSecret, jwt.SigningMethodHS256, jwt.MapClaims{
		"iss": "robotin",
		"sub": "gerente",
		"rol": "gerente",
		"exp": time.Now().UTC().Add(5 * time.Minute).Unix(),
	})

	req := httptest.NewRequest(http.MethodPost, "/mcp", nil)
	req.Header.Set("Authorization", "Bearer "+tok)
	rec := httptest.NewRecorder()
	h.ServeHTTP(rec, req)
	if rec.Code != http.StatusForbidden {
		t.Fatalf("esperaba 403 cuando REQUIRE_ORIGIN=true y falta Origin, obtuvo %d", rec.Code)
	}
}
