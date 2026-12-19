package main

import (
	"context"
	"log"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/DavidVelasquez77/robotin-basedatos/internal/auth"
	"github.com/DavidVelasquez77/robotin-basedatos/internal/config"
	"github.com/DavidVelasquez77/robotin-basedatos/internal/dbpool"
	"github.com/DavidVelasquez77/robotin-basedatos/internal/mcpserver"
)

func main() {
	cfg, err := config.Load()
	if err != nil {
		log.Fatalf("error de configuración: %v", err)
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	pools, err := dbpool.Open(ctx, cfg.ClienteDSN, cfg.FarmaceuticoDSN, cfg.GerenteDSN)
	if err != nil {
		log.Fatalf("error de conexión a PostgreSQL: %v", err)
	}
	defer pools.Close()

	validator := auth.NewValidator(
		cfg.JWTSecret,
		cfg.JWTIssuer,
		cfg.AllowedOrigins,
		cfg.RequireOrigin,
		[]string{"cliente", "farmaceutico", "gerente"},
	)

	srv := mcpserver.New(
		pools,
		time.Duration(cfg.QueryTimeoutMS)*time.Millisecond,
		cfg.DefaultLimit,
		cfg.MaxRows,
		validator,
	)

	httpServer := &http.Server{
		Addr:              cfg.ListenAddr,
		Handler:           srv.Handler(),
		ReadHeaderTimeout: 10 * time.Second,
	}

	go func() {
		log.Printf("Base de datos MCP (3 pools: cliente, farmaceutico, gerente) escuchando en %s/mcp", cfg.ListenAddr)
		if err := httpServer.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			log.Fatalf("error del servidor HTTP: %v", err)
		}
	}()

	<-ctx.Done()
	shutdownCtx, shutdownCancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer shutdownCancel()
	_ = httpServer.Shutdown(shutdownCtx)
}
