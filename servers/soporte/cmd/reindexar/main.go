// CLI para reconstruir de forma atómica el índice vectorial de Soporte sobre una carpeta autorizada.
package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"log"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	"github.com/DavidVelasquez77/robotin-soporte/internal/embedder"
	"github.com/DavidVelasquez77/robotin-soporte/internal/rag"
)

func main() {
	ruta := flag.String("ruta", "", "Carpeta autorizada dentro de SOPORTE_ALLOWED_ROOT (default SOPORTE_DOCS_DIR)")
	docsDir := flag.String("docs-dir", envDefault("SOPORTE_DOCS_DIR", "testdata"), "Carpeta de documentos por defecto")
	allowedRoot := flag.String("allowed-root", envDefault("SOPORTE_ALLOWED_ROOT", ""), "Raíz autorizada (SOPORTE_ALLOWED_ROOT)")
	indexDir := flag.String("index-dir", envDefault("SOPORTE_INDEX_DIR", filepath.Join(os.TempDir(), "robotin-soporte-index")), "Directorio del índice")
	provider := flag.String("embedder", envDefault("SOPORTE_EMBEDDER_PROVIDER", "ollama"), "Proveedor de embeddings (ollama | local-hash)")
	ollamaURL := flag.String("ollama-url", envDefault("OLLAMA_BASE_URL", "http://127.0.0.1:11434"), "URL base de Ollama")
	model := flag.String("model", envDefault("OLLAMA_EMBED_MODEL", "nomic-embed-text"), "Modelo de embeddings")
	threshold := flag.Float64("threshold", envFloat("SOPORTE_SIMILARITY_THRESHOLD", 0.55), "Umbral de similitud")
	maxChunk := flag.Int("max-chunk", envInt("SOPORTE_MAX_CHUNK_CHARS", 800), "Tamaño máximo de fragmento")
	flag.Parse()

	root := strings.TrimSpace(*allowedRoot)
	if root == "" {
		root = *docsDir
	}

	var emb embedder.Embedder
	if strings.EqualFold(*provider, "local-hash") {
		emb = embedder.NewLocalHashEmbedder()
	} else {
		emb = embedder.NewOllamaEmbedder(*ollamaURL, *model, 15*time.Second)
	}

	ctx, cancel := context.WithTimeout(context.Background(), 2*time.Minute)
	defer cancel()

	mgr, err := rag.NewManager(ctx, *docsDir, root, *indexDir, emb, *threshold, *maxChunk)
	if err != nil {
		log.Fatalf("no se pudo abrir gestor RAG: %v", err)
	}

	out, err := mgr.Reindex(ctx, *ruta)
	if err != nil {
		log.Fatalf("reindexación fallida (índice previo conservado): %v", err)
	}

	encoded, _ := json.MarshalIndent(out, "", "  ")
	fmt.Println(string(encoded))
}

func envDefault(key, fallback string) string {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v
	}
	return fallback
}

func envFloat(key string, fallback float64) float64 {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		if f, err := strconv.ParseFloat(v, 64); err == nil {
			return f
		}
	}
	return fallback
}

func envInt(key string, fallback int) int {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		if n, err := strconv.Atoi(v); err == nil {
			return n
		}
	}
	return fallback
}
