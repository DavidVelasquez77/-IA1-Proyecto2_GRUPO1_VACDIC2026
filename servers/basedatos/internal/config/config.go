package config

import (
	"errors"
	"fmt"
	"os"
	"strconv"
	"strings"
)

type Config struct {
	ListenAddr      string
	ClienteDSN      string
	FarmaceuticoDSN string
	GerenteDSN      string
	JWTSecret       string
	JWTIssuer       string
	AllowedOrigins  []string
	RequireOrigin   bool
	QueryTimeoutMS  int
	MaxRows         int
	DefaultLimit    int
}

func Load() (Config, error) {
	port := envOrDefault("PORT", "8004")
	listenAddr := envOrDefault("LISTEN_ADDR", ":"+port)

	clienteDSN := strings.TrimSpace(os.Getenv("FARMACIA_CLIENTE_DATABASE_URL"))
	if clienteDSN == "" {
		return Config{}, errors.New("falta variable de entorno requerida: FARMACIA_CLIENTE_DATABASE_URL")
	}
	farmaceuticoDSN := strings.TrimSpace(os.Getenv("FARMACIA_FARMACEUTICO_DATABASE_URL"))
	if farmaceuticoDSN == "" {
		return Config{}, errors.New("falta variable de entorno requerida: FARMACIA_FARMACEUTICO_DATABASE_URL")
	}
	gerenteDSN := strings.TrimSpace(os.Getenv("FARMACIA_GERENTE_DATABASE_URL"))
	if gerenteDSN == "" {
		return Config{}, errors.New("falta variable de entorno requerida: FARMACIA_GERENTE_DATABASE_URL")
	}

	jwtSecret := strings.TrimSpace(os.Getenv("ROBOTIN_JWT_SECRET"))
	if jwtSecret == "" {
		return Config{}, errors.New("falta variable de entorno requerida: ROBOTIN_JWT_SECRET")
	}
	if len(jwtSecret) < 16 {
		return Config{}, errors.New("ROBOTIN_JWT_SECRET debe tener al menos 16 caracteres")
	}

	jwtIssuer := envOrDefault("ROBOTIN_JWT_ISSUER", "robotin")
	allowedOrigins := parseCSV(os.Getenv("ALLOWED_ORIGINS"))
	requireOrigin := strings.EqualFold(strings.TrimSpace(os.Getenv("REQUIRE_ORIGIN")), "true")

	timeoutMS, err := envInt("DB_QUERY_TIMEOUT_MS", 5000)
	if err != nil || timeoutMS < 100 || timeoutMS > 60000 {
		return Config{}, fmt.Errorf("DB_QUERY_TIMEOUT_MS inválido (rango permitido 100..60000)")
	}
	maxRows, err := envInt("DB_MAX_ROWS", 500)
	if err != nil || maxRows < 1 || maxRows > 5000 {
		return Config{}, fmt.Errorf("DB_MAX_ROWS inválido (rango permitido 1..5000)")
	}
	defaultLimit, err := envInt("DB_DEFAULT_LIMIT", 100)
	if err != nil || defaultLimit < 1 || defaultLimit > maxRows {
		return Config{}, fmt.Errorf("DB_DEFAULT_LIMIT inválido (rango permitido 1..DB_MAX_ROWS)")
	}

	return Config{
		ListenAddr:      listenAddr,
		ClienteDSN:      clienteDSN,
		FarmaceuticoDSN: farmaceuticoDSN,
		GerenteDSN:      gerenteDSN,
		JWTSecret:       jwtSecret,
		JWTIssuer:       jwtIssuer,
		AllowedOrigins:  allowedOrigins,
		RequireOrigin:   requireOrigin,
		QueryTimeoutMS:  timeoutMS,
		MaxRows:         maxRows,
		DefaultLimit:    defaultLimit,
	}, nil
}

func envOrDefault(key, fallback string) string {
	val := strings.TrimSpace(os.Getenv(key))
	if val == "" {
		return fallback
	}
	return val
}

func envInt(key string, fallback int) (int, error) {
	val := strings.TrimSpace(os.Getenv(key))
	if val == "" {
		return fallback, nil
	}
	return strconv.Atoi(val)
}

func parseCSV(raw string) []string {
	parts := strings.Split(raw, ",")
	out := make([]string, 0, len(parts))
	for _, p := range parts {
		trimmed := strings.TrimSpace(p)
		if trimmed != "" {
			out = append(out, strings.TrimRight(trimmed, "/"))
		}
	}
	return out
}
