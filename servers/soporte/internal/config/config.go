package config

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"
)

type Config struct {
	Host                string
	Port                string
	ListenAddr          string
	JWTSecret           string
	JWTIssuer           string
	AllowedOrigins      []string
	RequireOrigin       bool
	DocsDir             string
	AllowedRoot         string
	IndexDir            string
	EmbedderProvider    string
	OllamaBaseURL       string
	OllamaEmbedModel    string
	OllamaTimeoutMS     int
	SimilarityThreshold float64
	MaxChunkChars       int
	WebSearchMode       string
}

func Load() (Config, error) {
	host := envOrDefault("SOPORTE_HOST", "0.0.0.0")
	port := envOrDefault("SOPORTE_PORT", "8002")
	listenAddr := envOrDefault("LISTEN_ADDR", host+":"+port)
	if strings.TrimSpace(os.Getenv("LISTEN_ADDR")) == "" && host == "0.0.0.0" {
		listenAddr = ":" + port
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

	docsDir := envOrDefault("SOPORTE_DOCS_DIR", "testdata")
	allowedRoot := envOrDefault("SOPORTE_ALLOWED_ROOT", docsDir)
	indexDir := envOrDefault("SOPORTE_INDEX_DIR", filepath.Join(os.TempDir(), "robotin-soporte-index"))

	provider := strings.ToLower(envOrDefault("SOPORTE_EMBEDDER_PROVIDER", "ollama"))
	if provider != "ollama" && provider != "local-hash" {
		return Config{}, fmt.Errorf("SOPORTE_EMBEDDER_PROVIDER inválido (%q): usar 'ollama' o 'local-hash'", provider)
	}

	ollamaURL := strings.TrimRight(envOrDefault("OLLAMA_BASE_URL", "http://host.docker.internal:11434"), "/")
	ollamaModel := firstNonEmpty(
		os.Getenv("OLLAMA_EMBED_MODEL"),
		os.Getenv("SOPORTE_EMBEDDING_MODEL"),
		"nomic-embed-text",
	)

	ollamaTimeoutMS, err := envInt("OLLAMA_TIMEOUT_MS", 15000)
	if err != nil || ollamaTimeoutMS < 500 || ollamaTimeoutMS > 120000 {
		return Config{}, errors.New("OLLAMA_TIMEOUT_MS inválido (rango permitido 500..120000)")
	}

	threshold, err := envFloat("SOPORTE_SIMILARITY_THRESHOLD", 0.55)
	if err != nil || threshold < 0.0 || threshold > 1.0 {
		return Config{}, errors.New("SOPORTE_SIMILARITY_THRESHOLD inválido (rango permitido 0.0..1.0)")
	}

	maxChunk, err := envIntAlias([]string{"SOPORTE_MAX_CHUNK_CHARS", "SOPORTE_CHUNK_SIZE"}, 800)
	if err != nil || maxChunk < 100 || maxChunk > 4000 {
		return Config{}, errors.New("SOPORTE_MAX_CHUNK_CHARS inválido (rango permitido 100..4000)")
	}

	webSearchMode := strings.ToLower(envOrDefault("SOPORTE_WEB_SEARCH_MODE", "offline"))

	return Config{
		Host:                host,
		Port:                port,
		ListenAddr:          listenAddr,
		JWTSecret:           jwtSecret,
		JWTIssuer:           jwtIssuer,
		AllowedOrigins:      allowedOrigins,
		RequireOrigin:       requireOrigin,
		DocsDir:             docsDir,
		AllowedRoot:         allowedRoot,
		IndexDir:            indexDir,
		EmbedderProvider:    provider,
		OllamaBaseURL:       ollamaURL,
		OllamaEmbedModel:    ollamaModel,
		OllamaTimeoutMS:     ollamaTimeoutMS,
		SimilarityThreshold: threshold,
		MaxChunkChars:       maxChunk,
		WebSearchMode:       webSearchMode,
	}, nil
}

func envOrDefault(key, fallback string) string {
	val := strings.TrimSpace(os.Getenv(key))
	if val == "" {
		return fallback
	}
	return val
}

func firstNonEmpty(vals ...string) string {
	for _, v := range vals {
		if trimmed := strings.TrimSpace(v); trimmed != "" {
			return trimmed
		}
	}
	return ""
}

func envInt(key string, fallback int) (int, error) {
	val := strings.TrimSpace(os.Getenv(key))
	if val == "" {
		return fallback, nil
	}
	return strconv.Atoi(val)
}

func envIntAlias(keys []string, fallback int) (int, error) {
	for _, key := range keys {
		val := strings.TrimSpace(os.Getenv(key))
		if val != "" {
			return strconv.Atoi(val)
		}
	}
	return fallback, nil
}

func envFloat(key string, fallback float64) (float64, error) {
	val := strings.TrimSpace(os.Getenv(key))
	if val == "" {
		return fallback, nil
	}
	return strconv.ParseFloat(val, 64)
}

func parseCSV(raw string) []string {
	parts := strings.Split(raw, ",")
	out := make([]string, 0, len(parts))
	for _, p := range parts {
		trimmed := strings.TrimRight(strings.TrimSpace(p), "/")
		if trimmed != "" {
			out = append(out, trimmed)
		}
	}
	return out
}
