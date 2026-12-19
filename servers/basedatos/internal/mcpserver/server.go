package mcpserver

import (
	"context"
	"errors"
	"fmt"
	"math"
	"net/http"
	"strconv"
	"time"

	"github.com/DavidVelasquez77/robotin-basedatos/internal/auth"
	"github.com/DavidVelasquez77/robotin-basedatos/internal/sqlguard"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgtype"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/modelcontextprotocol/go-sdk/mcp"
)

type QueryInput struct {
	SQL    string `json:"sql" jsonschema:"Sentencia SELECT única de solo lectura sobre vistas autorizadas"`
	Limite *int   `json:"limite,omitempty" jsonschema:"Máximo de filas a devolver (1..500; por defecto 100)"`
}

type QueryOutput struct {
	Columnas      []string `json:"columnas"`
	Filas         [][]any  `json:"filas"`
	TotalFilas    int      `json:"total_filas"`
	LimiteAplicado int     `json:"limite_aplicado"`
	Truncado      bool     `json:"truncado"`
	SQLEjecutado  string   `json:"sql_ejecutado"`
}

type Server struct {
	pool           *pgxpool.Pool
	queryTimeout   time.Duration
	defaultLimit   int
	maxRows        int
	mcpServer      *mcp.Server
	httpHandler    http.Handler
}

func New(pool *pgxpool.Pool, queryTimeout time.Duration, defaultLimit, maxRows int, validator *auth.Validator) *Server {
	s := &Server{
		pool:         pool,
		queryTimeout: queryTimeout,
		defaultLimit: defaultLimit,
		maxRows:      maxRows,
	}

	impl := &mcp.Implementation{
		Name:    "robotin-base-datos-minimo",
		Version: "0.1.0",
	}
	ms := mcp.NewServer(impl, nil)
	mcp.AddTool(ms, &mcp.Tool{
		Name:        "consultar",
		Description: "Ejecuta una única sentencia SELECT en transacción de solo lectura bajo el rol del token (en #7: farmacia.vw_inventario_vigente para rol farmaceutico).",
	}, s.handleConsultar)

	s.mcpServer = ms

	streamHandler := mcp.NewStreamableHTTPHandler(func(_ *http.Request) *mcp.Server {
		return s.mcpServer
	}, &mcp.StreamableHTTPOptions{
		SessionTimeout: 15 * time.Minute,
	})

	s.httpHandler = validator.Middleware(streamHandler)
	return s
}

// Handler returns the HTTP mux exposing /healthz and authenticated /mcp.
func (s *Server) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/json; charset=utf-8")
		_, _ = w.Write([]byte(`{"status":"ok","service":"base-datos-mcp","scope":"issue-7-inventario-minimo"}`))
	})
	mux.Handle("/mcp", s.httpHandler)
	return mux
}

func (s *Server) handleConsultar(ctx context.Context, _ *mcp.CallToolRequest, in QueryInput) (*mcp.CallToolResult, QueryOutput, error) {
	claims, ok := auth.ClaimsFromContext(ctx)
	if !ok || claims.Rol != "farmaceutico" {
		return nil, QueryOutput{}, errors.New("rol no autorizado para esta instancia mínima de inventario")
	}

	validated, err := sqlguard.ValidateReadOnlySelect(in.SQL, in.Limite, s.defaultLimit, s.maxRows)
	if err != nil {
		return nil, QueryOutput{}, fmt.Errorf("consulta inválida: %w", err)
	}

	qCtx, cancel := context.WithTimeout(ctx, s.queryTimeout+time.Second)
	defer cancel()

	tx, err := s.pool.BeginTx(qCtx, pgx.TxOptions{
		AccessMode: pgx.ReadOnly,
	})
	if err != nil {
		return nil, QueryOutput{}, sanitizeDBError(err)
	}
	defer func() {
		_ = tx.Rollback(context.Background())
	}()

	timeoutArg := fmt.Sprintf("SET LOCAL statement_timeout = '%dms'", s.queryTimeout.Milliseconds())
	if _, err := tx.Exec(qCtx, timeoutArg); err != nil {
		return nil, QueryOutput{}, sanitizeDBError(err)
	}

	rows, err := tx.Query(qCtx, validated.WrappedSQL)
	if err != nil {
		return nil, QueryOutput{}, sanitizeDBError(err)
	}
	defer rows.Close()

	descs := rows.FieldDescriptions()
	columns := make([]string, len(descs))
	for i, d := range descs {
		columns[i] = string(d.Name)
	}

	resultRows := make([][]any, 0)
	truncated := false
	for rows.Next() {
		if len(resultRows) >= validated.LimitApplied {
			truncated = true
			break
		}
		vals, err := rows.Values()
		if err != nil {
			return nil, QueryOutput{}, sanitizeDBError(err)
		}
		normalized := make([]any, len(vals))
		for i, v := range vals {
			normalized[i] = normalizePGValue(v, descs[i].DataTypeOID)
		}
		resultRows = append(resultRows, normalized)
	}
	if err := rows.Err(); err != nil {
		return nil, QueryOutput{}, sanitizeDBError(err)
	}

	out := QueryOutput{
		Columnas:       columns,
		Filas:          resultRows,
		TotalFilas:     len(resultRows),
		LimiteAplicado: validated.LimitApplied,
		Truncado:       truncated,
		SQLEjecutado:   validated.DisplaySQL,
	}
	return nil, out, nil
}

func normalizePGValue(v any, oid uint32) any {
	if v == nil {
		return nil
	}
	switch t := v.(type) {
	case time.Time:
		if oid == pgtype.DateOID {
			return t.Format("2006-01-02")
		}
		return t.Format(time.RFC3339)
	case pgtype.Date:
		if !t.Valid {
			return nil
		}
		return t.Time.Format("2006-01-02")
	case pgtype.Numeric:
		if !t.Valid {
			return nil
		}
		f, err := t.Float64Value()
		if err != nil || !f.Valid || math.IsNaN(f.Float64) || math.IsInf(f.Float64, 0) {
			raw, _ := t.Value()
			if s, ok := raw.(string); ok {
				return s
			}
			return fmt.Sprint(raw)
		}
		return f.Float64
	case []byte:
		return string(t)
	case fmt.Stringer:
		// Guard against custom driver types that aren't clean JSON scalars.
		if _, isErr := t.(error); !isErr && oid == pgtype.DateOID {
			return t.String()
		}
		return v
	default:
		return v
	}
}

func sanitizeDBError(err error) error {
	if errors.Is(err, context.DeadlineExceeded) {
		return errors.New("la consulta excedió el tiempo máximo permitido")
	}
	var pgErr *pgconn.PgError
	if errors.As(err, &pgErr) {
		switch pgErr.Code {
		case "42501":
			return errors.New("permiso denegado por PostgreSQL para la relación solicitada bajo el rol farmaceutico")
		case "42P01":
			return errors.New("la vista o relación solicitada no existe o no está disponible para este rol")
		case "42703":
			return errors.New("columna no encontrada en la vista consultada")
		case "57014":
			return errors.New("la consulta excedió el tiempo máximo permitido")
		case "25006":
			return errors.New("operación de escritura rechazada en transacción de solo lectura")
		default:
			if pgErr.Code != "" {
				return fmt.Errorf("error de consulta en PostgreSQL (código %s)", pgErr.Code)
			}
		}
	}
	// Never return raw driver/network errors that might contain DSN, host, or credentials.
	return errors.New("error interno al ejecutar la consulta en Base de datos")
}

// ParseLimit is unused externally but helpful for tests/CLI helpers.
func ParseLimit(s string) (*int, error) {
	n, err := strconv.Atoi(s)
	if err != nil {
		return nil, err
	}
	return &n, nil
}
