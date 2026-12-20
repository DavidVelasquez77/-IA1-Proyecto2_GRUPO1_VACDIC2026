package main

import (
	"context"
	"log"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/DavidVelasquez77/robotin-soporte/internal/auth"
	"github.com/DavidVelasquez77/robotin-soporte/internal/config"
	"github.com/DavidVelasquez77/robotin-soporte/internal/embedder"
	"github.com/DavidVelasquez77/robotin-soporte/internal/mcpserver"
	"github.com/DavidVelasquez77/robotin-soporte/internal/rag"
)

func main() {
	cfg, err := config.Load()
	if err != nil {
		log.Fatalf("error de configuración en Soporte: %v", err)
	}

	var emb embedder.Embedder
	if cfg.EmbedderProvider == "local-hash" {
		emb = embedder.NewLocalHashEmbedder()
	} else {
		emb = embedder.NewOllamaEmbedder(
			cfg.OllamaBaseURL,
			cfg.OllamaEmbedModel,
			time.Duration(cfg.OllamaTimeoutMS)*time.Millisecond,
		)
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	initCtx, cancelInit := context.WithTimeout(ctx, 2*time.Minute)
	mgr, err := rag.NewManager(
		initCtx,
		cfg.DocsDir,
		cfg.AllowedRoot,
		cfg.IndexDir,
		emb,
		cfg.SimilarityThreshold,
		cfg.MaxChunkChars,
	)
	cancelInit()
	if err != nil {
		log.Fatalf("no se pudo inicializar el índice RAG de Soporte: %v", err)
	}

	validator := auth.NewValidator(
		cfg.JWTSecret,
		cfg.JWTIssuer,
		cfg.AllowedOrigins,
		cfg.RequireOrigin,
		[]string{"cliente", "farmaceutico", "gerente"},
	)

	srv := mcpserver.New(mgr, validator, cfg.WebSearchMode)
	httpServer := &http.Server{
		Addr:              cfg.ListenAddr,
		Handler:           srv.Handler(),
		ReadHeaderTimeout: 10 * time.Second,
	}

	go func() {
		log.Printf("Soporte MCP escuchando en http://%s/mcp (embedder=%s)", cfg.ListenAddr, emb.ModelName())
		if err := httpServer.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			log.Fatalf("error del servidor HTTP: %v", err)
		}
	}()

	<-ctx.Done()
	shutdownCtx, shutdownCancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer shutdownCancel()
	_ = httpServer.Shutdown(shutdownCtx)
}
