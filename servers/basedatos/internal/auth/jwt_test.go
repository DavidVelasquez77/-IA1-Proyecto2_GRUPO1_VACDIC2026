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
	v := NewValidator(testSecret, "robotin", []string{"http://localhost:8501"}, false, []string{"farmaceutico"})
	handler := v.Middleware(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		c, ok := ClaimsFromContext(r.Context())
		if !ok || c.Rol != "farmaceutico" {
			t.Fatalf("claims ausentes o inválidos en contexto")
		}
		w.WriteHeader(http.StatusOK)
	}))

	now := time.Now().UTC()
	validSvc := signToken(t, testSecret, jwt.SigningMethodHS256, jwt.MapClaims{
		"iss": "robotin",
		"sub": "svc-medicina",
		"rol": "farmaceutico",
		"exp": now.Add(5 * time.Minute).Unix(),
	})
	expired := signToken(t, testSecret, jwt.SigningMethodHS256, jwt.MapClaims{
		"iss": "robotin",
		"sub": "svc-medicina",
		"rol": "farmaceutico",
		"exp": now.Add(-1 * time.Minute).Unix(),
	})
	wrongRole := signToken(t, testSecret, jwt.SigningMethodHS256, jwt.MapClaims{
		"iss":        "robotin",
		"sub":        "cliente15",
		"rol":        "cliente",
		"cliente_id": 15,
		"exp":        now.Add(5 * time.Minute).Unix(),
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
		{"ok_servicio", "Bearer " + validSvc, "", http.StatusOK},
		{"ok_origin_permitido", "Bearer " + validSvc, "http://localhost:8501", http.StatusOK},
		{"sin_token", "", "", http.StatusUnauthorized},
		{"token_alterado", "Bearer " + validSvc + "x", "", http.StatusUnauthorized},
		{"token_expirado", "Bearer " + expired, "", http.StatusUnauthorized},
		{"algoritmo_hs384", "Bearer " + wrongAlg, "", http.StatusUnauthorized},
		{"origin_no_permitido", "Bearer " + validSvc, "http://evil.example", http.StatusForbidden},
		{"rol_no_habilitado", "Bearer " + wrongRole, "", http.StatusForbidden},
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
