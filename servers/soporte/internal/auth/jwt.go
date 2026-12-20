package auth

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"strings"

	"github.com/golang-jwt/jwt/v5"
)

type contextKey struct{}

type Claims struct {
	Rol        string `json:"rol"`
	ClienteID  *int   `json:"cliente_id,omitempty"`
	SucursalID *int   `json:"sucursal_id,omitempty"`
	jwt.RegisteredClaims
}

type Validator struct {
	secret         []byte
	issuer         string
	allowedOrigins map[string]struct{}
	requireOrigin  bool
	allowedRoles   map[string]struct{}
}

func NewValidator(secret, issuer string, allowedOrigins []string, requireOrigin bool, allowedRoles []string) *Validator {
	origins := make(map[string]struct{}, len(allowedOrigins))
	for _, o := range allowedOrigins {
		trimmed := strings.TrimRight(strings.TrimSpace(o), "/")
		if trimmed != "" {
			origins[trimmed] = struct{}{}
		}
	}
	roles := make(map[string]struct{}, len(allowedRoles))
	for _, r := range allowedRoles {
		if trimmed := strings.TrimSpace(r); trimmed != "" {
			roles[trimmed] = struct{}{}
		}
	}
	return &Validator{
		secret:         []byte(secret),
		issuer:         issuer,
		allowedOrigins: origins,
		requireOrigin:  requireOrigin,
		allowedRoles:   roles,
	}
}

func (v *Validator) VerifyToken(tokenStr string) (Claims, error) {
	var claims Claims
	token, err := jwt.ParseWithClaims(
		tokenStr,
		&claims,
		func(t *jwt.Token) (any, error) {
			if _, ok := t.Method.(*jwt.SigningMethodHMAC); !ok {
				return nil, errors.New("algoritmo JWT no permitido")
			}
			return v.secret, nil
		},
		jwt.WithValidMethods([]string{jwt.SigningMethodHS256.Alg()}),
		jwt.WithIssuer(v.issuer),
		jwt.WithExpirationRequired(),
	)
	if err != nil || !token.Valid {
		return Claims{}, errors.New("token inválido o vencido")
	}
	if strings.TrimSpace(claims.Subject) == "" {
		return Claims{}, errors.New("token sin claim sub")
	}
	switch claims.Rol {
	case "cliente":
		if claims.ClienteID == nil || *claims.ClienteID <= 0 {
			return Claims{}, errors.New("rol cliente requiere cliente_id válido")
		}
	case "farmaceutico":
		if !strings.HasPrefix(claims.Subject, "svc-") && (claims.SucursalID == nil || *claims.SucursalID <= 0) {
			return Claims{}, errors.New("rol farmaceutico requiere sucursal_id válido")
		}
	case "gerente":
		// sin claim de alcance adicional
	default:
		return Claims{}, errors.New("rol no reconocido en token")
	}
	return claims, nil
}

func (v *Validator) Middleware(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		origin := strings.TrimRight(strings.TrimSpace(r.Header.Get("Origin")), "/")
		if origin == "" {
			if v.requireOrigin {
				writeJSONError(w, http.StatusForbidden, "ORIGIN_REQUIRED", "Encabezado Origin requerido.")
				return
			}
		} else if len(v.allowedOrigins) > 0 {
			if _, ok := v.allowedOrigins[origin]; !ok {
				writeJSONError(w, http.StatusForbidden, "ORIGIN_NOT_ALLOWED", "Origen no autorizado.")
				return
			}
		}

		authHeader := strings.TrimSpace(r.Header.Get("Authorization"))
		if !strings.HasPrefix(authHeader, "Bearer ") {
			writeJSONError(w, http.StatusUnauthorized, "UNAUTHORIZED", "Token Bearer requerido.")
			return
		}
		rawToken := strings.TrimSpace(strings.TrimPrefix(authHeader, "Bearer "))
		if rawToken == "" {
			writeJSONError(w, http.StatusUnauthorized, "UNAUTHORIZED", "Token Bearer vacío.")
			return
		}

		claims, err := v.VerifyToken(rawToken)
		if err != nil {
			writeJSONError(w, http.StatusUnauthorized, "UNAUTHORIZED", "Token inválido, alterado o vencido.")
			return
		}
		if len(v.allowedRoles) > 0 {
			if _, ok := v.allowedRoles[claims.Rol]; !ok {
				writeJSONError(w, http.StatusForbidden, "FORBIDDEN_ROLE", "Rol no habilitado en este endpoint.")
				return
			}
		}

		ctx := context.WithValue(r.Context(), contextKey{}, claims)
		next.ServeHTTP(w, r.WithContext(ctx))
	})
}

func ClaimsFromContext(ctx context.Context) (Claims, bool) {
	claims, ok := ctx.Value(contextKey{}).(Claims)
	return claims, ok
}

func writeJSONError(w http.ResponseWriter, status int, code, message string) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(map[string]any{
		"estado":     "permiso_denegado",
		"error_code": code,
		"message":    message,
		"error": map[string]string{
			"code":    code,
			"message": message,
		},
	})
}
