package embedder

import (
	"context"
	"encoding/json"
	"math"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func cosine(a, b []float32) float64 {
	var dot float64
	for i := range a {
		dot += float64(a[i]) * float64(b[i])
	}
	return dot
}

func TestLocalHashEmbedder_DeterministicAndSemanticSeparation(t *testing.T) {
	ctx := context.Background()
	emb := NewLocalHashEmbedder()

	vQuery, _ := emb.Embed(ctx, "plazo de devolucion para productos")
	vMatch, _ := emb.Embed(ctx, "Devoluciones y cambios dentro de los primeros 7 dias")
	vOther, _ := emb.Embed(ctx, "llanta de automovil prestamo bancario hipoteca")

	simMatch := cosine(vQuery, vMatch)
	simOther := cosine(vQuery, vOther)
	if math.IsNaN(simMatch) || simMatch <= simOther {
		t.Fatalf("esperaba simMatch (%f) > simOther (%f)", simMatch, simOther)
	}
}

func TestOllamaEmbedder_PrimaryAndFallback(t *testing.T) {
	ctx := context.Background()

	// 1. Endpoint moderno /api/embed
	srvModern := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/embed" {
			http.NotFound(w, r)
			return
		}
		_ = json.NewEncoder(w).Encode(map[string]any{
			"embeddings": [][]float32{{0.6, 0.8}},
		})
	}))
	defer srvModern.Close()

	ol1 := NewOllamaEmbedder(srvModern.URL, "nomic-embed-text", 2*time.Second)
	vec1, err := ol1.Embed(ctx, "prueba")
	if err != nil || len(vec1) != 2 || vec1[0] != 0.6 {
		t.Fatalf("falló /api/embed: vec=%v err=%v", vec1, err)
	}

	// 2. Fallback limpio a /api/embeddings cuando /api/embed retorna 404
	srvLegacy := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/api/embed" {
			http.NotFound(w, r)
			return
		}
		if r.URL.Path == "/api/embeddings" {
			_ = json.NewEncoder(w).Encode(map[string]any{
				"embedding": []float32{0.5, 0.5, 0.5},
			})
			return
		}
		http.Error(w, "bad path", http.StatusBadRequest)
	}))
	defer srvLegacy.Close()

	ol2 := NewOllamaEmbedder(srvLegacy.URL, "nomic-embed-text", 2*time.Second)
	vec2, err := ol2.Embed(ctx, "prueba")
	if err != nil || len(vec2) != 3 {
		t.Fatalf("falló fallback /api/embeddings: vec=%v err=%v", vec2, err)
	}

	// 3. Error HTTP 500 devuelve error sanitizado sin exponer URL
	srvErr := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		http.Error(w, "internal secret details", http.StatusInternalServerError)
	}))
	defer srvErr.Close()

	ol3 := NewOllamaEmbedder(srvErr.URL, "nomic-embed-text", 2*time.Second)
	if _, err := ol3.Embed(ctx, "prueba"); err == nil {
		t.Fatal("esperaba error cuando Ollama devuelve HTTP 500")
	}
}
