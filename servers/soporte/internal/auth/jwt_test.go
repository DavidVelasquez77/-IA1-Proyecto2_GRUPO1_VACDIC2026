package auth

import (
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/golang-jwt/jwt/v5"
)

const testSecret = "secreto-soporte-pruebas-hs256-48-bytes-exacto-123"

func signToken(t *testing.T, secret string, method jwt.SigningMethod, claims jwt.MapClaims) string {
	t.Helper()
	tok := jwt.NewWithClaims(method, claims)
	s, err := tok.SignedString([]byte(secret))
	if err != nil {
		t.Fatalf("error firmando JWT: %v", err)
	}
	return s
}

func TestMiddleware_JWTAndOriginValidation(t *testing.T) {
	v := NewValidator(
		testSecret,
		"robotin",
		[]string{"http://localhost:8501", "http://localhost:6274"},
		false,
		[]string{"cliente", "farmaceutico", "gerente"},
	)
	h := v.Middleware(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		c, ok := ClaimsFromContext(r.Context())
		if !ok || c.Rol == "" {
			t.Fatal("faltan claims en contexto")
		}
		w.WriteHeader(http.StatusOK)
	}))

	now := time.Now().UTC()
	validClient := signToken(t, testSecret, jwt.SigningMethodHS256, jwt.MapClaims{
		"iss":        "robotin",
		"sub":        "15",
		"rol":        "cliente",
		"cliente_id": 15,
		"exp":        now.Add(5 * time.Minute).Unix(),
	})
	expired := signToken(t, testSecret, jwt.SigningMethodHS256, jwt.MapClaims{
		"iss":        "robotin",
		"sub":        "15",
		"rol":        "cliente",
		"cliente_id": 15,
		"exp":        now.Add(-1 * time.Minute).Unix(),
	})
	hs384 := signToken(t, testSecret, jwt.SigningMethodHS384, jwt.MapClaims{
		"iss": "robotin",
		"sub": "1",
		"rol": "gerente",
		"exp": now.Add(5 * time.Minute).Unix(),
	})
	missingClienteID := signToken(t, testSecret, jwt.SigningMethodHS256, jwt.MapClaims{
		"iss": "robotin",
		"sub": "15",
		"rol": "cliente",
		"exp": now.Add(5 * time.Minute).Unix(),
	})

	cases := []struct {
		name   string
		auth   string
		origin string
		want   int
	}{
		{"ok_cliente", "Bearer " + validClient, "http://localhost:8501", http.StatusOK},
		{"sin_token", "", "", http.StatusUnauthorized},
		{"token_alterado", "Bearer " + validClient + "x", "", http.StatusUnauthorized},
		{"token_expirado", "Bearer " + expired, "", http.StatusUnauthorized},
		{"algoritmo_hs384", "Bearer " + hs384, "", http.StatusUnauthorized},
		{"cliente_sin_alcance", "Bearer " + missingClienteID, "", http.StatusUnauthorized},
		{"origin_no_permitido", "Bearer " + validClient, "http://evil.example", http.StatusForbidden},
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
			h.ServeHTTP(rec, req)
			if rec.Code != tc.want {
				t.Fatalf("%s: esperaba HTTP %d, obtuvo %d (%s)", tc.name, tc.want, rec.Code, rec.Body.String())
			}
		})
	}
}
