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
	"github.com/DavidVelasquez77/robotin-basedatos/internal/mcpserver"
	"github.com/jackc/pgx/v5/pgxpool"
)

func main() {
	cfg, err := config.Load()
	if err != nil {
		log.Fatalf("error de configuración: %v", err)
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	poolCfg, err := pgxpool.ParseConfig(cfg.FarmaceuticoDSN)
	if err != nil {
		log.Fatal("error de configuración: DSN de farmaceutico inválido")
	}
	poolCfg.MaxConns = 10
	poolCfg.MinConns = 1

	pool, err := pgxpool.NewWithConfig(ctx, poolCfg)
	if err != nil {
		log.Fatal("no se pudo inicializar el pool de PostgreSQL para farmaceutico")
	}
	defer pool.Close()

	pingCtx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	if err := pool.Ping(pingCtx); err != nil {
		log.Fatal("no se pudo conectar con PostgreSQL de Farmacia (verifique que el servicio esté activo)")
	}

	// En #7 este endpoint mínimo solo habilita el pool y rol farmaceutico (para Gahel #9).
	// En #8 se ampliará a los tres pools (cliente, farmaceutico, gerente).
	validator := auth.NewValidator(
		cfg.JWTSecret,
		cfg.JWTIssuer,
		cfg.AllowedOrigins,
		cfg.RequireOrigin,
		[]string{"farmaceutico"},
	)

	srv := mcpserver.New(
		pool,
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
		log.Printf("Base de datos MCP (issue #7 mínimo) escuchando en %s/mcp", cfg.ListenAddr)
		if err := httpServer.ListenAndServe(); err != nil && err != http.ErrServerClosed {
			log.Fatalf("error del servidor HTTP: %v", err)
		}
	}()

	<-ctx.Done()
	shutdownCtx, shutdownCancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer shutdownCancel()
	_ = httpServer.Shutdown(shutdownCtx)
}
