package mcpserver

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/DavidVelasquez77/robotin-soporte/internal/auth"
	"github.com/DavidVelasquez77/robotin-soporte/internal/catalog"
	"github.com/DavidVelasquez77/robotin-soporte/internal/rag"
	"github.com/modelcontextprotocol/go-sdk/mcp"
)

type BuscarProductoInput struct {
	Consulta string `json:"consulta" jsonschema:"Texto o consulta de producto a buscar en el catálogo"`
	K        *int   `json:"k,omitempty" jsonschema:"Cantidad máxima de coincidencias (1..20; por defecto 5)"`
}

type ConsultarPrecioInput struct {
	Producto     string  `json:"producto" jsonschema:"Nombre exacto del producto en catálogo"`
	Presentacion *string `json:"presentacion,omitempty" jsonschema:"Presentación exacta opcional"`
}

type ConsultarPoliticaInput struct {
	Pregunta string `json:"pregunta" jsonschema:"Pregunta sobre políticas publicadas de la farmacia"`
}

type ReindexarInput struct {
	Ruta *string `json:"ruta,omitempty" jsonschema:"Subruta autorizada dentro de SOPORTE_ALLOWED_ROOT (opcional)"`
}

type BuscarInternetInput struct {
	Consulta string `json:"consulta" jsonschema:"Consulta informativa general (nunca para precios ni existencias)"`
}

type Server struct {
	rag           *rag.Manager
	webSearchMode string
	mcpServer     *mcp.Server
	httpHandler   http.Handler
}

func New(ragMgr *rag.Manager, validator *auth.Validator, webSearchMode string) *Server {
	s := &Server{
		rag:           ragMgr,
		webSearchMode: strings.ToLower(strings.TrimSpace(webSearchMode)),
	}
	s.mcpServer = s.buildMCPServer()

	streamHandler := mcp.NewStreamableHTTPHandler(func(_ *http.Request) *mcp.Server {
		return s.mcpServer
	}, &mcp.StreamableHTTPOptions{
		SessionTimeout: 15 * time.Minute,
	})
	s.httpHandler = validator.Middleware(streamHandler)
	return s
}

func (s *Server) buildMCPServer() *mcp.Server {
	impl := &mcp.Implementation{
		Name:    "robotin-soporte",
		Version: "1.0.0",
	}
	ms := mcp.NewServer(impl, nil)

	// Filtra herramientas de escritura exclusiva de gerente en tools/list por rol,
	// manteniendo el handler activo para responder FORBIDDEN_ROLE ante invocación directa indebida.
	ms.AddReceivingMiddleware(func(next mcp.MethodHandler) mcp.MethodHandler {
		return func(ctx context.Context, method string, req mcp.Request) (mcp.Result, error) {
			res, err := next(ctx, method, req)
			if err != nil || method != "tools/list" {
				return res, err
			}
			claims, ok := auth.ClaimsFromContext(ctx)
			if !ok || claims.Rol == "gerente" {
				return res, nil
			}
			if listRes, ok := res.(*mcp.ListToolsResult); ok {
				filtered := make([]*mcp.Tool, 0, len(listRes.Tools))
				for _, t := range listRes.Tools {
					if t.Name != "reindexar_catalogo" {
						filtered = append(filtered, t)
					}
				}
				listRes.Tools = filtered
			}
			return res, nil
		}
	})

	mcp.AddTool(ms, &mcp.Tool{
		Name:        "buscar_producto",
		Description: "Busca productos en el catálogo local mediante RAG acotado por umbral de similitud y cita archivo y fila.",
	}, s.handleBuscarProducto)

	mcp.AddTool(ms, &mcp.Tool{
		Name:        "consultar_precio",
		Description: "Devuelve el precio exacto verificado en catalogo.csv tras normalización y exige precisión ante múltiples presentaciones.",
	}, s.handleConsultarPrecio)

	mcp.AddTool(ms, &mcp.Tool{
		Name:        "consultar_politica",
		Description: "Responde dudas sobre políticas locales de la farmacia citando archivo Markdown y sección exacta.",
	}, s.handleConsultarPolitica)

	mcp.AddTool(ms, &mcp.Tool{
		Name:        "reindexar_catalogo",
		Description: "Reconstruye atómicamente el índice vectorial desde la carpeta autorizada (exclusivo de gerente, requiere confirmación).",
	}, s.handleReindexarCatalogo)

	mcp.AddTool(ms, &mcp.Tool{
		Name:        "buscar_en_internet",
		Description: "Consulta informativa separada del catálogo local con etiqueta fuente_externa=true; rechaza consultas de precios o existencias.",
	}, s.handleBuscarEnInternet)

	ms.AddResource(&mcp.Resource{
		URI:         "soporte://indice",
		Name:        "estado_indice",
		Description: "Estado actual del índice vectorial de Soporte (fecha, documentos, fragmentos, modelo y umbral).",
		MIMEType:    "application/json",
	}, s.handleResourceIndice)

	ms.AddResource(&mcp.Resource{
		URI:         "soporte://documentos",
		Name:        "documentos_indexados",
		Description: "Listado de documentos locales indexados en Soporte con sus metadatos.",
		MIMEType:    "application/json",
	}, s.handleResourceDocumentos)

	ms.AddResourceTemplate(&mcp.ResourceTemplate{
		URITemplate: "soporte://documentos/{id}",
		Name:        "detalle_documento",
		Description: "Contenido completo legible de un documento indexado para auditar citas.",
		MIMEType:    "text/markdown",
	}, s.handleResourceDocumentoDetalle)

	ms.AddPrompt(&mcp.Prompt{
		Name:        "atencion_cliente",
		Description: "Guía para responder preguntas con fuentes locales citadas sin inventar precios ni políticas.",
		Arguments: []*mcp.PromptArgument{
			{
				Name:        "pregunta",
				Description: "Consulta del cliente sobre catálogo o políticas.",
				Required:    true,
			},
		},
	}, s.handlePromptAtencion)

	ms.AddPrompt(&mcp.Prompt{
		Name:        "comparar_productos",
		Description: "Guía para comparar dos productos citando presentaciones, laboratorio/categoría y precio exacto.",
		Arguments: []*mcp.PromptArgument{
			{Name: "producto_a", Description: "Primer producto a comparar.", Required: true},
			{Name: "producto_b", Description: "Segundo producto a comparar.", Required: true},
		},
	}, s.handlePromptComparar)

	return ms
}

// Handler exposes public GET /healthz and JWT+Origin-protected /mcp.
func (s *Server) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) {
		st := s.rag.State()
		w.Header().Set("Content-Type", "application/json; charset=utf-8")
		_ = json.NewEncoder(w).Encode(map[string]any{
			"status":            "ok",
			"service":           "soporte-mcp",
			"version":           "1.0.0",
			"modelo_embeddings": st.ModeloEmbeddings,
			"total_documentos":  st.TotalDocumentos,
			"total_fragmentos":  st.TotalFragmentos,
		})
	})
	mux.Handle("/mcp", s.httpHandler)
	return mux
}

func (s *Server) handleBuscarProducto(ctx context.Context, _ *mcp.CallToolRequest, in BuscarProductoInput) (*mcp.CallToolResult, any, error) {
	consulta := strings.TrimSpace(in.Consulta)
	k := 5
	if in.K != nil {
		k = *in.K
	}
	var errs []map[string]string
	if consulta == "" {
		errs = append(errs, map[string]string{"campo": "consulta", "motivo": "Debe incluir texto no vacío."})
	}
	if k < 1 || k > 20 {
		errs = append(errs, map[string]string{"campo": "k", "motivo": "Debe ser un entero entre 1 y 20."})
	}
	if len(errs) > 0 {
		return toolError(map[string]any{
			"estado":     "error_validacion",
			"error_code": "VALIDATION_ERROR",
			"message":    "Parámetros inválidos en buscar_producto.",
			"errores":    errs,
		})
	}

	out, err := s.rag.BuscarProducto(ctx, consulta, k)
	if err != nil {
		return toolError(map[string]any{
			"estado":     "error_interno",
			"error_code": "INDEX_QUERY_ERROR",
			"message":    "No fue posible consultar el índice vectorial de productos.",
		})
	}
	return toolSuccess(out)
}

func (s *Server) handleConsultarPrecio(_ context.Context, _ *mcp.CallToolRequest, in ConsultarPrecioInput) (*mcp.CallToolResult, any, error) {
	prod := strings.TrimSpace(in.Producto)
	if prod == "" {
		return toolError(map[string]any{
			"estado":     "error_validacion",
			"error_code": "VALIDATION_ERROR",
			"message":    "Parámetros inválidos en consultar_precio: 'producto' es requerido.",
			"errores": []map[string]string{
				{"campo": "producto", "motivo": "Debe incluir el nombre del producto no vacío."},
			},
		})
	}
	pres := ""
	if in.Presentacion != nil {
		pres = strings.TrimSpace(*in.Presentacion)
	}
	out := s.rag.ConsultarPrecio(prod, pres)
	return toolSuccess(out)
}

func (s *Server) handleConsultarPolitica(ctx context.Context, _ *mcp.CallToolRequest, in ConsultarPoliticaInput) (*mcp.CallToolResult, any, error) {
	preg := strings.TrimSpace(in.Pregunta)
	if preg == "" {
		return toolError(map[string]any{
			"estado":     "error_validacion",
			"error_code": "VALIDATION_ERROR",
			"message":    "Parámetros inválidos en consultar_politica: 'pregunta' es requerida.",
			"errores": []map[string]string{
				{"campo": "pregunta", "motivo": "Debe incluir una pregunta no vacía."},
			},
		})
	}
	out, err := s.rag.ConsultarPolitica(ctx, preg)
	if err != nil {
		return toolError(map[string]any{
			"estado":     "error_interno",
			"error_code": "INDEX_QUERY_ERROR",
			"message":    "No fue posible consultar el índice de políticas.",
		})
	}
	return toolSuccess(out)
}

func (s *Server) handleReindexarCatalogo(ctx context.Context, _ *mcp.CallToolRequest, in ReindexarInput) (*mcp.CallToolResult, any, error) {
	claims, ok := auth.ClaimsFromContext(ctx)
	if !ok || claims.Rol != "gerente" {
		rol := "desconocido"
		if ok {
			rol = claims.Rol
		}
		return toolError(map[string]any{
			"estado":        "permiso_denegado",
			"error_code":    "FORBIDDEN_ROLE",
			"data_returned": false,
			"message":       fmt.Sprintf("El rol '%s' no está autorizado para ejecutar reindexar_catalogo; solo gerente.", rol),
		})
	}

	ruta := ""
	if in.Ruta != nil {
		ruta = strings.TrimSpace(*in.Ruta)
	}
	out, err := s.rag.Reindex(ctx, ruta)
	if err != nil {
		return toolError(map[string]any{
			"estado":                              "error_reindexacion",
			"error_code":                          "REINDEX_FAILED",
			"indice_anterior_preservado_en_fallo": true,
			"message":                             err.Error(),
		})
	}
	return toolSuccess(out)
}

func (s *Server) handleBuscarEnInternet(_ context.Context, _ *mcp.CallToolRequest, in BuscarInternetInput) (*mcp.CallToolResult, any, error) {
	consulta := strings.TrimSpace(in.Consulta)
	if consulta == "" {
		return toolError(map[string]any{
			"estado":     "error_validacion",
			"error_code": "VALIDATION_ERROR",
			"message":    "Parámetros inválidos en buscar_en_internet: 'consulta' es requerida.",
			"errores": []map[string]string{
				{"campo": "consulta", "motivo": "Debe incluir texto no vacío."},
			},
		})
	}
	norm := catalog.NormalizeText(consulta)
	pricingOrStockTerms := []string{"precio", "cuesta", "vale", "cuanto", "quetzal", "q ", "existencia", "stock", "disponibilidad", "inventario"}
	for _, term := range pricingOrStockTerms {
		if strings.Contains(norm, term) {
			return toolError(map[string]any{
				"estado":         "bloqueado",
				"error_code":     "EXTERNAL_SEARCH_BLOCKED_FOR_PRICING",
				"fuente_externa": true,
				"message":        "buscar_en_internet nunca puede responder precios ni existencias; use consultar_precio o Medicina/Base de datos.",
			})
		}
	}

	return toolSuccess(map[string]any{
		"encontrado":     false,
		"fuente_externa": true,
		"modo":           s.webSearchMode,
		"mensaje":        "La búsqueda externa es informativa y opera desconectada de red/precios en esta instancia local; consulte fuentes locales para catálogo y políticas.",
	})
}

func (s *Server) handleResourceIndice(_ context.Context, req *mcp.ReadResourceRequest) (*mcp.ReadResourceResult, error) {
	raw, _ := json.MarshalIndent(s.rag.State(), "", "  ")
	return &mcp.ReadResourceResult{
		Contents: []*mcp.ResourceContents{
			{
				URI:      req.Params.URI,
				MIMEType: "application/json",
				Text:     string(raw),
			},
		},
	}, nil
}

func (s *Server) handleResourceDocumentos(_ context.Context, req *mcp.ReadResourceRequest) (*mcp.ReadResourceResult, error) {
	raw, _ := json.MarshalIndent(map[string]any{
		"documentos": s.rag.Documents(),
	}, "", "  ")
	return &mcp.ReadResourceResult{
		Contents: []*mcp.ResourceContents{
			{
				URI:      req.Params.URI,
				MIMEType: "application/json",
				Text:     string(raw),
			},
		},
	}, nil
}

func (s *Server) handleResourceDocumentoDetalle(_ context.Context, req *mcp.ReadResourceRequest) (*mcp.ReadResourceResult, error) {
	rawID := strings.TrimPrefix(req.Params.URI, "soporte://documentos/")
	docID, err := url.PathUnescape(rawID)
	if err != nil {
		docID = rawID
	}
	doc, content, ok := s.rag.DocumentContent(docID)
	if !ok {
		return nil, mcp.ResourceNotFoundError(req.Params.URI)
	}
	mimeType := "text/markdown"
	if doc.Tipo == "catalogo_csv" {
		mimeType = "text/plain"
	}
	return &mcp.ReadResourceResult{
		Contents: []*mcp.ResourceContents{
			{
				URI:      req.Params.URI,
				MIMEType: mimeType,
				Text:     content,
			},
		},
	}, nil
}

func (s *Server) handlePromptAtencion(_ context.Context, req *mcp.GetPromptRequest) (*mcp.GetPromptResult, error) {
	pregunta := strings.TrimSpace(req.Params.Arguments["pregunta"])
	if pregunta == "" {
		return nil, errors.New("el argumento 'pregunta' es requerido")
	}
	text := fmt.Sprintf(
		"Atiende la consulta del cliente: «%s». "+
			"Reglas obligatorias: 1) si pregunta por precios o presentaciones usa `consultar_precio` (y pide precisión si hay múltiples presentaciones); "+
			"2) para buscar coincidencias descriptivas usa `buscar_producto`; "+
			"3) para normas de la farmacia usa `consultar_politica`; "+
			"4) responde ÚNICAMENTE con información recuperada citando explícitamente archivo y fila o sección; "+
			"5) si no existe evidencia local suficiente responde claramente 'no lo sé / no existe respaldo publicado' y jamás inventes precios ni aproximados.",
		pregunta,
	)
	return &mcp.GetPromptResult{
		Description: "Guía de atención con citación obligatoria de fuentes locales.",
		Messages: []*mcp.PromptMessage{
			{
				Role:    "user",
				Content: &mcp.TextContent{Text: text},
			},
		},
	}, nil
}

func (s *Server) handlePromptComparar(_ context.Context, req *mcp.GetPromptRequest) (*mcp.GetPromptResult, error) {
	prodA := strings.TrimSpace(req.Params.Arguments["producto_a"])
	prodB := strings.TrimSpace(req.Params.Arguments["producto_b"])
	if prodA == "" || prodB == "" {
		return nil, errors.New("los argumentos 'producto_a' y 'producto_b' son requeridos")
	}
	text := fmt.Sprintf(
		"Compara los productos «%s» y «%s». "+
			"Consulta ambos con `consultar_precio` y `buscar_producto`, presenta lado a lado su presentación, categoría/laboratorio, si requiere receta y su precio exacto en quetzales, "+
			"citando explícitamente archivo y número de fila de cada fuente. Si alguno no aparece en el catálogo, indícalo sin estimar su precio.",
		prodA,
		prodB,
	)
	return &mcp.GetPromptResult{
		Description: "Guía para comparar dos productos citando fuentes del catálogo.",
		Messages: []*mcp.PromptMessage{
			{
				Role:    "user",
				Content: &mcp.TextContent{Text: text},
			},
		},
	}, nil
}

func toolSuccess(payload any) (*mcp.CallToolResult, any, error) {
	b, _ := json.Marshal(payload)
	return &mcp.CallToolResult{
		Content:           []mcp.Content{&mcp.TextContent{Text: string(b)}},
		StructuredContent: payload,
		IsError:           false,
	}, payload, nil
}

func toolError(payload any) (*mcp.CallToolResult, any, error) {
	b, _ := json.Marshal(payload)
	return &mcp.CallToolResult{
		Content:           []mcp.Content{&mcp.TextContent{Text: string(b)}},
		StructuredContent: payload,
		IsError:           true,
	}, nil, nil
}
