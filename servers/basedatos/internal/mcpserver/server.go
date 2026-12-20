package mcpserver

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/DavidVelasquez77/robotin-basedatos/internal/auth"
	"github.com/DavidVelasquez77/robotin-basedatos/internal/dbpool"
	"github.com/DavidVelasquez77/robotin-basedatos/internal/sqlguard"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgtype"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/modelcontextprotocol/go-sdk/mcp"
)

type EmptyInput struct{}

type ViewInfo struct {
	Nombre      string `json:"nombre"`
	Descripcion string `json:"descripcion"`
}

type ListViewsOutput struct {
	Rol    string     `json:"rol"`
	Vistas []ViewInfo `json:"vistas"`
}

type DescribeViewInput struct {
	Nombre string `json:"nombre" jsonschema:"Nombre de la vista visible (ej. farmacia.vw_catalogo_publico o vw_catalogo_publico)"`
}

type ColumnInfo struct {
	Nombre   string `json:"nombre"`
	Tipo     string `json:"tipo"`
	Nullable bool   `json:"nullable"`
}

type DescribeViewOutput struct {
	Vista       string       `json:"vista"`
	Descripcion string       `json:"descripcion"`
	Columnas    []ColumnInfo `json:"columnas"`
	EjemploSQL  string       `json:"ejemplo_sql,omitempty"`
}

type QueryInput struct {
	SQL    string `json:"sql" jsonschema:"Sentencia SELECT única de solo lectura sobre vistas autorizadas"`
	Limite *int   `json:"limite,omitempty" jsonschema:"Máximo de filas a devolver (1..500; por defecto 100)"`
}

type QueryOutput struct {
	Columnas       []string `json:"columnas"`
	Filas          [][]any  `json:"filas"`
	TotalFilas     int      `json:"total_filas"`
	LimiteAplicado int      `json:"limite_aplicado"`
	Truncado       bool     `json:"truncado"`
	SQLEjecutado   string   `json:"sql_ejecutado"`
}

type ExplainInput struct {
	SQL string `json:"sql" jsonschema:"Sentencia SELECT de lectura para analizar con EXPLAIN (sin ANALYZE)"`
}

type ExplainOutput struct {
	SQLAnalizado string   `json:"sql_analizado"`
	Plan         []string `json:"plan"`
}

type Server struct {
	pools          *dbpool.Manager
	queryTimeout   time.Duration
	defaultLimit   int
	maxRows        int
	standardServer *mcp.Server
	managerServer  *mcp.Server
	httpHandler    http.Handler
}

func New(pools *dbpool.Manager, queryTimeout time.Duration, defaultLimit, maxRows int, validator *auth.Validator) *Server {
	s := &Server{
		pools:        pools,
		queryTimeout: queryTimeout,
		defaultLimit: defaultLimit,
		maxRows:      maxRows,
	}

	s.standardServer = s.buildMCPServer(false)
	s.managerServer = s.buildMCPServer(true)

	streamHandler := mcp.NewStreamableHTTPHandler(func(r *http.Request) *mcp.Server {
		claims, ok := auth.ClaimsFromContext(r.Context())
		if !ok {
			return nil
		}
		if claims.Rol == "gerente" {
			return s.managerServer
		}
		return s.standardServer
	}, &mcp.StreamableHTTPOptions{
		SessionTimeout: 15 * time.Minute,
	})

	s.httpHandler = validator.Middleware(streamHandler)
	return s
}

func (s *Server) buildMCPServer(includeExplain bool) *mcp.Server {
	impl := &mcp.Implementation{
		Name:    "robotin-base-datos",
		Version: "1.0.0",
	}
	ms := mcp.NewServer(impl, nil)

	mcp.AddTool(ms, &mcp.Tool{
		Name:        "listar_vistas",
		Description: "Lista las vistas del esquema farmacia que el usuario PostgreSQL del rol autenticado puede leer.",
	}, s.handleListarVistas)

	mcp.AddTool(ms, &mcp.Tool{
		Name:        "describir_vista",
		Description: "Devuelve columnas, tipos, nulabilidad y descripción de una vista visible para el rol autenticado.",
	}, s.handleDescribirVista)

	mcp.AddTool(ms, &mcp.Tool{
		Name:        "consultar",
		Description: "Ejecuta una única sentencia SELECT en transacción de solo lectura bajo el rol del token y devuelve columnas, filas, total, truncado y SQL ejecutado.",
	}, s.handleConsultar)

	if includeExplain {
		mcp.AddTool(ms, &mcp.Tool{
			Name:        "explicar_consulta",
			Description: "Devuelve el plan de ejecución de una consulta SELECT con EXPLAIN sin ANALYZE (exclusivo de gerente).",
		}, s.handleExplicarConsulta)
	}

	ms.AddResource(&mcp.Resource{
		URI:         "bd://vistas",
		Name:        "vistas_autorizadas",
		Description: "Catálogo de vistas autorizadas para el rol autenticado.",
		MIMEType:    "application/json",
	}, s.handleResourceVistas)

	ms.AddResourceTemplate(&mcp.ResourceTemplate{
		URITemplate: "bd://vistas/{nombre}",
		Name:        "detalle_vista",
		Description: "Columnas, tipos y ejemplo SELECT de una vista visible para el rol autenticado.",
		MIMEType:    "application/json",
	}, s.handleResourceVistaDetalle)

	ms.AddPrompt(&mcp.Prompt{
		Name:        "pregunta_a_sql",
		Description: "Guía para inspeccionar vistas autorizadas antes de construir y ejecutar una consulta SELECT.",
		Arguments: []*mcp.PromptArgument{
			{
				Name:        "pregunta",
				Description: "Pregunta de negocio o consulta que se desea responder con SQL de solo lectura.",
				Required:    true,
			},
		},
	}, s.handlePromptPreguntaASQL)

	return ms
}

// Handler returns the HTTP mux exposing /healthz and authenticated /mcp.
func (s *Server) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/json; charset=utf-8")
		_, _ = w.Write([]byte(`{"status":"ok","service":"base-datos-mcp","version":"1.0.0"}`))
	})
	mux.Handle("/mcp", s.httpHandler)
	return mux
}

func (s *Server) poolAndClaims(ctx context.Context) (*pgxpool.Pool, auth.Claims, error) {
	claims, ok := auth.ClaimsFromContext(ctx)
	if !ok {
		return nil, auth.Claims{}, errors.New("sesión sin identidad verificada")
	}
	pool, err := s.pools.ForRole(claims.Rol)
	if err != nil {
		return nil, auth.Claims{}, err
	}
	return pool, claims, nil
}

func (s *Server) beginReadOnly(ctx context.Context, pool *pgxpool.Pool) (pgx.Tx, context.CancelFunc, error) {
	qCtx, cancel := context.WithTimeout(ctx, s.queryTimeout+time.Second)
	tx, err := pool.BeginTx(qCtx, pgx.TxOptions{AccessMode: pgx.ReadOnly})
	if err != nil {
		cancel()
		return nil, nil, sanitizeDBError(err, "")
	}
	timeoutArg := fmt.Sprintf("SET LOCAL statement_timeout = '%dms'", s.queryTimeout.Milliseconds())
	if _, err := tx.Exec(qCtx, timeoutArg); err != nil {
		_ = tx.Rollback(context.Background())
		cancel()
		return nil, nil, sanitizeDBError(err, "")
	}
	return tx, cancel, nil
}

func (s *Server) listVisibleViews(ctx context.Context, pool *pgxpool.Pool, rol string) ([]ViewInfo, error) {
	tx, cancel, err := s.beginReadOnly(ctx, pool)
	if err != nil {
		return nil, err
	}
	defer cancel()
	defer func() { _ = tx.Rollback(context.Background()) }()

	rows, err := tx.Query(ctx, `
		SELECT
			n.nspname || '.' || c.relname AS vista,
			COALESCE(obj_description(c.oid, 'pg_class'), '') AS descripcion
		FROM pg_catalog.pg_class c
		JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
		WHERE n.nspname = 'farmacia'
		  AND c.relkind IN ('v', 'm')
		  AND has_table_privilege(current_user, c.oid, 'SELECT')
		ORDER BY c.relname
	`)
	if err != nil {
		return nil, sanitizeDBError(err, rol)
	}
	defer rows.Close()

	vistas := make([]ViewInfo, 0)
	for rows.Next() {
		var v ViewInfo
		if err := rows.Scan(&v.Nombre, &v.Descripcion); err != nil {
			return nil, sanitizeDBError(err, rol)
		}
		vistas = append(vistas, v)
	}
	if err := rows.Err(); err != nil {
		return nil, sanitizeDBError(err, rol)
	}
	return vistas, nil
}

func (s *Server) describeVisibleView(ctx context.Context, pool *pgxpool.Pool, rol, rawName string) (DescribeViewOutput, error) {
	bareName, err := sqlguard.NormalizeViewName(rawName)
	if err != nil {
		return DescribeViewOutput{}, err
	}

	tx, cancel, err := s.beginReadOnly(ctx, pool)
	if err != nil {
		return DescribeViewOutput{}, err
	}
	defer cancel()
	defer func() { _ = tx.Rollback(context.Background()) }()

	var oid uint32
	var descripcion string
	err = tx.QueryRow(ctx, `
		SELECT
			c.oid,
			COALESCE(obj_description(c.oid, 'pg_class'), '')
		FROM pg_catalog.pg_class c
		JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace
		WHERE n.nspname = 'farmacia'
		  AND c.relname = $1
		  AND c.relkind IN ('v', 'm')
		  AND has_table_privilege(current_user, c.oid, 'SELECT')
	`, bareName).Scan(&oid, &descripcion)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return DescribeViewOutput{}, fmt.Errorf("la vista solicitada no existe o no está autorizada para el rol %s", rol)
		}
		return DescribeViewOutput{}, sanitizeDBError(err, rol)
	}

	rows, err := tx.Query(ctx, `
		SELECT
			a.attname AS nombre,
			pg_catalog.format_type(a.atttypid, a.atttypmod) AS tipo,
			NOT a.attnotnull AS nullable
		FROM pg_catalog.pg_attribute a
		WHERE a.attrelid = $1
		  AND a.attnum > 0
		  AND NOT a.attisdropped
		ORDER BY a.attnum
	`, oid)
	if err != nil {
		return DescribeViewOutput{}, sanitizeDBError(err, rol)
	}
	defer rows.Close()

	cols := make([]ColumnInfo, 0)
	colNames := make([]string, 0)
	for rows.Next() {
		var c ColumnInfo
		if err := rows.Scan(&c.Nombre, &c.Tipo, &c.Nullable); err != nil {
			return DescribeViewOutput{}, sanitizeDBError(err, rol)
		}
		cols = append(cols, c)
		colNames = append(colNames, c.Nombre)
	}
	if err := rows.Err(); err != nil {
		return DescribeViewOutput{}, sanitizeDBError(err, rol)
	}

	fullName := "farmacia." + bareName
	example := ""
	if len(colNames) > 0 {
		example = fmt.Sprintf("SELECT %s FROM %s LIMIT 20", strings.Join(colNames, ", "), fullName)
	}

	return DescribeViewOutput{
		Vista:       fullName,
		Descripcion: descripcion,
		Columnas:    cols,
		EjemploSQL:  example,
	}, nil
}

func (s *Server) handleListarVistas(ctx context.Context, _ *mcp.CallToolRequest, _ EmptyInput) (*mcp.CallToolResult, ListViewsOutput, error) {
	pool, claims, err := s.poolAndClaims(ctx)
	if err != nil {
		return nil, ListViewsOutput{}, err
	}
	vistas, err := s.listVisibleViews(ctx, pool, claims.Rol)
	if err != nil {
		return nil, ListViewsOutput{}, err
	}
	return nil, ListViewsOutput{Rol: claims.Rol, Vistas: vistas}, nil
}

func (s *Server) handleDescribirVista(ctx context.Context, _ *mcp.CallToolRequest, in DescribeViewInput) (*mcp.CallToolResult, DescribeViewOutput, error) {
	pool, claims, err := s.poolAndClaims(ctx)
	if err != nil {
		return nil, DescribeViewOutput{}, err
	}
	out, err := s.describeVisibleView(ctx, pool, claims.Rol, in.Nombre)
	if err != nil {
		return nil, DescribeViewOutput{}, err
	}
	return nil, out, nil
}

func (s *Server) handleConsultar(ctx context.Context, _ *mcp.CallToolRequest, in QueryInput) (*mcp.CallToolResult, QueryOutput, error) {
	pool, claims, err := s.poolAndClaims(ctx)
	if err != nil {
		return nil, QueryOutput{}, err
	}

	validated, err := sqlguard.ValidateReadOnlySelect(in.SQL, in.Limite, s.defaultLimit, s.maxRows)
	if err != nil {
		return nil, QueryOutput{}, fmt.Errorf("consulta inválida: %w", err)
	}

	tx, cancel, err := s.beginReadOnly(ctx, pool)
	if err != nil {
		return nil, QueryOutput{}, err
	}
	defer cancel()
	defer func() { _ = tx.Rollback(context.Background()) }()

	rows, err := tx.Query(ctx, validated.WrappedSQL)
	if err != nil {
		return nil, QueryOutput{}, sanitizeDBError(err, claims.Rol)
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
			return nil, QueryOutput{}, sanitizeDBError(err, claims.Rol)
		}
		normalized := make([]any, len(vals))
		for i, v := range vals {
			normalized[i] = normalizePGValue(v, descs[i].DataTypeOID)
		}
		resultRows = append(resultRows, normalized)
	}
	if err := rows.Err(); err != nil {
		return nil, QueryOutput{}, sanitizeDBError(err, claims.Rol)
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

func (s *Server) handleExplicarConsulta(ctx context.Context, _ *mcp.CallToolRequest, in ExplainInput) (*mcp.CallToolResult, ExplainOutput, error) {
	pool, claims, err := s.poolAndClaims(ctx)
	if err != nil {
		return nil, ExplainOutput{}, err
	}
	if claims.Rol != "gerente" {
		return nil, ExplainOutput{}, errors.New("explicar_consulta está reservada exclusivamente para el rol gerente")
	}

	validated, err := sqlguard.ValidateExplainSelect(in.SQL)
	if err != nil {
		return nil, ExplainOutput{}, fmt.Errorf("consulta inválida para EXPLAIN: %w", err)
	}

	tx, cancel, err := s.beginReadOnly(ctx, pool)
	if err != nil {
		return nil, ExplainOutput{}, err
	}
	defer cancel()
	defer func() { _ = tx.Rollback(context.Background()) }()

	rows, err := tx.Query(ctx, validated.ExplainSQL)
	if err != nil {
		return nil, ExplainOutput{}, sanitizeDBError(err, claims.Rol)
	}
	defer rows.Close()

	plan := make([]string, 0)
	for rows.Next() {
		var line string
		if err := rows.Scan(&line); err != nil {
			return nil, ExplainOutput{}, sanitizeDBError(err, claims.Rol)
		}
		plan = append(plan, line)
	}
	if err := rows.Err(); err != nil {
		return nil, ExplainOutput{}, sanitizeDBError(err, claims.Rol)
	}

	return nil, ExplainOutput{
		SQLAnalizado: validated.OriginalSQL,
		Plan:         plan,
	}, nil
}

func (s *Server) handleResourceVistas(ctx context.Context, req *mcp.ReadResourceRequest) (*mcp.ReadResourceResult, error) {
	pool, claims, err := s.poolAndClaims(ctx)
	if err != nil {
		return nil, err
	}
	vistas, err := s.listVisibleViews(ctx, pool, claims.Rol)
	if err != nil {
		return nil, err
	}
	body, err := json.MarshalIndent(ListViewsOutput{Rol: claims.Rol, Vistas: vistas}, "", "  ")
	if err != nil {
		return nil, errors.New("error serializando catálogo de vistas")
	}
	return &mcp.ReadResourceResult{
		Contents: []*mcp.ResourceContents{
			{
				URI:      req.Params.URI,
				MIMEType: "application/json",
				Text:     string(body),
			},
		},
	}, nil
}

func (s *Server) handleResourceVistaDetalle(ctx context.Context, req *mcp.ReadResourceRequest) (*mcp.ReadResourceResult, error) {
	pool, claims, err := s.poolAndClaims(ctx)
	if err != nil {
		return nil, err
	}
	uri := req.Params.URI
	rawName := strings.TrimPrefix(uri, "bd://vistas/")
	if rawName == uri || strings.TrimSpace(rawName) == "" {
		return nil, mcp.ResourceNotFoundError(uri)
	}
	if unescaped, err := url.PathUnescape(rawName); err == nil {
		rawName = unescaped
	}
	detail, err := s.describeVisibleView(ctx, pool, claims.Rol, rawName)
	if err != nil {
		return nil, mcp.ResourceNotFoundError(uri)
	}
	body, err := json.MarshalIndent(detail, "", "  ")
	if err != nil {
		return nil, errors.New("error serializando detalle de vista")
	}
	return &mcp.ReadResourceResult{
		Contents: []*mcp.ResourceContents{
			{
				URI:      uri,
				MIMEType: "application/json",
				Text:     string(body),
			},
		},
	}, nil
}

func (s *Server) handlePromptPreguntaASQL(ctx context.Context, req *mcp.GetPromptRequest) (*mcp.GetPromptResult, error) {
	pregunta := strings.TrimSpace(req.Params.Arguments["pregunta"])
	if pregunta == "" {
		return nil, errors.New("el argumento pregunta es obligatorio")
	}
	rol := "usuario"
	if claims, ok := auth.ClaimsFromContext(ctx); ok {
		rol = claims.Rol
	}

	texto := fmt.Sprintf(
		"Actúa como asistente SQL de solo lectura para el rol '%s'.\n"+
			"Pregunta del usuario: %s\n\n"+
			"Sigue estrictamente estos pasos:\n"+
			"1. Llama a listar_vistas() para conocer las vistas autorizadas de este rol.\n"+
			"2. Antes de escribir SQL, llama a describir_vista(nombre) sobre cada vista necesaria y usa únicamente columnas existentes.\n"+
			"3. Ejecuta una única sentencia SELECT mediante consultar(sql, limite) (nunca inventes datos ni intentes escrituras).\n"+
			"4. Si el resultado indica truncado=true, adviértelo o pagina de forma determinista.\n"+
			"5. Incluye siempre el campo sql_ejecutado en la respuesta final.",
		rol, pregunta,
	)

	return &mcp.GetPromptResult{
		Description: "Plantilla guiada para consultar vistas autorizadas con SQL de solo lectura.",
		Messages: []*mcp.PromptMessage{
			{
				Role:    "user",
				Content: &mcp.TextContent{Text: texto},
			},
		},
	}, nil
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
	default:
		return v
	}
}

func sanitizeDBError(err error, rol string) error {
	if errors.Is(err, context.DeadlineExceeded) {
		return errors.New("la consulta excedió el tiempo máximo permitido")
	}
	var pgErr *pgconn.PgError
	if errors.As(err, &pgErr) {
		switch pgErr.Code {
		case "42501":
			if rol != "" {
				return fmt.Errorf("permiso denegado por PostgreSQL para la relación solicitada bajo el rol %s", rol)
			}
			return errors.New("permiso denegado por PostgreSQL para la relación solicitada")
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
