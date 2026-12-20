package dbpool

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

// Manager mantiene exactamente tres pools de solo lectura por rol MCP.
// El usuario robotin_auth queda estrictamente fuera de este servidor.
type Manager struct {
	pools map[string]*pgxpool.Pool
}

// NewFromPools crea un Manager a partir de pools ya inicializados (útil para pruebas).
func NewFromPools(cliente, farmaceutico, gerente *pgxpool.Pool) (*Manager, error) {
	if cliente == nil || farmaceutico == nil || gerente == nil {
		return nil, errors.New("se requieren los tres pools de rol (cliente, farmaceutico, gerente)")
	}
	return &Manager{
		pools: map[string]*pgxpool.Pool{
			"cliente":      cliente,
			"farmaceutico": farmaceutico,
			"gerente":      gerente,
		},
	}, nil
}

// Open inicializa y verifica la conectividad de los tres pools sin exponer DSNs en errores.
func Open(ctx context.Context, clienteDSN, farmaceuticoDSN, gerenteDSN string) (*Manager, error) {
	specs := []struct {
		rol string
		dsn string
	}{
		{"cliente", clienteDSN},
		{"farmaceutico", farmaceuticoDSN},
		{"gerente", gerenteDSN},
	}

	pools := make(map[string]*pgxpool.Pool, len(specs))
	cleanup := func() {
		for _, p := range pools {
			p.Close()
		}
	}

	for _, sp := range specs {
		poolCfg, err := pgxpool.ParseConfig(sp.dsn)
		if err != nil {
			cleanup()
			return nil, fmt.Errorf("DSN inválido para el rol %s", sp.rol)
		}
		poolCfg.MaxConns = 10
		poolCfg.MinConns = 1

		pool, err := pgxpool.NewWithConfig(ctx, poolCfg)
		if err != nil {
			cleanup()
			return nil, fmt.Errorf("no se pudo inicializar el pool para el rol %s", sp.rol)
		}

		pingCtx, cancel := context.WithTimeout(ctx, 5*time.Second)
		err = pool.Ping(pingCtx)
		cancel()
		if err != nil {
			pool.Close()
			cleanup()
			return nil, fmt.Errorf("no se pudo conectar con PostgreSQL para el rol %s", sp.rol)
		}

		pools[sp.rol] = pool
	}

	return &Manager{pools: pools}, nil
}

// ForRole devuelve el pool correspondiente al rol verificado en el JWT.
func (m *Manager) ForRole(rol string) (*pgxpool.Pool, error) {
	pool, ok := m.pools[rol]
	if !ok || pool == nil {
		return nil, errors.New("rol sin pool autorizado en Base de datos")
	}
	return pool, nil
}

// Close cierra ordenadamente los tres pools.
func (m *Manager) Close() {
	for _, p := range m.pools {
		if p != nil {
			p.Close()
		}
	}
}
